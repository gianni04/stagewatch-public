"""Veille stages Luxembourg (tous) + France (finance seulement, voir scope.py) : SG et Edmond de Rothschild en interne, les autres dans sources/.

Chaque source = une fonction fetch_<banque>() -> list[dict(id, title, location, url)].
Etat : config/banks_known.json  {"<banque>": ["id", ...]}
"""
import os
import re
import shutil
import sys
import json
import time
import logging
import requests
from concurrent.futures import ThreadPoolExecutor, as_completed

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dedup, http_util, prepub
from scope import domain_line, in_scope, is_france, is_luxembourg, is_known_foreign
from notify_telegram import send_telegram_message, esc, apply_url_for, atomic_write, load_state, record_health, \
    load_health, save_health, load_disabled, health_slot, record_raw_count, short_error

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KNOWN_FILE = os.path.join(BASE_DIR, "config", "banks_known.json")
DROPPED_FILE = os.path.join(BASE_DIR, "config", "scope_dropped.json")  # offres écartées déjà signalées aujourd'hui
RETRY_PAUSE = 5  # s entre les 2 essais d'une source (erreur réseau uniquement)

log = logging.getLogger("banks_scanner")

UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"}
from internship_filter import INTERNSHIP_REGEX, NOT_INTERNSHIP, EXPLICIT_STAGE, not_internship, is_internship, job_excluded  # noqa: E402,F401
# Registre des sources (et modules sources/ : tests et sources utilisent banks_scanner.<module>) ; ré-export volontaire
from bank_sources import *  # noqa: E402,F401,F403
from bank_sources import titled, fetch_edr, fetch_sg, _sg_location, SG_MAX_OFFERS, SOURCES, fetch_oracle_ce  # noqa: E402,F401


# --- Coeur -------------------------------------------------------------------

WEAK_ONLY = re.compile(r"\b(trainee|placement)\b", re.IGNORECASE)
STRONG = re.compile(r"\b(intern|interns|internship|internships|stage|stages|stagiaires?|praktikum|traineeship|summer (?:analyst|intern|associate)s?|off[- ]cycle)\b",
                    re.IGNORECASE)


def _place(job: dict) -> str:
    """Lieu affiché, avec le pays pour la France (« Paris » -> « Paris, France »)."""
    loc, ctry = job.get("location") or "", job.get("country")
    if not loc:
        return "France" if is_france("", ctry) else "Luxembourg"
    if is_france(loc, ctry) and not is_luxembourg(loc, ctry) and "france" not in loc.lower():
        return loc + ", France"
    return loc


_INTERNAL_LABEL = re.compile(r"\s*\((?:perso|finance)\)", re.IGNORECASE)  # étiquettes internes des sources
_TRAILING_LU = re.compile(r"(?<!\bde)(?<!\bof)(?<!\bdu)\s+Luxembourg$", re.IGNORECASE)  # pas « Banque de Luxembourg »


def display_name(bank: str, job: dict = None) -> str:
    """Nom d'entreprise affiché sur la carte (et relu par le listener pour la lettre) : l'entité réelle de l'offre si la
    source la fournit ; sinon le nom de la source sans étiquette interne « (perso) » / « (finance) », et sans le
    « Luxembourg » final quand l'offre est ailleurs (SG Luxembourg -> Société Générale pour une offre à Paris).
    Les clés de banks_known.json restent le nom de la source."""
    job = job or {}
    entity = " ".join(str(job.get("entity") or "").split())
    if entity:
        return entity
    name = _INTERNAL_LABEL.sub("", bank).strip()
    loc, ctry = job.get("location") or "", job.get("country")
    if (loc.strip() or ctry) and not is_luxembourg(loc, ctry):
        name = _TRAILING_LU.sub("", name).strip() or name
    return name


def format_card(bank: str, job: dict, published: bool = False) -> str:
    title = job["title"]
    name = display_name(bank, job)
    warn = ""
    if WEAK_ONLY.search(title) and not STRONG.search(title):  # « trainee » peut être un CDD
        warn = "\n⚠️ Intitulé « trainee » : vérifie qu'il s'agit bien d'un stage."
    head = f"🎓 <b>{'NOUVEAU JOB ÉTUDIANT' if job.get('kind') == 'job_etudiant' else 'NOUVELLE OFFRE DE STAGE'} ({esc(name.upper())})</b>\n\n"
    if published:  # déjà signalée avant sa publication (scan par numéro / sondage Oracle)
        head = (f"✅ <b>MAINTENANT PUBLIÉE ({esc(name.upper())})</b>\n"
                f"<i>Candidature ouverte (offre déjà signalée avant sa publication).</i>\n\n")
    return (
        head +
        f"🏢 <b>Entreprise :</b> {esc(name)}\n"
        f"💼 <b>Poste :</b> {esc(title)}\n"
        f"📍 <b>Lieu :</b> {esc(_place(job))}{domain_line(title)}\n"
        f"🔗 <b>Lien :</b> <a href=\"{esc(job['url'])}\">Consulter l'offre</a>{warn}"
    )


# Marqueur de périmètre dans banks_known.json : {"version": SCOPE_VERSION, "sources": [sources déjà élargies à la France]}.
# Une source absente de la liste a ses offres françaises actuelles mémorisées sans alerte (anti-flot), puis y est ajoutée.
SCOPE_KEY = "__scope__"
SCOPE_VERSION = "LU+FR-finance"


def _known_valid(d) -> bool:
    return isinstance(d, dict) and all(isinstance(v, dict if k == SCOPE_KEY else list) for k, v in d.items())


def _has_banks(d: dict) -> bool:
    return any(k != SCOPE_KEY for k in d)


def load_known() -> dict:
    """Corrompu/vide/absent/{} -> restauré depuis banks_known.json.bak s'il contient des banques (alerte admin) ; sinon {}."""
    bak = KNOWN_FILE + ".bak"
    existed = os.path.exists(KNOWN_FILE)
    data = load_state(KNOWN_FILE, None, _known_valid)  # corrompu -> .corrupt-* + alerte
    if data and _has_banks(data):
        return data
    if os.path.exists(bak):
        saved = load_state(bak, None, _known_valid)
        if saved and _has_banks(saved):
            atomic_write(KNOWN_FILE, json.dumps(saved, indent=2, ensure_ascii=False))
            why = "fichier principal illisible" if data is None and existed else "fichier principal absent ou vide"
            log.error("banks_known.json restauré depuis .bak (%d banques) : %s", len(saved), why)
            send_telegram_message(f"⚠️ <b>banks_known.json restauré depuis .bak</b> ({why})", admin=True)
            return saved
    return data if data is not None else {}


def save_known(known: dict):
    text = json.dumps({k: (v if k == SCOPE_KEY else sorted(v)) for k, v in known.items()},
                      indent=2, ensure_ascii=False)
    atomic_write(KNOWN_FILE, text)
    try:  # copie de secours du dernier état écrit
        atomic_write(KNOWN_FILE + ".bak", text)
    except OSError as e:
        log.error("banks_known.json.bak non écrit : %s", e)


MIN_FREE_MB = 200  # sous ce seuil d'espace libre sur config/ : alerte admin (une fois par jour)
_halted = False  # True : l'état n'a pas pu être écrit pendant ce passage -> plus aucun envoi (sinon doublons au suivant)


def check_disk_space() -> bool:
    """Alerte admin, une fois par jour, si config/ a moins de MIN_FREE_MB Mo libres. Renvoie True si espace suffisant
    (ou mesure impossible). Ne lève jamais."""
    try:
        free_mb = shutil.disk_usage(os.path.dirname(KNOWN_FILE)).free / 1e6
        if free_mb >= MIN_FREE_MB:
            return True
        today = time.strftime("%Y-%m-%d")
        h = load_health()
        st = health_slot(h, "_disk", "alerte")
        if st.get("jour") != today and send_telegram_message(
                f"💾 Disque presque plein : {free_mb:.0f} Mo libres (seuil {MIN_FREE_MB} Mo). "
                f"Si l'état ne peut plus s'écrire, les alertes seront suspendues.", admin=True):
            st["jour"] = today
            save_health(h)
        return False
    except Exception as e:
        log.error("contrôle de l'espace disque : %s", e)
        return True


def _persist(known: dict) -> bool:
    """save_known qui ne lève pas : en cas d'échec (disque plein...), plus aucun envoi ce passage et UNE alerte admin.
    Renvoie False si l'état n'est pas écrit."""
    global _halted
    try:
        save_known(known)
        return True
    except OSError as e:
        log.error("banks_known.json non écrit (%s) : envois stoppés pour ce passage", e)
        if not _halted:
            send_telegram_message(f"💾 banks_known.json non écrit ({esc(short_error(e))}) : envois stoppés pour ce "
                                  f"passage (disque plein ?), sinon les offres seraient renvoyées à chaque passage",
                                  admin=True)
        _halted = True
        return False


def is_network_error(e: Exception) -> bool:
    # les sources ré-emballent souvent l'erreur (raise RuntimeError(...) from exc) : on suit la chaîne
    for _ in range(5):
        if e is None:
            return False
        if isinstance(e, (requests.Timeout, requests.ConnectionError)):
            return True
        resp = getattr(e, "response", None) if isinstance(e, requests.HTTPError) else None
        if resp is not None and (resp.status_code == 429 or resp.status_code >= 500):
            return True
        e = e.__cause__ or e.__context__
    return False


def fetch_with_retry(bank: str, fetch):
    """2 essais, 5 s de pause, seulement sur erreur réseau (timeout, connexion, HTTP 5xx/429)."""
    try:
        return fetch()
    except Exception as e:
        if not is_network_error(e):
            raise
        log.warning("%s : erreur réseau (%s), nouvel essai dans %d s", bank, e, RETRY_PAUSE)
        time.sleep(RETRY_PAUSE)
        return fetch()


HOLD_MAX = 3  # passages consécutifs où une banque peut retenir ses alertes (« hold »), puis cartes normales
HIST_LEN = 10  # comptes de stages gardés par source (source_health.json, clé "_rafale")


def _watch(bank: str, count: int, new: list, stock: int = None):
    """Anti-rafale / anti-chute. Renvoie "hold" (alertes retenues), "recap" (lot confirmé) ou None (normal).
    Seuil : plus de max(5, taille typique du lot en ligne / 2) nouvelles offres d'un coup (médiane de hist, sinon `count`).
    `stock` (ids jamais vus) n'est plus utilisé : un vieux stock de 110 ids masquait une rafale de 7 sur 8 offres en ligne.
    Etat par source : {"hist": [comptes], "lot": [ids retenus], "chute": n, "chute_alerte": bool}."""
    try:
        h = load_health()
        st = health_slot(h, "_rafale", bank)  # valeur corrompue (pas un dict) : réinitialisée
    except OSError as e:
        log.error("source_health.json illisible (%s) : anti-rafale inactif pour %s", e, bank)
        return None
    hist = st.get("hist") or []
    med = sorted(hist)[len(hist) // 2] if hist else 0  # médiane (haute)
    if med >= 4 and count < med / 2:
        st["chute"] = st.get("chute", 0) + 1
        if st["chute"] >= 2 and not st.get("chute_alerte"):
            st["chute_alerte"] = send_telegram_message(
                f"⚠️ Source {esc(bank)} : chute anormale, {count} stage(s) contre {med} habituellement "
                f"(2 passages de suite)", admin=True)
    else:
        st["chute"], st["chute_alerte"] = 0, False
    st["hist"] = (hist + [count])[-HIST_LEN:]
    verdict = None
    ids = sorted(str(j["id"]) for j in new)
    typical = med if hist and med else count  # taille typique du lot en ligne
    if len(new) > max(5, typical / 2):
        prev = set(st.get("lot") or [])
        if prev and len(prev & set(ids)) >= 0.8 * max(len(prev), len(ids)):
            verdict = "recap"  # même lot 2 passages de suite : probablement réel
            st.pop("hold", None)
        elif st.get("hold", 0) >= HOLD_MAX:  # plafond : on cesse de retenir, les offres partent en cartes normales
            log.warning("%s : %d passages en attente, alertes relâchées", bank, HOLD_MAX)
            st.pop("hold", None), st.pop("lot", None)
        else:
            st["hold"] = st.get("hold", 0) + 1
            if not prev:
                send_telegram_message(f"⚠️ Source {esc(bank)} suspecte : {len(new)} nouvelles offres d'un coup, "
                                      f"alertes retenues", admin=True)
            st["lot"] = ids
            verdict = "hold"
    else:
        st.pop("lot", None)
        st.pop("hold", None)
    try:
        save_health(h)
    except OSError as e:
        log.error("source_health.json non écrit : %s", e)
    return verdict


RECAP_LIMIT = 3800  # caractères par message (Telegram coupe à 4096)


def _recap_line(j: dict) -> str:
    return f"• <a href=\"{esc(j['url'])}\">{esc(str(j['title'])[:200])}</a>"


def format_recap(bank: str, new: list, part: int = 1, parts: int = 1, total: int = None) -> str:
    lines = "\n".join(_recap_line(j) for j in new)
    suffix = f" (suite {part}/{parts})" if parts > 1 else ""
    return (f"🎓 <b>{total or len(new)} NOUVELLES OFFRES DE STAGE ({esc(bank.upper())})</b>{suffix}\n"
            f"<i>Lot confirmé sur 2 passages.</i>\n\n{lines}")


def split_recap(bank: str, new: list, limit: int = RECAP_LIMIT) -> list:
    """Découpe le récap en messages <= limit caractères : liste de (texte, offres du message)."""
    chunks, cur = [], []
    for j in new:
        # marge pour l'en-tête (avec « suite i/n ») et les sauts de ligne
        if cur and len(format_recap(bank, cur + [j], 99, 99, len(new))) > limit:
            chunks.append(cur)
            cur = []
        cur.append(j)
    if cur:
        chunks.append(cur)
    return [(format_recap(bank, c, i, len(chunks), len(new)), c) for i, c in enumerate(chunks, 1)]


def job_in_scope(job: dict) -> bool:
    """LU : tout ; FR : finance. Lieu absent (et pas de pays) : on fait confiance au filtre pays de la source."""
    loc, ctry = job.get("location") or "", job.get("country")
    if not loc.strip() and not ctry:
        return True
    return in_scope(loc, job["title"], ctry)


def _warn_dropped(bank: str, dropped: list) -> None:
    """Offres écartées pour un lieu INCONNU (ni LU, ni FR, ni pays étranger reconnu) : un warning par offre et par jour
    (le bot repasse toutes les 15 min dans un nouveau processus : mémoire datée dans config/scope_dropped.json)."""
    todo = [j for j in dropped if not is_france(j.get("location") or "", j.get("country"))
            and not is_known_foreign(j.get("location") or "")]
    if not todo:
        return
    today = time.strftime("%Y-%m-%d")
    try:
        seen = load_state(DROPPED_FILE, {}, lambda d: isinstance(d, dict))
    except OSError:
        seen = {}
    fresh = {k: v for k, v in seen.items() if v == today}  # purge des jours passés
    changed = len(fresh) != len(seen)
    for j in todo:
        key = f"{bank}|{j['title']}|{j.get('location')}"
        if key not in fresh:
            fresh[key] = today
            changed = True
            log.warning("offre écartée (lieu non reconnu) : %s | %s | %s", bank, j["title"], j.get("location"))
    if changed:
        try:
            atomic_write(DROPPED_FILE, json.dumps(fresh, indent=1, ensure_ascii=False))
        except OSError as e:
            log.error("scope_dropped.json non écrit : %s", e)


def scoped(jobs: list, bank: str = "") -> list:
    """stages uniquement (hors alternance...), puis périmètre Luxembourg + France finance."""
    jobs = [j for j in jobs if not job_excluded(j)]
    kept = [j for j in jobs if job_in_scope(j)]
    if len(kept) < len(jobs):
        dropped = [j for j in jobs if not job_in_scope(j)]
        log.debug("périmètre : %d offre(s) écartée(s), ex. %s", len(dropped), [(j["title"], j.get("location")) for j in dropped][:3])
        _warn_dropped(bank, dropped)
    return kept


def migrate_scope(known: dict, bank: str, jobs: list) -> None:
    """Anti-flot : 1re fois qu'une source est vue avec le périmètre LU+FR, ses offres françaises actuelles sont
    mémorisées sans alerte. Les offres LU jamais vues restent alertables."""
    meta = known.get(SCOPE_KEY)
    if not isinstance(meta, dict) or meta.get("version") != SCOPE_VERSION:
        meta = known[SCOPE_KEY] = {"version": SCOPE_VERSION, "sources": []}
    if bank in meta["sources"]:
        return
    if bank in known:
        fr = [str(j["id"]) for j in scoped(jobs, bank) if not is_luxembourg(j.get("location") or "", j.get("country"))]
        known[bank] = sorted(set(known[bank]) | set(fr))
        log.info("%s : périmètre France ajouté, %d offre(s) FR mémorisée(s) sans alerte", bank, len(fr))
    meta["sources"] = sorted(set(meta["sources"]) | {bank})


def unique_ids(bank: str, jobs: list) -> list:
    """Ecarte les offres sans id (None, vide : « None » serait mémorisé et avalerait les suivantes) et garde la
    première de chaque id (deux entrées de même id = deux cartes sinon)."""
    out, ids = [], set()
    for j in jobs:
        jid = j.get("id")
        if jid is None or not str(jid).strip():
            log.warning("%s : offre sans id ignorée (%s)", bank, str(j.get("title"))[:80])
        elif str(jid) not in ids:
            ids.add(str(jid))
            out.append(j)
    return out


def process_bank(known: dict, bank: str, fetch) -> int:
    """Renvoie le nombre d'alertes envoyées."""
    jobs = unique_ids(bank, scoped(fetch_with_retry(bank, fetch), bank))
    if bank not in known:  # premier passage : on mémorise sans alerter ([] = vraiment 0 stage, une source cassée lève)
        known[bank] = [str(j["id"]) for j in jobs if not prepub.has(bank, j["id"])]  # déjà signalée avant publication : sera dite « publiée »
        log.info("%s : base initialisée (%d stages)", bank, len(jobs))
        return 0
    seen = set(known[bank])
    migrated = set()
    meta = known.get(SCOPE_KEY) if isinstance(known.get(SCOPE_KEY), dict) else {}
    if bank not in meta.get("legacy_done", ()) and any(j.get("legacy_ids") for j in jobs):
        # migration d'id, UNE seule fois par source : un ancien id périmé (offre disparue avant la migration) resterait
        # en base et avalerait plus tard, sans alerte, une NOUVELLE offre réutilisant ce slug/code.
        for j in jobs:  # un ancien id deja memorise (legacy_ids) -> le nouvel id est connu, sans alerte
            hit = seen & {str(x) for x in j.get("legacy_ids", ())}
            if str(j["id"]) not in seen and hit:
                seen.add(str(j["id"]))
                migrated |= hit
        meta = known.setdefault(SCOPE_KEY, {"version": SCOPE_VERSION, "sources": []})
        meta["legacy_done"] = sorted(set(meta.get("legacy_done", ())) | {bank})
    # l'ancien id est retire une fois migre : sinon un id réutilisé plus tard (code de programme...) passerait pour vu
    migrated -= {str(j["id"]) for j in jobs}
    if migrated:
        seen -= migrated
        known[bank] = sorted(seen)
    new = [j for j in jobs if str(j["id"]) not in seen]
    verdict = _watch(bank, len(jobs), new, len(seen))
    if verdict == "hold":
        log.warning("%s : %d nouvelles offres d'un coup (stock %d) : alertes retenues", bank, len(new), len(seen))
        return 0
    if _halted and new:
        log.warning("%s : %d offre(s) à envoyer retenue(s) (état non inscriptible ce passage)", bank, len(new))
        return 0
    if verdict == "recap":
        sent = 0
        for text, chunk in split_recap(bank, new):
            if not send_telegram_message(text):
                break  # offres non montrées : non marquées vues, retentées au prochain passage
            seen |= {str(j["id"]) for j in chunk}  # marquées vues seulement une fois leur message parti
            prepub.discard(bank, [j["id"] for j in chunk])
            known[bank] = sorted(seen)
            sent += 1
            if not _persist(known):
                break
        log.info("%s : lot de %d offres confirmé, %d message(s) de récapitulatif envoyé(s)", bank, len(new), sent)
        return sent
    sent = 0
    for j in new:
        try:
            was_pre = prepub.has(bank, j["id"])
            if send_telegram_message(format_card(bank, j, published=was_pre), with_letter_button=True,
                                     apply_url=apply_url_for(j["url"])):
                seen.add(str(j["id"]))
                if was_pre:
                    prepub.discard(bank, [j["id"]])
                known[bank] = sorted(seen)  # mémorisé tout de suite : un crash ensuite ne cause pas de doublon
                sent += 1
                if not _persist(known):  # sur disque : un kill pendant la boucle d'envoi ne renvoie pas les alertes
                    break  # état non écrit (disque plein ?) : on n'envoie plus rien ce passage
        except Exception as e:
            log.error("%s : erreur sur l'offre %s : %s", bank, j.get("id"), e)
        time.sleep(0.5)
    log.info("%s : %d stages, %d nouveau(x), %d alerte(s)", bank, len(jobs), len(new), sent)
    return sent


def _handle(known: dict, bank: str, status: str, res, dd) -> None:
    try:
        if status == "err":
            raise res
        record_raw_count(bank, len(res))  # brut, avant filtres : source tombée à 0 = alerte admin
        migrate_scope(known, bank, res)
        dd.observe(known, bank, res)  # anti-doublons agrégateurs (dedup.py)
        if process_bank(known, bank, lambda jobs=res: jobs):
            _persist(known)  # kill en cours de passage : pas de doublon
    except Exception as e:
        log.error("%s : erreur %s: %s", bank, type(e).__name__, e)
        _record_health_safe(bank, e)
    else:
        _record_health_safe(bank)


WORKERS = 8  # sources téléchargées en parallèle (sites différents) ; état, alertes et santé restent séquentiels


def _record_health_safe(bank: str, error=None):
    """Santé d'une source sans jamais interrompre la boucle as_completed (les autres sources doivent être traitées)."""
    try:
        record_health(bank, error)
    except Exception as e:
        log.error("%s : santé non enregistrée (%s: %s)", bank, type(e).__name__, e)


def _fetch_task(bank: str, fetch, deadline):
    if deadline is not None and time.monotonic() > deadline:
        return "skip", None
    try:
        return "ok", fetch_with_retry(bank, fetch)
    except Exception as e:
        return ("cooled" if http_util.is_workday_cooled(e) else "err"), e  # cooled = reporté, ni santé ni échec


def main(deadline: float = None):
    """deadline (time.monotonic()) : au-delà, plus aucune nouvelle source n'est lancée."""
    global _halted
    _halted = False
    check_disk_space()
    known = load_known()
    disabled = load_disabled()  # kill-switch relu à chaque passage
    for bank in (b for b in SOURCES if b in disabled):
        log.warning("%s : source désactivée (config/sources_disabled.json), sautée", bank)
    todo = http_util.start_pass([(bank, fetch) for bank, fetch in SOURCES.items() if bank not in disabled])  # Workday : cadence
    skipped, deferred, dd = [], [], dedup.Seen(display_name, persist=True)
    try:
        with ThreadPoolExecutor(max_workers=WORKERS) as pool, ThreadPoolExecutor(max_workers=1) as wd_pool:
            futures = {(wd_pool if http_util.source_uses_workday(f) else pool).submit(_fetch_task, b, f, deadline): b for b, f in todo}
            for fut in as_completed(futures):  # traitement dans le thread principal, au fil des arrivées
                bank = futures[fut]
                status, res = fut.result()
                if status == "skip":
                    skipped.append(bank)
                elif status == "cooled": log.warning("%s : %s", bank, http_util.WorkdayCooled.MSG)  # Workday : worker dédié
                elif status == "ok" and bank in dedup.AGGREGATORS:
                    deferred.append((bank, res))  # après les sites d'entreprises : leurs offres alimentent dd
                else:
                    _handle(known, bank, status, res, dd)
        for bank, res in sorted(deferred, key=lambda t: list(SOURCES).index(t[0])):
            _handle(known, bank, "ok", res, dd)
        if skipped:
            log.warning("Budget de temps dépassé : %d source(s) sautée(s) (%s...)", len(skipped), skipped[0])
    finally:
        _persist(known), dd.save()  # dd.save : clés d'entreprise -> config/alerted_keys.json (anti-doublons persistant)


if __name__ == "__main__":
    import http_util
    logging.basicConfig(level=logging.INFO)
    http_util.install()
    main()
    http_util.log_counts()
