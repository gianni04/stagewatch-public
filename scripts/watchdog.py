"""Chien de garde : prévient sur Telegram quand le bot ne tourne plus (tâche désactivée, PC éteint, plantage).

Le bot ne peut pas signaler sa propre mort : ce contrôle est lancé par un AUTRE processus
(telegram_listener.py toutes les ~10 min, et/ou une tâche planifiée dédiée : `pythonw scripts/watchdog.py`).
Lit `_last_run` (écrit à chaque passage par check_all_offers) dans config/source_health.json, en lecture seule.
Fenêtre de contrôle 07h45-19h30 (la tâche tourne 07h-19h) ; passage en retard de plus de STALE_MIN minutes,
confirmé sur deux contrôles espacés d'au moins GRACE_MIN (rattrapage de tâche au réveil du PC : pas de fausse alerte).
Alerte unique, puis rappel toutes les REMIND_H heures ; message « reparti » au retour.
"""
import json
import logging
import logging.handlers
import os
import subprocess
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import notify_telegram as nt  # noqa: E402

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE_FILE = os.path.join(BASE_DIR, "config", "watchdog_state.json")
LOG_PATH = os.path.join(BASE_DIR, "logs", "watchdog.log")
TASK_NAME = "JobOffersMonitor_15min"
WINDOW = ((7, 45), (19, 30))  # (début, fin) en (heure, minute)
STALE_MIN = 60  # dernier passage plus vieux que ça = bot arrêté
GRACE_MIN = 10  # retard confirmé sur deux contrôles espacés d'autant
REMIND_H = 3

log = logging.getLogger("watchdog")


def read_last_run(path: str = None):
    """Horodatage Unix du dernier passage, None si inconnu (fichier absent / illisible). Lecture seule, sans quarantaine."""
    try:
        with open(path or nt.HEALTH_FILE, "r", encoding="utf-8") as f:
            v = json.load(f).get("_last_run")
        return float(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None
    except (OSError, ValueError, AttributeError):
        return None


def task_status(name: str = TASK_NAME):
    """État de la tâche planifiée (« Ready », « Running », « Disabled »...), None si inconnu. Lecture seule."""
    if os.name != "nt":
        return None
    try:
        out = subprocess.run(["schtasks", "/query", "/tn", name, "/fo", "csv", "/nh"], capture_output=True,
                             text=True, encoding="oem", errors="replace", timeout=15,
                             creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0)).stdout.strip().splitlines()
        return out[0].strip('"').split('","')[-1] if out else None
    except Exception:
        return None


def _load_state(path: str) -> dict:
    try:
        with open(path, "r", encoding="utf-8") as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except (OSError, ValueError):
        return {}


def _save_state(path: str, st: dict):
    nt.atomic_write(path, json.dumps(st))


def _ago(seconds: float) -> str:
    h = seconds / 3600
    return f"{seconds / 60:.0f} min" if h < 1.5 else f"{h:.1f} h"


def check(now: float = None, last_run=None, status=None, state_path: str = None, health_path: str = None):
    """Un contrôle. Renvoie "alert" / "remind" / "recovered" si un message est parti, "pending" si un retard attend
    sa confirmation, sinon None. `last_run` / `status` injectables (tests)."""
    now = time.time() if now is None else now
    state_path = state_path or STATE_FILE
    dt = datetime.fromtimestamp(now)
    hm = (dt.hour, dt.minute)
    st = _load_state(state_path)
    last = read_last_run(health_path) if last_run is None else last_run
    stale = last is None or now - last > STALE_MIN * 60
    if not stale:
        st.pop("first_stale", None)
        if st.pop("alerted", None) is not None:
            if nt.send_telegram_message("✅ StageWatch : le bot tourne de nouveau (dernier passage à "
                                        f"{datetime.fromtimestamp(last).strftime('%H:%M')}).", admin=True):
                _save_state(state_path, st)
                return "recovered"
            st["alerted"] = now  # message non parti : retenté au prochain contrôle
        _save_state(state_path, st)
        return None
    if not (WINDOW[0] <= hm <= WINDOW[1]):  # nuit : la tâche ne tourne pas, rien à signaler
        st.pop("first_stale", None)
        _save_state(state_path, st)
        return None
    first = st.setdefault("first_stale", now)
    if now - first < GRACE_MIN * 60:
        _save_state(state_path, st)
        return "pending"
    alerted = st.get("alerted")
    if alerted is not None and now - alerted < REMIND_H * 3600:
        return None
    status = task_status() if status is None else status
    since = ("jamais vu" if last is None else
             f"{datetime.fromtimestamp(last).strftime('%d/%m %H:%M')}, il y a {_ago(now - last)}")
    msg = (f"🚨 <b>StageWatch arrêté</b> : aucun passage depuis {nt.esc(since)}.\n"
           f"Tâche {TASK_NAME} : {nt.esc(status or 'état inconnu')}.\n"
           "Pistes : tâche désactivée, PC éteint ou en veille, plantage. Aucune nouvelle offre ne sera "
           "signalée tant que ça dure.")
    if nt.send_telegram_message(msg, admin=True):
        kind = "remind" if alerted is not None else "alert"
        st["alerted"] = now
        _save_state(state_path, st)
        return kind
    _save_state(state_path, st)  # envoi raté : first_stale conservé, retenté au prochain contrôle
    return None


def tick(interval: int = 600, _state={"t": 0.0}):
    """Appelé en boucle par le listener : un contrôle au plus toutes les `interval` s ; ne lève jamais."""
    if time.monotonic() - _state["t"] < interval and _state["t"]:
        return
    _state["t"] = time.monotonic()
    try:
        r = check()
        if r:
            log.warning("watchdog : %s", r)
    except Exception as e:
        log.error("watchdog : %s", nt.mask_token(f"{type(e).__name__}: {e}"))


def main():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    h = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=500_000, backupCount=3, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(h)
    logging.getLogger().setLevel(logging.INFO)
    try:
        r = check()
        log.info("contrôle : %s", r)
    except Exception as e:
        log.error("contrôle : %s", nt.mask_token(f"{type(e).__name__}: {e}"))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
