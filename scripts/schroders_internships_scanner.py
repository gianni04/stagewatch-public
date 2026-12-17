"""Scan par numéro d'offre sur l'API détail Oracle HCM, réutilisable : un `Target` par employeur
(Schroders par défaut ; Edmond de Rothschild = second Target, plage restreinte, état dans config/edr_*.json).

Les offres existent parfois par lien direct sans figurer dans la liste publique : on interroge donc chaque numéro.
Stages uniquement (filtre de titre `is_internship`), tous pays (aucun filtre Luxembourg pour ces deux employeurs)."""
import os
import sys
import re
import json
import time
import logging
import datetime
import threading
import requests
from concurrent.futures import ThreadPoolExecutor

# Importer notify_telegram
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import prepub
from scan_filters import is_internship, lu_fr_perimeter
from schroders_card import COUNTRIES, card_text, is_unpublished  # noqa: F401  (ré-export)
from notify_telegram import (send_telegram_message, esc, apply_url_for, atomic_write, load_state, load_health,
                             save_health, health_slot)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
KNOWN_FILE = os.path.join(CONFIG_DIR, "schroders_known_internships.json")
# date du dernier scan complet (un seul par jour au maximum)
SCAN_STATE_FILE = os.path.join(CONFIG_DIR, "schroders_scan_state.json")
# après un scan complet en échec : pas de nouvel essai avant ce délai (secondes)
SCAN_RETRY_DELAY = 2 * 3600
SCAN_STUCK_AFTER = 6 * 3600  # scan en échec depuis plus que ça (essais de 2 h en 2 h) : alerte admin
BOUND_ALERT_RATIO = 0.9  # plus grand id existant > 90 % de la borne haute : penser à élargir la plage
_MAX_SEEN = {}  # nom de cible -> plus grand id existant (offre de tout type) vu pendant le scan en cours

# User-Agent honnête. robots.txt de ekbq.fa.em2.oraclecloud.com vérifié à la main le 2026-10-29 :
# HTTP 404 (aucun fichier) -> aucune règle Disallow, donc rien à départager (règle la plus longue gagne) : tout est autorisé.
USER_AGENT = "StageWatch/1.0 (veille de stages étudiants au Luxembourg; respecte robots.txt)"
LIST_URL = ("https://ekbq.fa.em2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
            "?onlyData=true&expand=requisitionList.secondaryLocations"
            "&finder=findReqs;siteNumber=CX_1001,facetsList=NONE,limit={limit},offset={offset}")
LIST_PAGE = 200  # le serveur plafonne à 200 par page (vérifié : limit=999 renvoie limit=200)
LIST_MAX_PAGES = 10

SCAN_MIN = 0
SCAN_MAX = 5000
# plafond du scan (~75 s en temps normal) : un réseau « trou noir » ne doit pas manger le budget du passage
SCAN_BUDGET = 240
SLICE_MARGIN = 60  # s : une tranche (slice_size x min_gap) ne démarre que si le budget restant la dépasse de ça (sondage Oracle derrière)
SCOPE = "stages-tous-pays-v1"  # change -> un scan complet re-mémorise sans alerte les stages devenus visibles

log = logging.getLogger("schroders")


class Target:
    """Un employeur Oracle HCM scanné par numéro. known_file / state_file None = ceux du module (Schroders)."""

    def __init__(self, name, label, host, ui_site, scan_min, scan_max, known_file=None, state_file=None,
                 list_url=None, detail_site=None, workers=10, min_gap=0.0, slice_size=None, timeout=3.5,
                 stop_on_block=False, banks_key=None, scope=SCOPE, perimeter=None, alert_above=None):
        self.name, self.label, self.host, self.ui_site = name, label, host, ui_site
        self.scan_min, self.scan_max = scan_min, scan_max
        self.known_file, self.state_file, self.list_url = known_file, state_file, list_url
        self.detail_site = detail_site  # siteNumber ajouté au finder de détail (None = omis)
        self.workers, self.min_gap, self.slice_size, self.timeout = workers, min_gap, slice_size, timeout  # min_gap : écart global minimal (s) entre deux départs de requêtes
        self.stop_on_block = stop_on_block  # HTTP 403/429 : balayage interrompu (hôte qui se défend)
        self.banks_key = banks_key  # clé de banks_known.json : une offre déjà connue par la liste n'est pas ré-alertée
        self.scope = scope
        self.perimeter = perimeter  # None = tous pays ; sinon job -> bool (Lazard : Luxembourg + France finance)
        self.alert_above = alert_above  # id au-delà duquel scan_watch alerte (défaut : 90 % de scan_max)

    @property
    def kfile(self):
        return self.known_file or KNOWN_FILE

    @property
    def sfile(self):
        return self.state_file or SCAN_STATE_FILE

    def job_url(self, jid):
        return f"https://{self.host}/hcmUI/CandidateExperience/en/sites/{self.ui_site}/job/{jid}"

    def detail_url(self, jid):
        sn = f",siteNumber={self.detail_site}" if self.detail_site else ""
        return (f"https://{self.host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
                f"?expand=all&onlyData=true&finder=ById;Id=%22{jid}%22{sn}")


SCHRODERS = Target("Schroders", "SCHRODERS", "ekbq.fa.em2.oraclecloud.com", "Schroders-Careers",
                   SCAN_MIN, SCAN_MAX, list_url=LIST_URL)
# Plage EdR : balayage 0-10 000 du 2026-11-14 : ids valides 1954-3104 (dense dès 2355), aucun au-dessus de 3104.
# 1900-4000 = bande observée + ~900 ids de marge (~7 nouvelles offres/jour). 250 ids par passage, 1 requête / 0,8 s.
EDR = Target("Edmond de Rothschild", "EDMOND DE ROTHSCHILD", "evht.fa.ocs.oraclecloud.eu", "CX_7001",
             1900, 4000, known_file=os.path.join(CONFIG_DIR, "edr_known_internships.json"),
             state_file=os.path.join(CONFIG_DIR, "edr_scan_state.json"), detail_site="CX_7001",
             workers=3, min_gap=0.8, slice_size=250, timeout=15, stop_on_block=True,
             banks_key="Edmond de Rothschild")
# Lazard (LazardStudentCareers) : audit du 16/11, offres absentes de la liste publique. Plage publique 3730-6833, bande
# récente dense 6500-6841 (~3 à 12 ids/jour), calibrage du 18/11 : rien au-delà de 6841 (6842-6901 et 26 pas de 25 jusqu'à 7226).
# 6500-7300 = 4 tranches de 201 ids/jour, 1 requête/s ; alerte « borne » dès l'id 7000 (300 ids de marge). Périmètre LU + FR finance.
LAZARD = Target("Lazard", "LAZARD", "icbpjb.fa.ocs.oraclecloud.com", "LazardStudentCareers", 6500, 7300,
                known_file=os.path.join(CONFIG_DIR, "lazard_known_internships.json"),
                state_file=os.path.join(CONFIG_DIR, "lazard_scan_state.json"), detail_site="LazardStudentCareers",
                workers=2, min_gap=1.0, slice_size=201, timeout=15, stop_on_block=True, banks_key="Lazard",
                scope="stages-lu-fr-v1", perimeter=lu_fr_perimeter, alert_above=7000)


class _Bound:
    """Les fonctions du module avec `t` pré-rempli (pour une cible autre que Schroders)."""
    def __init__(self, t):
        self.t = t

    def __getattr__(self, name):
        fn = globals()[name]
        return lambda *a, **k: fn(*a, **k, t=self.t)

def _ops(t):
    """Schroders : le module lui-même (les tests y remplacent des fonctions) ; autre cible : enveloppe `_Bound`."""
    return sys.modules[__name__] if t is None or t is SCHRODERS else _Bound(t)

def load_known(t=None):
    """Ids déjà connus, ou None si absent (1er passage). Corrompu/vide -> renommé .corrupt-*, alerte, None (ré-init silencieuse)."""
    data = load_state((t or SCHRODERS).kfile, None, lambda d: isinstance(d, list))
    return None if data is None else set(str(x) for x in data)

def save_known(added, t=None):
    """Relit le fichier juste avant d'écrire, fusionne (union) avec `added`, écriture atomique."""
    t = t or SCHRODERS
    merged = (load_known(t) or set()) | set(str(x) for x in added)
    atomic_write(t.kfile, json.dumps(sorted(merged), indent=2))

def banks_seen(t):
    """Ids que la liste publique (banks_scanner) a déjà alertés / mémorisés pour cet employeur."""
    if not t.banks_key:
        return set()
    import banks_scanner
    return set(str(x) for x in banks_scanner.load_known().get(t.banks_key, []))

def banks_remember(t, ids):
    """Inscrit les ids alertés par le scan dans banks_known.json : la liste publique ne les ré-alertera pas.
    Sans effet si l'employeur n'a pas encore d'entrée (son 1er passage reste silencieux)."""
    if not t.banks_key or not ids:
        return
    import banks_scanner
    known = banks_scanner.load_known()
    if t.banks_key in known:
        known[t.banks_key] = sorted(set(known[t.banks_key]) | set(str(i) for i in ids))
        banks_scanner.save_known(known)

def fetch_public_list(session=None, t=None):
    """Liste publique (paginée) -> (offres, TotalJobsCount). Lève en cas d'erreur HTTP/JSON."""
    t = t or SCHRODERS
    session = session or requests.Session()
    jobs, total = [], None
    for _ in range(LIST_MAX_PAGES):
        r = session.get(t.list_url.format(limit=LIST_PAGE, offset=len(jobs)),
                        headers={"User-Agent": USER_AGENT}, timeout=15)
        r.raise_for_status()
        items = r.json().get("items", [])
        it = items[0] if items else {}
        batch = it.get("requisitionList", [])
        total = it.get("TotalJobsCount", total)
        jobs.extend(batch)
        if not batch or total is None or len(jobs) >= total:
            break
    if total is not None and len(jobs) < total:
        log.warning(f"Liste {t.name} incomplète : {len(jobs)}/{total} offres lues")
    return jobs, total

def list_internships(jobs):
    """Stages (tous pays) parmi les offres de la liste publique (Id converti en str)."""
    out = []
    for j in jobs:
        ctx = f"{j.get('RequisitionType', '')} {j.get('Category', '')}"
        if is_internship(j.get("Title", ""), ctx):
            j["Id"] = str(j.get("Id"))
            out.append(j)
    return out

def lu_internships(jobs):
    """Stages au Luxembourg seulement (schroders_startup_check, qui ne lit que la liste)."""
    return [j for j in list_internships(jobs) if j.get("PrimaryLocationCountry") == "LU"]

def _st(t):
    return load_state(t.sfile, {}, lambda d: isinstance(d, dict))

def _put_st(t, st):
    atomic_write(t.sfile, json.dumps(st, indent=2))

def full_scan_due(today=None, t=None):
    """Vrai si un scan est à faire : tranche en cours, ou pas réussi aujourd'hui, ou périmètre changé."""
    t = t or SCHRODERS
    today = today or datetime.date.today().isoformat()
    st = _st(t)
    if st.get("cursor") is None and st.get("last_full_scan") == today and st.get("scope") == t.scope:
        return False
    if time.time() - (_num(st.get("last_failed_attempt")) or 0) < SCAN_RETRY_DELAY:  # essai raté récent : on attend
        return False
    return True

def load_retry_ids(t=None):
    """Ids restés en erreur lors du dernier scan (état de la cible, clé retry_ids)."""
    ids = _st(t or SCHRODERS).get("retry_ids")
    return sorted({int(i) for i in ids if str(i).lstrip("-").isdigit()}) if isinstance(ids, list) else []

def save_retry_ids(ids, t=None):
    """Met à jour retry_ids sans toucher au reste de l'état (last_full_scan...)."""
    t = t or SCHRODERS
    st = dict(_st(t))
    if ids:
        st["retry_ids"] = sorted(ids)
    else:
        st.pop("retry_ids", None)
    _put_st(t, st)

def mark_full_scan(ok, today=None, retry_ids=None, t=None):
    t = t or SCHRODERS
    if ok:
        st = {"last_full_scan": today or datetime.date.today().isoformat(), "scope": t.scope}
        if retry_ids:
            st["retry_ids"] = sorted(retry_ids)
    else:
        st = dict(_st(t))
        st["last_failed_attempt"] = time.time()
    _put_st(t, st)

def mark_slice(t, next_id, retry_ids, init):
    """Tranche terminée : curseur avancé, ids en erreur cumulés, drapeau d'initialisation conservé."""
    st = dict(_st(t))
    st.update(cursor=next_id, retry_ids=sorted(retry_ids), init=init)
    st.pop("last_failed_attempt", None)
    _put_st(t, st)

def format_internship_card(job: dict, t=None, published: bool = False) -> str:
    """Fiche d'offre (texte dans schroders_card.py) ; t = Schroders par défaut."""
    return card_text(job, t or SCHRODERS, published)

class HostBlocked(Exception):
    """HTTP 403/429 : l'hôte demande qu'on s'arrête."""

def fetch_single_id(session, jid: int, t=None):
    """Retourne (offre ou None, erreur). Un id inexistant = HTTP 200 avec items vide : ce n'est pas une erreur.
    Retient tout stage, quel que soit le pays."""
    t = t or SCHRODERS
    try:
        r = session.get(t.detail_url(jid), timeout=t.timeout)
        if r.status_code == 200:
            items = r.json().get("items", [])
            if items:
                if jid > _MAX_SEEN.get(t.name, -1):
                    _MAX_SEEN[t.name] = jid
                job_data = items[0]
                title = job_data.get("Title", "")
                req_ctx = f"{job_data.get('RequisitionType', '')} {job_data.get('Category', '')}"
                if is_internship(title, req_ctx) and (t.perimeter is None or t.perimeter(job_data)):
                    job_data["Id"] = str(jid)
                    return job_data, False
            return None, False
        if t.stop_on_block and r.status_code in (403, 429):
            raise HostBlocked(f"HTTP {r.status_code}")
        return None, True
    except HostBlocked:
        raise
    except Exception:
        return None, True

def _session(workers):
    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    adapter = requests.adapters.HTTPAdapter(pool_connections=workers, pool_maxsize=workers, max_retries=1)
    session.mount("https://", adapter)
    session.mount("http://", adapter)
    return session

def _fetcher(t, session, deadline=None):
    """Appel d'un id : respecte la cadence (min_gap), le budget et l'arrêt sur blocage (403/429)."""
    ops, stop, gate, nxt = _ops(t), threading.Event(), threading.Lock(), [0.0]

    def one(jid):
        if stop.is_set() or (deadline is not None and time.monotonic() > deadline):
            return None, True  # budget épuisé / hôte bloquant : compté comme erreur -> scan invalide
        if t.min_gap:  # cadence globale : jamais de rafale, quel que soit le nombre de fils
            with gate:
                wait = nxt[0] - time.monotonic()
                if wait > 0:
                    time.sleep(wait)
                nxt[0] = time.monotonic() + t.min_gap
        try:
            res = ops.fetch_single_id(session, jid)
        except HostBlocked:
            stop.set()
            return None, True
        return res
    one.stop = stop
    return one

def scan_range(start_id: int, end_id: int, max_workers: int = 10, budget: float = SCAN_BUDGET, error_ids: list = None,
               t=None):
    """Stages trouvés. `error_ids` (liste vide fournie par l'appelant) reçoit les ids restés en erreur."""
    t = t or SCHRODERS
    deadline = time.monotonic() + budget
    one = _fetcher(t, _session(max_workers), deadline)
    internships = []
    errors = 0
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        futures = executor.map(one, range(start_id, end_id + 1))
        for jid, (res, err) in zip(range(start_id, end_id + 1), futures):
            if err:
                errors += 1
                if error_ids is not None:
                    error_ids.append(jid)
            if res:
                internships.append(res)
    total = end_id - start_id + 1
    if one.stop.is_set():
        raise RuntimeError(f"Scan {t.name} interrompu : l'hôte a répondu 403/429")
    if errors > 0.2 * total:
        late = " (budget de temps dépassé)" if time.monotonic() > deadline else ""
        raise RuntimeError(f"Scan {t.name} invalide : {errors}/{total} requêtes en échec (>20 %){late}")
    return internships

def scan_range_ids(ids, error_ids, max_workers: int = 10, t=None):
    """Re-scan d'une liste d'ids (ceux restés en erreur) : stages trouvés ; `error_ids` reçoit ceux encore en erreur."""
    t = t or SCHRODERS
    one = _fetcher(t, _session(max_workers))
    found = []
    with ThreadPoolExecutor(max_workers=max_workers) as executor:
        for jid, (res, err) in zip(ids, executor.map(one, ids)):
            if err:
                error_ids.append(jid)
            if res:
                found.append(res)
    return found

def _num(x):
    try:
        return float(x) or None
    except (TypeError, ValueError):
        return None
def scan_watch(t, failed, max_id=None, now=None):
    """Suivi du scan par numéro (source_health.json, clé "_scan"). failed : True essai raté, False réussi, None non lancé.
    Alertes admin, une fois chacune : en échec depuis plus de 6 h ; plus grand id > 90 % de la borne haute."""
    now = time.time() if now is None else now
    try:
        h = load_health()
        st = health_slot(h, "_scan", t.name)
        before = dict(st)
        if failed is True:
            st.setdefault("first_fail", now)
        elif failed is False:
            st.pop("first_fail", None), st.pop("stuck_alerted", None)
        first = st.get("first_fail") or (_num(_st(t).get("last_failed_attempt")) if failed is None else None)
        if first is not None and now - first > SCAN_STUCK_AFTER and not st.get("stuck_alerted"):
            st["stuck_alerted"] = send_telegram_message(f"⚠️ Scan par numéro {esc(t.name)} en échec depuis "
                                                        f"{(now - first) / 3600:.0f} h (essai toutes les 2 h)", admin=True)
        limit = t.alert_above or BOUND_ALERT_RATIO * t.scan_max
        if max_id and max_id > limit and not st.get("bound_alerted"):
            st["bound_alerted"] = send_telegram_message(f"⚠️ Scan par numéro {esc(t.name)} : id {max_id} trouvé, au-dessus "
                                                        f"de {limit:.0f} (borne haute {t.scan_max}) : élargir la plage ?", admin=True)
        if st != before:
            save_health(h)
    except Exception as e:  # la surveillance ne doit jamais faire échouer le scan
        log.error("suivi du scan %s : %s", t.name, e)

def main(t=None, deadline=None):
    """Un passage pour la cible `t` (Schroders par défaut). deadline : time.monotonic() de fin du budget global."""
    t = t or SCHRODERS
    ops = _ops(t)
    test_run = "--test-run" in sys.argv
    start_time = time.time()
    known_internship_ids = ops.load_known()  # None = 1er passage

    if test_run and t is SCHRODERS:  # gate check rapide sur la zone active, sans toucher aux états
        scan_range(2145, 2165, max_workers=10)
        print("SCAN_COMPLETE_SUCCESS")
        return
    remaining = None if deadline is None else deadline - time.monotonic()
    if remaining is not None and remaining < 30:
        log.warning(f"{t.name} : budget du passage presque épuisé, scan sauté")
        return "not_run"
    if t.slice_size and remaining is not None and remaining < t.slice_size * t.min_gap + SLICE_MARGIN             and ops.full_scan_due():  # tranche impossible à finir : ni échec (délai de 2 h) ni sondage Oracle sauté
        log.warning(f"{t.name} : {remaining:.0f} s de budget pour une tranche de {t.slice_size * t.min_gap:.0f} s, scan sauté")
        return "not_run"

    # 1) liste publique : quelques requêtes à chaque passage (Schroders ; EdR a sa source « liste » dans banks_scanner)
    results, list_err = {}, None
    if t.list_url:
        try:
            jobs, total = ops.fetch_public_list()
            found = list_internships(jobs)
            results.update({j["Id"]: j for j in found})
            log.info(f"Liste publique {t.name} : {len(jobs)} offres lues (total {total}), {len(found)} stage(s).")
        except Exception as e:
            list_err = e
            log.error(f"Liste publique {t.name} indisponible : {e}")

    # 2) scan de la plage : complet une fois par jour au maximum (EdR : tranches de slice_size ids par passage)
    scan_ran, scan_done, scan_err = False, True, None
    err_ids, retry_ids, pending, init, hi = [], None, None, "", None
    if ops.full_scan_due():
        st = _st(t)
        cursor = st.get("cursor")
        lo = cursor if isinstance(cursor, int) and t.scan_min <= cursor <= t.scan_max else t.scan_min
        hi = min(lo + t.slice_size - 1, t.scan_max) if t.slice_size else t.scan_max
        if lo == t.scan_min:  # début de balayage : silencieux jusqu'à la fin s'il s'agit d'une init
            if known_internship_ids is None or not st.get("last_full_scan"):
                init = "all"  # 1re init : tout le stock déjà en ligne est mémorisé sans alerte
            elif st.get("scope") != t.scope:
                init = "nonlu"  # périmètre élargi à tous les pays : seuls les stages hors Luxembourg sont mémorisés
        else:
            init = st.get("init") or ""
        try:
            budget = SCAN_BUDGET if remaining is None else max(30, min(SCAN_BUDGET, remaining - 15))
            scanned = ops.scan_range(lo, hi, max_workers=t.workers, budget=budget, error_ids=err_ids)
            results.update({str(j["Id"]): j for j in scanned})
            scan_ran, scan_done = True, hi >= t.scan_max
            log.info(f"Scan {t.name} {lo}-{hi} effectué : {len(scanned)} stage(s).")
        except Exception as e:
            scan_err = e
            mark_full_scan(False, t=t)
            log.error(f"Scan {t.name} en échec : {e}")
    else:
        log.info(f"Scan {t.name} non lancé (déjà effectué aujourd'hui ou essai raté récent).")
    scan_watch(t, True if scan_err else (False if scan_ran else None), _MAX_SEEN.pop(t.name, None) if scan_ran else None)
    if not scan_ran or t.slice_size:  # ids en erreur du dernier scan : re-scannés à chaque passage jusqu'à réussite
        retry_ids = ops.load_retry_ids()
        if retry_ids:
            err2 = []
            found = ops.scan_range_ids(retry_ids, err2)
            results.update({str(j["Id"]): j for j in found})
            pending = err2  # écrit après les envois (un kill avant ne doit pas perdre les offres trouvées)
            log.info(f"{t.name} : {len(retry_ids)} id(s) repris, {len(found)} stage(s), {len(err2)} encore en erreur.")

    # 1re initialisation : jamais sans la couverture complète (sinon un scan ultérieur alerterait tout le stock)
    if known_internship_ids is None and not scan_ran:
        raise RuntimeError(f"Initialisation {t.name} impossible sans scan complet ({scan_err or list_err or 'scan non dû'})")
    if list_err and not scan_ran:  # liste publique en panne et pas de scan complet pour compenser
        raise RuntimeError(f"{t.name} : liste publique en échec ({list_err}), "
                           f"scan complet {'en échec (' + str(scan_err) + ')' if scan_err else 'non dû'}")

    known = known_internship_ids or set()
    listed = banks_seen(t) | (prepub.ids(t.banks_key) if t.banks_key else set())  # déjà alertés (liste, sondage, 1re carte) : jamais ré-alertés
    # silencieux : stock déjà en ligne à l'initialisation (tout si 1re init ; seulement hors Luxembourg si le
    # périmètre s'élargit sur une base existante : un nouveau stage LU reste alertable)
    silent = [i for i, j in results.items() if i not in known and (i in listed or init == "all" or (
        init == "nonlu" and j.get("PrimaryLocationCountry") != "LU"))]
    new_internships = [j for i, j in results.items() if i not in known and i not in silent]
    if silent or known_internship_ids is None:
        ops.save_known(silent)  # crée le fichier dès la 1re tranche : sinon la base resterait « absente »
        log.info(f"{t.name} : {len(silent)} stage(s) mémorisé(s) sans alerte (déjà en ligne / déjà alertés par la liste).")
    log.info(f"{t.name} : {len(results)} stage(s) vus, {len(new_internships)} nouveau(x), "
             f"scan {'oui' if scan_ran else 'non'} ({round(time.time() - start_time, 1)}s).")
    for j in new_internships:
        unpub = is_unpublished(j)
        # offre non publiée : pas de bouton Postuler (comme oracle_probe), la page de candidature est fermée
        if send_telegram_message(format_internship_card(j, t), with_letter_button=True,
                                 apply_url=None if unpub else apply_url_for(t.job_url(j["Id"]))):
            ops.save_known([j["Id"]])  # non envoyé -> retenté au prochain passage
            if unpub:  # pas dans banks_known : la liste publique enverra la carte « maintenant publiée »
                prepub.add(t.banks_key or t.name, [j["Id"]])
            else:
                banks_remember(t, [j["Id"]])
        time.sleep(0.5)
    if not t.banks_key:  # sans liste dans banks_scanner (Schroders) : c'est ce scan qui voit la publication
        for i, j in results.items():
            if i in known and not is_unpublished(j) and prepub.has(t.name, i):
                if send_telegram_message(format_internship_card(j, t, published=True), with_letter_button=True,
                                         apply_url=apply_url_for(t.job_url(i))):
                    prepub.discard(t.name, [i])
                time.sleep(0.5)
    if scan_ran and not scan_done:  # tranche terminée, la suite au prochain passage
        left = (pending if pending is not None else retry_ids or [])
        mark_slice(t, hi + 1, set(left) | set(err_ids), init)
    elif scan_ran:
        mark_full_scan(True, retry_ids=set(err_ids) | set(pending or []), t=t)  # (<= 20 %) re-scannés aux passages suivants
    elif pending is not None:
        save_retry_ids(pending, t=t)
    if scan_err and not t.list_url:  # pas de liste pour compenser : panne signalée à record_health (étape de check_all_offers)
        raise RuntimeError(f"{t.name} : scan par numéro en échec ({scan_err})")
    return "not_run" if not scan_ran and not scan_err else None  # rien tenté ce passage : à ne pas compter comme un succès

if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
