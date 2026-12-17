import logging
import logging.handlers
import os
import re
import sys
import time
import requests
from datetime import datetime, timedelta

from notify_telegram import send_telegram_message, atomic_write, quarantine, load_health, save_health, \
    record_health, mask_token, load_disabled, esc, FAILS_BEFORE_ALERT, disabled_status
import http_util

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_DIR = os.path.join(BASE_DIR, "config")
LOG_DIR = os.path.join(BASE_DIR, "logs")
BUDGET = 12 * 60  # s : au-delà, les étapes / sources restantes sont sautées (tâche toutes les 15 min)

log = logging.getLogger("check_all_offers")


class _MaskToken(logging.Filter):
    """Filet de sécurité : aucun token Telegram dans scan.log, même via une exception tierce."""
    def filter(self, record):
        record.msg, record.args = mask_token(record.getMessage()), None
        if record.exc_info and not record.exc_text:
            record.exc_text = mask_token(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = mask_token(record.exc_text)
        return True


def setup_logging():
    """logs/scan.log, rotation 1 Mo x 3 (pythonw : les print() vont dans le vide)."""
    root = logging.getLogger()
    if any(isinstance(h, logging.handlers.RotatingFileHandler) for h in root.handlers):
        return
    os.makedirs(LOG_DIR, exist_ok=True)
    h = logging.handlers.RotatingFileHandler(os.path.join(LOG_DIR, "scan.log"), maxBytes=1_000_000,
                                             backupCount=10, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s", "%Y-%m-%d %H:%M:%S"))
    h.addFilter(_MaskToken())
    root.addHandler(h)
    root.setLevel(logging.INFO)


def check_schroders(deadline=None):
    """Vérifie Schroders via le scanner de stages par numéro (0 à 5000, tous pays, plafonné à SCAN_BUDGET)."""
    import schroders_internships_scanner
    schroders_internships_scanner.main(deadline=deadline)
    return "Vérification Schroders (stages uniquement) terminée."

# « no Graduate Programme intake for <année> » : n'importe quelle année, espaces/nbsp tolérés
QUINTET_CLOSED_RE = re.compile(r"no\s+Graduate\s+Programme\s+intake\s+for\s+\d{4}", re.I)
QUINTET_STATES = ("CLOSED", "OPEN_OR_CHANGED")
QUINTET_CHANGED = "ℹ️ Quintet : la page Graduate & Interns a changé"

def check_quintet(deadline=None):
    """Vérifie si la page Graduate & Interns de Quintet mentionne de nouvelles informations.
    Alerte uniquement la transition CLOSED -> OPEN_OR_CHANGED (pas la fermeture)."""
    cache_file = os.path.join(CONFIG_DIR, "quintet_state.txt")
    url = "https://www.quintet.com/en-gb/your-career-at-quintet/graduates-and-interns"
    headers = {
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    }

    resp = requests.get(url, headers=headers, timeout=15)
    if resp.status_code != 200:
        raise RuntimeError(f"Quintet : HTTP {resp.status_code} (page non vérifiée, état inchangé)")

    current_state = "CLOSED" if QUINTET_CLOSED_RE.search(resp.text) else "OPEN_OR_CHANGED"

    prev_state = None
    if os.path.exists(cache_file):
        with open(cache_file, "r", encoding="utf-8", errors="replace") as f:
            prev_state = f.read().strip()
        if prev_state not in QUINTET_STATES:  # vide ou illisible : quarantaine + ré-init silencieuse
            quarantine(cache_file, f"contenu inattendu : {prev_state[:40]!r}")
            prev_state = None

    if not prev_state:
        _write_state(cache_file, current_state)
        return f"Quintet : État initial enregistré ({current_state})."
    if prev_state == current_state:
        return f"Quintet : Aucun changement ({current_state})."
    if not (prev_state == "CLOSED" and current_state == "OPEN_OR_CHANGED"):
        _write_state(cache_file, current_state)  # fermeture : on mémorise sans alerter
        return f"Quintet : état {prev_state} -> {current_state} (sans alerte)."
    # les offres elles-mêmes sont alertées par sources/quintet.py : ici, simple information
    msg = f"{esc(QUINTET_CHANGED)}\n🔗 <a href=\"{url}\">Voir la page</a>"
    if not send_telegram_message(msg):
        return "Quintet : changement détecté mais envoi Telegram échoué (retenté au prochain passage)."
    _write_state(cache_file, current_state)
    return "Quintet : Changement détecté et notifié sur Telegram !"

def _write_state(path, value):
    atomic_write(path, value)

def check_banks(deadline=None):
    """Toutes les sources de banks_scanner.SOURCES (stages Luxembourg) ; santé suivie par source."""
    import banks_scanner
    banks_scanner.main(deadline)
    return "Vérification banques Luxembourg terminée."

class NotRun(str):
    """Résultat d'une étape qui n'a rien tenté : ni succès ni échec, rien n'est enregistré dans la santé."""


_edr_ran = False  # une tranche EdR (~200 s) a eu lieu dans ce passage : Lazard (~200 s) attend le suivant (budget de 12 min)

def check_edr_scan(deadline=None):
    """Edmond de Rothschild : scan par numéro (stages tous pays), par tranches ; plafonné au budget du passage."""
    global _edr_ran
    import schroders_internships_scanner as sis
    try:
        res = sis.main(sis.EDR, deadline)
    except Exception:
        _edr_ran = True
        raise
    _edr_ran = _edr_ran or res != "not_run"
    if res == "not_run":
        return NotRun("Scan par numéro Edmond de Rothschild non lancé (déjà fait aujourd'hui, essai raté récent ou "
                      "budget) : santé inchangée.")
    return "Scan par numéro Edmond de Rothschild terminé."

def check_lazard_scan(deadline=None):
    """Lazard : scan par numéro (stages LU + France finance), par tranches ; plafonné au budget du passage."""
    import schroders_internships_scanner as sis
    if _edr_ran:
        return NotRun("Scan par numéro Lazard reporté : une tranche EdR a déjà eu lieu dans ce passage : santé inchangée.")
    if sis.main(sis.LAZARD, deadline) == "not_run":
        return NotRun("Scan par numéro Lazard non lancé (déjà fait aujourd'hui, essai raté récent ou budget) : "
                      "santé inchangée.")
    return "Scan par numéro Lazard terminé."

def check_oracle(deadline=None):
    import oracle_probe
    oracle_probe.main()
    return "Sondage Oracle terminé."

LISTENER_LOCK = os.path.join(LOG_DIR, "telegram_listener.lock")  # tenu par telegram_listener.py (msvcrt, octet 0)


def listener_running(lock_path: str = None):
    """True si le listener du bouton « Lettre de motivation » tient son verrou, False s'il est libre (arrêté ou
    jamais lancé), None si on ne peut pas le savoir. Essai NON bloquant, relâché aussitôt : ne démarre rien et
    n'entrave pas un listener en marche (même technique que acquire_lock de telegram_listener)."""
    path = lock_path or LISTENER_LOCK
    if not os.path.exists(path):
        return False  # pas de fichier : jamais lancé (on ne le crée pas)
    try:
        f = open(path, "a+")
    except OSError:
        return None
    try:
        try:
            import msvcrt
            f.seek(0)
            try:
                msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                return True  # verrou tenu par le listener
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        except ImportError:
            import fcntl
            try:
                fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(f, fcntl.LOCK_UN)
        return False
    except OSError:
        return None
    finally:
        f.close()


def _down_for_over_24h(h: dict, down: list, now: datetime = None) -> list:
    """[(source, date de début)] des sources de `down` dont la panne (champ `since`) a plus de 24 h."""
    now = now or datetime.now()
    out = []
    for k in down:
        since = h[k].get("since")
        try:
            if now - datetime.strptime(since, "%d/%m/%Y %H:%M") > timedelta(hours=24):
                out.append((k, since))
        except (TypeError, ValueError):
            continue
    return out


def daily_heartbeat():
    """Premier passage du jour : « Bot actif : N sources OK, M en panne (liste) ». « OK » = passée AUJOURD'HUI et
    sous le seuil d'échecs : l'état d'hier ne prouve pas que le bot tourne."""
    h = load_health()
    today = datetime.now().strftime("%Y-%m-%d")
    if h.get("_vie") == today:
        return
    seen = h.get("_seen") if isinstance(h.get("_seen"), dict) else {}
    names = [k for k in h if not k.startswith("_") and isinstance(h[k], dict)]
    maint = [k for k in names if h[k].get("maint") == today]
    down = [k for k in names if h[k].get("fails", 0) >= FAILS_BEFORE_ALERT and k not in maint]
    disabled, disabled_err = disabled_status()
    off = [k for k in names if k in disabled]  # désactivées exprès : ni OK, ni « pas tourné »
    stale = [k for k in names if seen.get(k) != today and k not in maint and k not in down and k not in off]
    ok = len(names) - len(down) - len(maint) - len(stale) - len(off)
    msg = f"🤖 Bot actif : {ok} sources OK, {len(down)} en panne"
    if down:
        msg += " (" + esc(", ".join(down)) + ")"
    long_down = _down_for_over_24h(h, down)
    if long_down:  # une panne déjà alertée n'est jamais renvoyée : le message de vie la rappelle chaque jour
        msg += "\n⏳ En panne depuis plus de 24 h : " + esc(", ".join(f"{k} (depuis {since})" for k, since in long_down))
    if stale:
        msg += "\n⏸️ Pas tourné aujourd'hui : " + esc(", ".join(f"{k} (dernier : {seen.get(k) or 'jamais'})" for k in stale))
    if disabled:  # kill-switch : sans ce rappel, une source coupée un jour le reste sans que personne ne le sache
        msg += "\n🚫 Sources désactivées (config/sources_disabled.json) : " + esc(", ".join(sorted(disabled)))
    if disabled_err:
        msg += "\n❌ config/sources_disabled.json invalide, ignoré (toutes les sources tournent) : " + esc(disabled_err)
    if listener_running() is False:  # processus séparé : sans ce contrôle, le bouton peut être mort sans que ça se voie
        msg += "\n🔕 Listener du bouton « Lettre de motivation » arrêté (verrou libre) : le bouton ne répond plus"
    if maint:
        msg += "\n🛠️ Maintenance Workday : " + esc(", ".join(maint))
    if send_telegram_message(msg, admin=True):
        h["_vie"] = today
        save_health(h)

MISSED_GAP = 2 * 3600  # s : écart max toléré entre deux passages (tâche toutes les 15 min)

def check_missed_run(now: float = None):
    """Mémorise `_last_run` dans source_health.json. Dernier passage > 2 h ET du même jour (la tâche tourne
    ~07h-19h : pas d'alerte au 1er passage du matin, ni après une nuit ou un week-end) -> alerte admin
    « passage manqué de X h ». Renvoie l'écart en heures s'il y a eu alerte, sinon None."""
    now = time.time() if now is None else now
    h = load_health()
    last = h.get("_last_run")
    gap = None
    if isinstance(last, (int, float)) and not isinstance(last, bool) and now - last > MISSED_GAP \
            and datetime.fromtimestamp(last).date() == datetime.fromtimestamp(now).date():
        gap = (now - last) / 3600
        send_telegram_message(f"⏱️ Passage manqué de {gap:.1f} h (dernier passage à "
                              f"{datetime.fromtimestamp(last).strftime('%H:%M')}) : PC éteint ou tâche bloquée ?",
                              admin=True)
    h["_last_run"] = now
    save_health(h)
    return gap

STEPS = (
    ("Schroders", check_schroders),
    ("Quintet", check_quintet),
    ("Banques", check_banks),  # santé suivie source par source dans banks_scanner
    ("Edmond de Rothschild (n°)", check_edr_scan),  # après banks_scanner : sa liste publique a déjà été lue
    ("Lazard (n°)", check_lazard_scan),  # idem ; avant le sondage : il lit ce qu'ils ont marqué
    ("Sondage Oracle", check_oracle),  # après banks_scanner : réutilise banks_known.json
)

_lock_file = None  # gardé ouvert toute la vie du processus


def acquire_lock() -> bool:
    """Verrou exclusif inter-processus (même technique que telegram_listener) : False si un autre passage tourne."""
    global _lock_file
    lock_path = os.path.join(LOG_DIR, "check_all_offers.lock")
    os.makedirs(LOG_DIR, exist_ok=True)
    f = open(lock_path, "a+")
    try:
        try:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except ImportError:
            import fcntl
            fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        f.close()
        return False
    _lock_file = f
    return True


def release_lock():
    global _lock_file
    if _lock_file is not None:
        _lock_file.close()  # libère le verrou
        _lock_file = None


def main():
    setup_logging()
    if not acquire_lock():
        log.warning("Un autre passage est déjà en cours (verrou logs/check_all_offers.lock) : sortie immédiate.")
        return
    try:
        _run()
    finally:
        release_lock()


def _record_step(name, error=None):
    """Santé d'une étape. Banques suit ses sources une à une (banks_scanner) : son succès n'est enregistré que pour
    effacer un échec global antérieur."""
    try:
        if error is None and name == "Banques" and "Banques" not in load_health():
            return
        record_health(name, error)
    except Exception as e:  # la santé ne doit jamais interrompre le passage
        log.error("Santé de l'étape %s non enregistrée : %s", name, e)


def _run():
    global _edr_ran
    _edr_ran = False
    http_util.install()
    start = time.monotonic()
    deadline = start + BUDGET
    log.info("Lancement de la vérification globale...")
    try:
        check_missed_run()
    except Exception as e:  # ne doit jamais bloquer le passage
        log.error("Détection de passage manqué : %s", e)
    disabled = load_disabled()
    for name, fn in STEPS:
        if name in disabled:
            log.warning("%s : étape désactivée (config/sources_disabled.json), sautée", name)
            continue
        if time.monotonic() > deadline:
            log.warning("Budget de %d min dépassé : étape %s sautée", BUDGET // 60, name)
            continue
        try:
            res = fn(deadline)
            log.info("%s : %s", name, res)
        except Exception as e:
            log.exception("%s : exception %s: %s", name, type(e).__name__, e)
            _record_step(name, e)  # y compris Banques : un échec global (load_known, import) est sinon invisible
        else:
            if not isinstance(res, NotRun):
                _record_step(name)
    try:
        daily_heartbeat()
    except Exception as e:
        log.exception("Message de vie : %s", e)
    http_util.log_counts()
    log.info("Passage terminé en %.0f s.", time.monotonic() - start)

if __name__ == "__main__":
    http_util.enable_robots_cache(os.path.join(CONFIG_DIR, "robots_cache.json"))  # production seulement
    main()
