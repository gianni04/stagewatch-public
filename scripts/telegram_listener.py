"""Écoute les clics sur le bouton « Lettre de motivation » (long-polling) et renvoie la lettre générée.

Lancement: pythonw scripts/telegram_listener.py  (logs: logs/telegram_listener.log)
"""
import json
import logging
import logging.handlers
import os
import re
import sys
import time
import traceback

import requests

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from cover_letter import generate_letter_file  # noqa: E402
import watchdog  # noqa: E402  (alerte si check_all_offers ne tourne plus : le bot ne peut pas signaler sa propre mort)

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONFIG_PATH = os.path.join(BASE_DIR, "config", "telegram.json")
OFFSET_PATH = os.path.join(BASE_DIR, "config", "telegram_offset.txt")
LOG_PATH = os.path.join(BASE_DIR, "logs", "telegram_listener.log")
LOCK_PATH = os.path.join(BASE_DIR, "logs", "telegram_listener.lock")
CHUNK = 3900
MAX_AGE = 15 * 60  # s: après perte de l'offset, les clics plus vieux sont ignorés

log = logging.getLogger("listener")
_token = ""
_lock_file = None  # gardé ouvert toute la vie du processus
_done = {}  # (chat, message_id) -> instant de la dernière lettre envoyée


def setup_logging():
    os.makedirs(os.path.dirname(LOG_PATH), exist_ok=True)
    h = logging.handlers.RotatingFileHandler(LOG_PATH, maxBytes=1_000_000, backupCount=10, encoding="utf-8")
    h.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.handlers[:] = [h]


def acquire_lock() -> bool:
    """Verrou exclusif (instance unique). False si un autre listener tourne déjà."""
    global _lock_file
    os.makedirs(os.path.dirname(LOCK_PATH), exist_ok=True)
    f = open(LOCK_PATH, "a+")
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


def safe(e) -> str:
    """Message d'erreur sans le token (les exceptions requests contiennent l'URL)."""
    return str(e).replace(_token, "***") if _token else str(e)


def api(method: str, timeout: int = 15, **kw):
    r = requests.post(f"https://api.telegram.org/bot{_token}/{method}", timeout=timeout, **kw)
    r.raise_for_status()
    return r.json()


def parse_card(text: str, entities: list) -> dict | None:
    """Extrait company/title/location/url d'une carte d'alerte. None si ce n'en est pas une."""
    def field(label):
        m = re.search(rf"^\W*{label}\s*:\s*(.+)$", text or "", re.M)
        return m.group(1).strip() if m else ""
    company, title, location = field("Entreprise"), field("Poste"), field("Lieu")
    url = next((e["url"] for e in entities or [] if e.get("type") == "text_link" and e.get("url")), "")
    if not (company and title):
        return None
    return {"company": company, "title": title, "location": location, "url": url}


def split_chunks(text: str, size: int = CHUNK) -> list[str]:
    chunks, cur = [], ""
    for para in text.split("\n\n"):
        while len(para) > size:  # paragraphe géant: coupe sur un espace
            cut = para.rfind(" ", 0, size)
            if cut <= 0:
                cut = size
            if cur:
                chunks.append(cur)
                cur = ""
            chunks.append(para[:cut])
            para = para[cut:].lstrip()
        if cur and len(cur) + len(para) + 2 > size:
            chunks.append(cur)
            cur = para
        else:
            cur = f"{cur}\n\n{para}" if cur else para
    if cur:
        chunks.append(cur)
    return chunks


def _retry_after(e) -> int:
    try:
        return int(e.response.json()["parameters"]["retry_after"])
    except Exception:
        return 0


def send(method: str, payload: dict, path: str | None = None) -> bool:
    """Envoie avec 3 essais (pauses 5/15/30 s, retry_after si 429) ; sans reply_to si le message est supprimé."""
    for pause in (5, 15, 30, None):
        try:
            if path:
                with open(path, "rb") as f:
                    api(method, timeout=60, data=payload, files={"document": (os.path.basename(path), f)})
            else:
                api(method, json=payload)
            return True
        except Exception as e:
            resp = getattr(e, "response", None)
            if resp is not None and resp.status_code == 400 and "reply_to_message_id" in payload:
                log.warning("reply_to refusé, renvoi sans: %s", safe(e))
                payload = {k: v for k, v in payload.items() if k != "reply_to_message_id"}
                continue
            log.error("%s: %s", method, safe(e))
            if pause is None:
                return False
            time.sleep(max(pause, _retry_after(e)))
    return False


def handle_callback(cb: dict, chat_id: str, recovery: bool = False):
    msg = cb.get("message") or {}
    chat_id = str(chat_id).strip()
    if str(msg.get("chat", {}).get("id")).strip() != chat_id or cb.get("data") != "letter":
        log.warning("callback ignoré (chat=%s data=%s)", msg.get("chat", {}).get("id"), cb.get("data"))
        return

    def answer(text):
        try:
            api("answerCallbackQuery", json={"callback_query_id": cb["id"], "text": text})
        except Exception as e:  # requête trop ancienne: on continue quand même
            log.warning("answerCallbackQuery: %s", safe(e))
    if recovery and time.time() - (msg.get("date") or 0) > MAX_AGE:
        log.warning("clic ignoré (offset perdu, message trop ancien)")
        answer("Bouton expiré")
        return
    card = parse_card(msg.get("text", ""), msg.get("entities", []))
    if not card:
        answer("Carte d'offre illisible.")
        return
    reply_to = msg.get("message_id")
    key = (chat_id, reply_to)
    if time.time() - _done.get(key, 0) < 600:  # double clic pendant la génération
        answer("Lettre déjà envoyée.")
        return
    answer("Rédaction en cours…")
    log.info("génération: %s / %s", card["company"], card["title"])
    try:
        letter, path = generate_letter_file(card["company"], card["title"], card["location"], card["url"])
    except Exception as e:
        log.error("génération échouée: %s", safe(e))
        send("sendMessage", {"chat_id": chat_id, "reply_to_message_id": reply_to,
                             "text": f"Échec de la rédaction : {safe(e)[:500]}"})
        return
    ok = True
    for part in split_chunks(letter):
        ok = send("sendMessage", {"chat_id": chat_id, "reply_to_message_id": reply_to, "text": part}) and ok
    ok = send("sendDocument", {"chat_id": chat_id, "reply_to_message_id": reply_to}, path) and ok
    if ok:
        _done[key] = time.time()
        log.info("lettre envoyée: %s", os.path.basename(path))
    else:
        log.error("envoi incomplet, lettre disponible ici: %s", path)


def read_offset() -> int | None:
    """None si le fichier est absent ou corrompu."""
    try:
        with open(OFFSET_PATH, encoding="utf-8") as f:
            return int(f.read().strip())
    except (OSError, ValueError):
        return None


def write_offset(offset: int):
    tmp = OFFSET_PATH + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(str(offset))
    os.replace(tmp, OFFSET_PATH)


def loop(chat_id: str, offset: int, recovery: bool):
    delay = 10
    while True:
        watchdog.tick()  # au plus toutes les 10 min, ne lève jamais
        try:
            updates = api("getUpdates", timeout=65,
                          json={"timeout": 50, "offset": offset, "allowed_updates": ["callback_query"]})["result"]
            delay = 10
        except Exception as e:
            log.error("getUpdates: %s", safe(e))
            time.sleep(delay)
            delay = min(delay * 2, 60)
            continue
        if not updates:
            recovery = False  # file d'attente vidée: les prochains clics sont frais
        for u in updates:
            try:
                offset = u["update_id"] + 1
                try:  # avant traitement: pas de rejeu en boucle
                    write_offset(offset)
                except OSError as e:
                    log.error("écriture offset: %s", safe(e))
                cbq = u.get("callback_query")
                log.info("update %s type=%s chat=%s data=%s", u["update_id"],
                         next((k for k in u if k != "update_id"), "?"),
                         ((cbq or {}).get("message") or {}).get("chat", {}).get("id"), (cbq or {}).get("data"))
                if cbq:
                    handle_callback(cbq, chat_id, recovery)
            except Exception as e:
                log.error("update: %s", safe(e))


def main():
    global _token
    setup_logging()
    if not acquire_lock():
        log.info("déjà en cours: un autre listener tourne, arrêt")
        return 0
    with open(CONFIG_PATH, encoding="utf-8") as f:
        cfg = json.load(f)
    _token, chat_id = cfg["bot_token"].strip(), str(cfg["chat_id"]).strip()
    offset = read_offset()
    log.info("listener démarré (offset=%s)", offset)
    try:  # une URL de webhook définie empêche getUpdates de recevoir quoi que ce soit
        info = api("getWebhookInfo").get("result", {})
        log.info("getWebhookInfo: url=%r pending=%s last_error=%s", info.get("url", ""),
                 info.get("pending_update_count"), info.get("last_error_message"))
        if info.get("url"):
            log.warning("WEBHOOK ACTIF: getUpdates ne recevra rien (deleteWebhook nécessaire)")
    except Exception as e:
        log.error("getWebhookInfo: %s", safe(e))
    loop(chat_id, offset or 0, offset is None)
    return 0


def run() -> int:
    """main() avec trace de toute exception fatale dans le journal (pythonw : sinon plantage muet).
    Pas de log.exception brut : une exception requests contient l'URL (donc le token) -> passage par safe()."""
    try:
        return main()
    except Exception:
        log.error("listener : exception fatale\n%s", safe(traceback.format_exc()))
        return 1


if __name__ == "__main__":
    sys.exit(run())
