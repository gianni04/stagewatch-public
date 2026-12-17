"""Anti-doublons entre agrégateurs (student.lu, eFinancialCareers) et sites d'entreprises, dans UN passage du bot.

banks_known.json ne garde que des ids par source (ni titre ni entreprise) : aucun historique exploitable. On compare donc,
pendant le passage, les offres de l'agrégateur à celles que les sources non agrégateurs listent ce passage-là (offres en
ligne, déjà alertées ou non) : même entreprise normalisée ET même titre normalisé (égalité exacte -> pas de faux positif).
Un doublon est mémorisé dans banks_known (sans alerte) : il ne partira pas non plus quand l'offre d'entreprise disparaîtra.
Persistance (Seen(persist=True), utilisée par banks_scanner.main) : config/alerted_keys.json = {"entreprise\ttitre": "AAAA-MM-JJ"}
(date = dernier passage où une source d'ENTREPRISE a listé l'offre). Les agrégateurs consultent clés du passage U clés
persistées : une source d'entreprise en erreur/sautée, ou une offre déjà alertée un autre jour, ne provoque plus de doublon.
Premier passage (fichier absent) : rempli des clés vues ce passage, sans alerte supprimée ni ajoutée. Purge > 120 jours,
taille bornée (MAX_KEYS, les plus anciennes d'abord). Fichier corrompu : quarantaine puis restauration depuis .bak, sinon vide.
Limite : entreprise nommée très différemment (« BIL » / « Banque Internationale à Luxembourg ») : voir ALIASES.
Sans persist=True : aucun accès disque ni réseau.
"""
import json
import logging
import os
import re
import unicodedata
from datetime import date, timedelta

from internship_filter import job_excluded
from notify_telegram import atomic_write, load_state, send_telegram_message

log = logging.getLogger(__name__)
ALERTED_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "alerted_keys.json")
PURGE_DAYS, MAX_KEYS = 120, 20000

AGGREGATORS = {"student.lu", "student.lu (jobs étudiants)", "eFinancialCareers", "iAgora",
               "ABBL (offres des banques membres)", "LPEA (offres des membres)"}  # clés de SOURCES ; traitées après toutes les autres sources

_NOISE = {"luxembourg", "lux", "sa", "sarl", "s", "a", "r", "l", "gmbh", "ag", "ltd", "llp", "plc", "se", "group", "groupe",
          "the", "perso", "finance", "branch", "succursale", "europe", "european", "and"}
# forme brute d'une même entreprise vue sur les sources -> nom canonique (clés passées par _clean au chargement)
_RAW_ALIASES = {
    "Banque International à Luxembourg": "bil", "Banque Internationale à Luxembourg": "bil",
    "Deutsche Börse / Clearstream": "deutsche borse", "Clearstream": "deutsche borse",
    "PricewaterhouseCoopers": "pwc", "Ernst & Young": "ey", "Banque et Caisse d'Epargne de l'Etat": "spuerkeess",
    "BCEE": "spuerkeess", "Société Générale": "sg", "Lalux Assurances": "lalux",
}
_GENDER = re.compile(r"\(?\b(?:[mfwhd]\s*[/|\-]\s*){1,2}[mfwhdx]\b\)?|\(\s*(?:m|f|h|w|d)\s*[/|]\s*(?:m|f|h|w|d)\s*\)", re.I)


def _ascii(text) -> str:
    return unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode().lower()


def _clean(name: str) -> str:
    return " ".join(w for w in re.sub(r"[^a-z0-9]+", " ", _ascii(name).replace("&", " and ")).split() if w not in _NOISE)


ALIASES = {_clean(k): v for k, v in _RAW_ALIASES.items()}


def norm_company(name: str) -> str:
    s = _clean(name)
    return ALIASES.get(s, s)


def norm_title(title: str) -> str:
    t = _GENDER.sub(" ", _ascii(title))
    return " ".join(re.sub(r"[^a-z0-9]+", " ", t).split())


def key(company: str, title: str):
    c, t = norm_company(company), norm_title(title)
    return (c, t) if c and t else None


def _valid(d) -> bool:
    return isinstance(d, dict) and all(isinstance(k, str) and isinstance(v, str) for k, v in d.items())


def _enc(k) -> str:
    return f"{k[0]}\t{k[1]}"


def _dec(s: str):
    c, _, t = s.partition("\t")
    return (c, t) if c and t else None


def load_alerted(today: date = None) -> dict:
    """{clé encodée: date ISO}. Principal corrompu/absent avec .bak valide -> restauré (alerte admin). Purge > PURGE_DAYS."""
    bak = ALERTED_FILE + ".bak"
    existed = os.path.exists(ALERTED_FILE)
    data = load_state(ALERTED_FILE, None, _valid)  # corrompu -> .corrupt-* + alerte
    if data is None and os.path.exists(bak):
        saved = load_state(bak, None, _valid)
        if saved:
            atomic_write(ALERTED_FILE, json.dumps(saved, ensure_ascii=False))
            if existed:
                log.error("alerted_keys.json restauré depuis .bak (%d clés)", len(saved))
                send_telegram_message("⚠️ <b>alerted_keys.json restauré depuis .bak</b> (fichier principal illisible)", admin=True)
            data = saved
    cutoff = ((today or date.today()) - timedelta(days=PURGE_DAYS)).isoformat()
    return {k: v for k, v in (data or {}).items() if v >= cutoff}


class Seen:
    """Clés (entreprise, titre) des offres vues ce passage ; company_of(bank, job) -> nom d'entreprise affiché.
    persist=True : y ajoute les clés persistées (alerted_keys.json) ; save() les réécrit en fin de passage."""

    def __init__(self, company_of, persist: bool = False, today: date = None):
        self.keys, self.company_of, self.persist = set(), company_of, persist
        self.today = (today or date.today()).isoformat()
        self.old = load_alerted(today) if persist else {}
        self.fresh = set()  # clés d'entreprise vues ce passage
        self.old_keys = {k for k in map(_dec, self.old) if k}

    def add(self, bank: str, jobs: list):
        ks = {k for j in jobs if (k := key(self.company_of(bank, j), j.get("title", "")))}
        self.keys |= ks
        if bank not in AGGREGATORS:
            self.fresh |= ks

    def suppress(self, known: dict, bank: str, jobs: list) -> list:
        """Mémorise dans known[bank] (sans alerte) les offres déjà vues ailleurs (passage ou persistées) ; puis ajoute
        les clés de la source. Renvoie les ids mémorisés. Source jamais vue (bank absente de known) : rien à faire."""
        seen = self.keys | self.old_keys
        dup = [str(j["id"]) for j in jobs if key(self.company_of(bank, j), j.get("title", "")) in seen]
        if dup and bank in known:
            known[bank] = sorted(set(known[bank]) | set(dup))
        self.add(bank, jobs)
        return dup

    def save(self) -> bool:
        """Fin de passage : clés d'entreprise vues (date du jour) + anciennes non purgées, bornées à MAX_KEYS (plus récentes
        gardées). N'écrit que si le contenu change. Ne lève pas : un échec d'écriture ne doit pas casser le passage."""
        if not self.persist:
            return False
        try:
            merged = dict(self.old)
            merged.update({_enc(k): self.today for k in self.fresh})
            if len(merged) > MAX_KEYS:
                merged = dict(sorted(merged.items(), key=lambda kv: kv[1], reverse=True)[:MAX_KEYS])
            if merged == self.old and os.path.exists(ALERTED_FILE):
                return False
            if not merged:
                return False
            text = json.dumps(merged, ensure_ascii=False, sort_keys=True)
            atomic_write(ALERTED_FILE, text)
            try:
                atomic_write(ALERTED_FILE + ".bak", text)
            except OSError as e:
                log.error("alerted_keys.json.bak non écrit : %s", e)
            return True
        except Exception as e:
            log.error("alerted_keys.json non écrit (%s: %s)", type(e).__name__, e)
            return False

    def observe(self, known: dict, bank: str, jobs: list):
        """Agrégateur : suppress ; autre source : add. Seuls les stages (hors alternance...) comptent."""
        jobs = [j for j in jobs if not job_excluded(j)]
        if bank in AGGREGATORS:
            self.suppress(known, bank, jobs)
        else:
            self.add(bank, jobs)
