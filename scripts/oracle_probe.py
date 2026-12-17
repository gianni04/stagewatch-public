"""Sondage « avant la liste publique » des sites Oracle HCM (même concept que le scanner Schroders).

À chaque passage : on prend le plus grand numéro d'offre connu (liste publique ou sondage précédent)
et on interroge l'API détail sur les WINDOW numéros suivants. Une offre peut exister dans l'API
avant d'apparaître dans la liste publique (vu chez Schroders : 2295 et 2296 absents de la liste).
Les hôtes ont un robots.txt en 404 (RFC 9309 : pas de restriction), vérifié le 23/10/2026.

Les offres trouvées ne sont PAS enregistrées dans config/banks_known.json : une offre repérée
peut être retirée avant publication (EdR n° 3089, 28/10/2026). Quand elle est vraiment publiée,
banks_scanner envoie une seconde alerte, avec le bouton Postuler.
"""
import json
import logging
import os
import sys
from concurrent.futures import ThreadPoolExecutor

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from notify_telegram import send_telegram_message, esc, atomic_write, load_state
import prepub
from scope import domain_line, in_scope
from banks_scanner import load_known
from internship_filter import keep_internship

log = logging.getLogger("oracle_probe")

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(BASE_DIR, "config", "oracle_probe_state.json")
UA = {"User-Agent": "StageWatch/1.0 (personal internship watch; robots-aware)", "Accept": "application/json"}
WINDOW = 40

# nom (= clé de SOURCES dans banks_scanner), hôte, site
HOSTS = [
    ("Edmond de Rothschild", "evht.fa.ocs.oraclecloud.eu", "CX_7001"),
    ("ESM (Mécanisme européen de stabilité)", "ebuz.fa.em2.oraclecloud.com", "CX"),
    ("CSC (ex-Intertrust) Luxembourg", "hczw.fa.us2.oraclecloud.com", "CX_1001"),
    ("BNY Luxembourg", "eofe.fa.us2.oraclecloud.com", "BNY-Careers"),
    ("Lazard", "icbpjb.fa.ocs.oraclecloud.com", "LazardStudentCareers"),
    ("UBP Luxembourg", "iaadtu.fa.ocs.oraclecloud.eu", "CX_1"),
    ("Société Générale Luxembourg", "fa-erng-saasfaprod1.fa.ocs.oraclecloud.com", "CX_1"),  # ids = ceux de sg.py
    ("EFG Bank Luxembourg", "fa-eqai-saasfaprod1.fa.ocs.oraclecloud.com", "CX_1001"),
]


def public_max(s, host, site):
    finder = f"findReqs;siteNumber={site},limit=200,offset=0,sortBy=POSTING_DATES_DESC"
    r = s.get(f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions",
              params={"onlyData": "true", "expand": "requisitionList", "finder": finder}, timeout=30)
    r.raise_for_status()
    ids = [int(x["Id"]) for x in r.json()["items"][0]["requisitionList"] if str(x["Id"]).isdigit()]
    if not ids:
        raise RuntimeError(f"{host}: liste publique vide (anomalie)")
    return max(ids)


ERR = object()  # détail illisible (réseau / HTTP / JSON) : différent de « id inexistant » (None)


def detail(s, host, site, jid):
    """Offre (dict), None si l'id n'existe pas (HTTP 200, items vides), ERR sur erreur réseau / HTTP / JSON."""
    url = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
           f"?expand=all&onlyData=true&finder=ById;Id=%22{jid}%22,siteNumber={site}")
    try:
        r = s.get(url, timeout=15)
        if r.status_code != 200:
            return ERR
        items = r.json().get("items", [])
    except (requests.RequestException, ValueError):
        return ERR
    return items[0] if items else None


def card(bank, job, url):
    return (
        f"🚀 <b>REPÉRÉ AVANT LA LISTE PUBLIQUE ({esc(bank.upper())})</b>\n"
        f"<i>Pas encore publiée : la candidature peut ne pas être ouverte. Nouvelle alerte quand elle le sera.</i>\n\n"
        f"🏢 <b>Entreprise :</b> {esc(bank)}\n"
        f"💼 <b>Poste :</b> {esc(job.get('Title', ''))}\n"
        f"📍 <b>Lieu :</b> {esc(job.get('PrimaryLocation') or 'Luxembourg')}{domain_line(job.get('Title', ''))}\n"
        f"🔗 <b>Lien :</b> <a href=\"{esc(url)}\">Consulter l'offre</a>"
    )


def main():
    state = load_state(STATE_FILE, {}, lambda d: isinstance(d, dict) and all(isinstance(v, int) for v in d.values()))
    known = load_known()
    s = requests.Session()
    s.headers.update(UA)
    errors = []
    try:
        for bank, host, site in HOSTS:
            try:
                probe_host(s, state, known, bank, host, site)
            except Exception as e:
                log.error("sondage %s : erreur %s: %s", bank, type(e).__name__, e)
                errors.append(f"{bank}: {type(e).__name__}: {e}")
    finally:
        atomic_write(STATE_FILE, json.dumps(state, indent=2))
    if errors:  # remonté à check_all_offers -> santé de l'étape « Sondage Oracle »
        raise RuntimeError(" ; ".join(errors)[:300])


def probe_host(s, state, known, bank, host, site):
    floor = max(public_max(s, host, site), state.get(host, 0))
    ids = range(floor + 1, floor + WINDOW + 1)
    with ThreadPoolExecutor(8) as ex:
        res = list(zip(ids, ex.map(lambda j: detail(s, host, site, j), ids)))
    # jamais au-delà du premier id en erreur : il sera re-sondé au prochain passage (il pourrait être une offre)
    cut = next((i for i, (_, job) in enumerate(res) if job is ERR), len(res))
    if cut < len(res):
        log.warning("sondage %s : erreur sur le numéro %d, fenêtre arrêtée avant", bank, res[cut][0])
    hits = {jid: job for jid, job in res[:cut] if job}
    seen = set(known.get(bank, []))
    for jid, job in hits.items():
        title, loc = job.get("Title") or "", job.get("PrimaryLocation") or ""
        in_perimeter = in_scope(loc, title, job.get("PrimaryLocationCountry"))  # LU (tout) + France (finance)
        if in_perimeter and keep_internship(title) and str(jid) not in seen \
                and not prepub.has(bank, jid):  # déjà signalée (scan par numéro) : pas de seconde carte
            url = f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{jid}"
            # pas de bouton Postuler (page souvent « no longer available » avant publication) et pas
            # d'écriture dans banks_known.json : banks_scanner enverra la carte « maintenant publiée » (avec Postuler) quand l'offre le sera (prepub.py).
            if not send_telegram_message(card(bank, job, url), with_letter_button=True):
                log.warning("sondage %s : envoi échoué pour le numéro %d, état non avancé (retenté)", bank, jid)
                break
            prepub.add(bank, [jid])  # banks_scanner dira « maintenant publiée » quand la liste l'aura
            import schroders_internships_scanner as sis  # scan par numéro (EdR, Lazard) : même offre, pas de seconde alerte
            for tgt in (sis.EDR, sis.LAZARD):
                if host == tgt.host:
                    sis.save_known([jid], tgt)
        state[host] = jid  # la fenêtre avance seulement après envoi réussi (ou offre hors périmètre)
    log.info("sondage %s : numéros %d-%d, %d trouvé(s)", bank, floor + 1, floor + WINDOW, len(hits))


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
