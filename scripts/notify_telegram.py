import html
import json
import logging
import os
import random
import re
import threading
import time
from datetime import datetime, timedelta

import requests

from http_util import WorkdayMaintenance

CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(__file__)), "config", "telegram.json")
HEALTH_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "source_health.json")
DETAIL_CACHE_FILE = os.path.join(os.path.dirname(HEALTH_FILE), "detail_cache.json")
DISABLED_FILE = os.path.join(os.path.dirname(HEALTH_FILE), "sources_disabled.json")
FAILS_BEFORE_ALERT = 3
OUTAGE_FILE = os.path.join(os.path.dirname(HEALTH_FILE), "telegram_outage.json")  # {"since": "AAAA-MM-JJ HH:MM"}
OUTAGE_MIN_MINUTES = 30  # panne Telegram plus courte que ça : pas de message de rétablissement
SEND_ATTEMPTS = 4  # essais par envoi (réseau / 429 / 5xx) ; pauses SEND_BACKOFF entre eux
SEND_BACKOFF = (3, 10, 20)  # s
_tg_down = False  # un envoi a épuisé ses essais dans CE processus : les suivants ne font qu'UN essai (budget de temps)
SEND_TIMEOUT = (5, 20)  # (connexion, lecture) : 10 s lisaient des « Read timed out » en rafale (20/11)
MAINT_ALERT_HOURS = 24  # maintenance Workday plus longue que ça : alerte admin
MAINT_FMT = "%Y-%m-%d %H:%M"

log = logging.getLogger("notify_telegram")
# token Telegram (123456:ABC...) : jamais dans un journal
TOKEN_RX = re.compile(r"\d{6,}:[A-Za-z0-9_-]{30,}")


def mask_token(text) -> str:
    return TOKEN_RX.sub("***", str(text))

LETTER_BUTTON = {"text": "✍️ Lettre de motivation", "callback_data": "letter"}
ADMIN_TELEGRAM = False  # 08/12/2026 : sur Telegram, UNIQUEMENT les alertes d'offres ; aucun message technique (admin=True muet)
LETTER_BUTTON_ENABLED = False  # 21/11/2026 : Utilisateur veut l'offre seule, sans bouton lettre (with_letter_button garde son rôle « alerte d'offre » pour la copie e-mail)

def esc(s) -> str:
    """Échappe un texte pour parse_mode HTML."""
    return html.escape(str(s))

def apply_url_for(url: str):
    """Lien qui ouvre directement le formulaire de candidature, si l'ATS le permet (None sinon).
    Modèles vérifiés (GET 200) : Oracle HCM, Workday, Taleo Société Générale."""
    url = (url or "").rstrip("/")
    if re.search(r"/hcmUI/CandidateExperience/[^/]+/sites/[^/]+/job/\d+$", url):
        return url + "/apply/section/1"
    if re.search(r"\.myworkdayjobs\.com/.+/job/", url) and not url.endswith("/apply"):
        return url + "/apply"
    m = re.search(r"careers\.societegenerale\.com/.*-([0-9A-Z]{8})-(?:fr|en)$", url)
    if m:
        return f"https://socgen.taleo.net/careersection/sgcareers/jobapply.ftl?job={m.group(1)}&src=CWS-1&lang=fr-FR"
    m = re.search(r"quintet\.com/[a-z-]+/vacancies/job/[^/]+/(\d+)$", url)  # id site = career_job_req_id (9/9 vérifiés)
    if m:
        return ("https://career5.successfactors.eu/career?career_ns=job_application&company=quintet"
                f"&career_job_req_id={m.group(1)}&selected_lang=en_GB")
    return None

def truncate_html(text: str, limit: int = 4096) -> str:
    """Tronque à `limit` caractères sans casser le HTML (balise/entité coupée, balises non fermées)."""
    if len(text) <= limit:
        return text
    cut = text[:limit - 40]
    cut = re.sub(r"<[^>]*$", "", cut)       # balise coupée
    cut = re.sub(r"&[#\w]*$", "", cut)      # entité coupée
    open_tags = []
    for m in re.finditer(r"<(/?)([a-zA-Z]+)[^>]*>", cut):
        tag = m.group(2).lower()
        if not m.group(1):
            open_tags.append(tag)
        elif tag in open_tags:
            open_tags.remove(tag)
    return cut.rstrip() + "…" + "".join(f"</{t}>" for t in reversed(open_tags))


def plain_text(message: str) -> str:
    """Message HTML -> texte brut (liens <a href="U">t</a> -> « t U »), pour le repli après un HTTP 400."""
    text = re.sub(r'<a\s+href="([^"]*)"[^>]*>(.*?)</a>', r"\2 \1", message, flags=re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", text))[:4096]


def send_telegram_message(message: str, with_letter_button: bool = False, apply_url: str = None,
                          admin: bool = False) -> bool:
    """admin=True (alertes santé / vie / source suspecte / connexion perdue-rétablie) : MUET tant que ADMIN_TELEGRAM
    est False (défaut) : journalisé seulement, aucun appel réseau, retour True (« traité », pas de retentative).

    Valeur de retour : True = envoyé OU abandonné pour de bon ; False = à retenter au prochain passage.
    HTTP 400 (HTML/bouton refusé) : un renvoi en texte brut, sans parse_mode ni bouton. S'il échoue aussi en 400,
    l'erreur est seulement journalisée (aucun message technique) et on renvoie False : l'offre est retentée au
    prochain passage, silencieusement, jamais perdue."""
    if admin and not ADMIN_TELEGRAM:
        log.warning("[technique, non envoyé] %s", plain_text(message)[:500])
        return True
    if not os.path.exists(CONFIG_PATH):
        log.error("Fichier de configuration %s introuvable.", CONFIG_PATH)
        return False

    token = ""
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)

        token = str(cfg.get("bot_token") or "").strip()
        chat_id = str(cfg.get("chat_id") or "").strip()
        if admin and str(cfg.get("admin_chat_id") or "").strip():
            chat_id = str(cfg["admin_chat_id"]).strip()

        if not token or not chat_id:
            log.error("Token ou Chat ID manquant dans config/telegram.json.")
            return False

        url = f"https://api.telegram.org/bot{token}/sendMessage"
        payload = {
            "chat_id": chat_id,
            "text": truncate_html(message),
            "parse_mode": "HTML",
            "disable_web_page_preview": False
        }
        rows = []
        if with_letter_button and LETTER_BUTTON_ENABLED:
            rows.append([LETTER_BUTTON])
        if apply_url:
            rows.append([{"text": "📝 Postuler directement", "url": apply_url}])
        if rows:
            payload["reply_markup"] = {"inline_keyboard": rows}

        plain = False  # repli texte brut déjà tenté
        max_attempts = 1 if _tg_down else SEND_ATTEMPTS
        for attempt in range(1, max_attempts + 1):
            pause = SEND_BACKOFF[min(attempt, len(SEND_BACKOFF)) - 1]
            try:
                resp = requests.post(url, json=payload, timeout=SEND_TIMEOUT)
            except requests.RequestException as e:  # timeouts, connexion, ... ; l'exception contient l'URL (token)
                log.warning("Telegram injoignable (essai %d/%d) : %s", attempt, SEND_ATTEMPTS, _clean(e, token))
                if attempt < max_attempts:
                    time.sleep(pause)
                    continue
                _note_outage(True)
                return False
            try:
                body = resp.json()
            except ValueError:
                body = {}
            if resp.status_code == 200 and body.get("ok") is True:
                log.info("Notification Telegram envoyée%s.", " (texte brut)" if plain else "")
                _note_outage(False)
                if with_letter_button and not admin:  # alerte d'offre : copie e-mail (si config/email.json existe)
                    try:
                        from notify_email import send_offer_email
                        ok = send_offer_email(message, apply_url)
                        if ok is not None:  # suivi comme une source : alerte Telegram au 3e échec de suite
                            record_health("Copie e-mail", None if ok else RuntimeError(
                                "e-mail non envoyé (mot de passe / SMTP), voir logs/scan.log"))
                    except Exception as e:  # l'e-mail ne doit jamais faire échouer l'alerte
                        log.error("Copie e-mail : %s", type(e).__name__)
                return True
            desc = body.get("description") or resp.text[:200]
            log.warning("Erreur Telegram HTTP %s (essai %d/%d) : %s", resp.status_code, attempt, SEND_ATTEMPTS,
                        _clean(desc, token))
            if resp.status_code == 400:
                if not plain:
                    plain = True
                    payload = {"chat_id": chat_id, "text": plain_text(message), "disable_web_page_preview": False}
                    continue
                log.error("Message rejeté en HTML et en texte brut (HTTP 400), retenté au prochain passage : %s",
                          _clean(desc, token))
                return False
            if resp.status_code == 429 or resp.status_code >= 500:  # transitoire : on retente
                if attempt < max_attempts:
                    if resp.status_code == 429:
                        try:
                            pause = float((body.get("parameters") or {}).get("retry_after") or pause)
                        except (TypeError, ValueError):
                            pass
                    time.sleep(min(pause, 60))
                    continue
                _note_outage(True)
            return False
        return False
    except Exception as e:
        log.error("Exception lors de l'envoi Telegram : %s", _clean(f"{type(e).__name__}: {e}", token))
        return False


def _note_outage(failed: bool):
    """Panne Telegram : mémorise le début à l'échec (fichier d'état) ; au 1er envoi réussi après >= OUTAGE_MIN_MINUTES,
    UN message « rétabli » (les offres retenues partent au même passage). Ne lève jamais."""
    global _tg_down
    _tg_down = failed
    try:
        if failed:
            if not os.path.exists(OUTAGE_FILE):
                atomic_write(OUTAGE_FILE, json.dumps({"since": datetime.now().strftime("%Y-%m-%d %H:%M")}))
            return
        if not os.path.exists(OUTAGE_FILE):
            return
        with open(OUTAGE_FILE, "r", encoding="utf-8") as f:
            since = datetime.strptime(json.load(f)["since"], "%Y-%m-%d %H:%M")
        os.remove(OUTAGE_FILE)  # avant l'envoi : pas de récursion, pas de répétition
        minutes = (datetime.now() - since).total_seconds() / 60
        if minutes >= OUTAGE_MIN_MINUTES:
            send_telegram_message(f"✅ Telegram de nouveau joignable : envois impossibles depuis "
                                  f"{since.strftime('%d/%m %H:%M')} ({minutes / 60:.1f} h). Les offres retenues "
                                  f"sont envoyées maintenant.", admin=True)
    except Exception as e:
        log.error("suivi de la panne Telegram : %s", type(e).__name__)
        if not failed:
            try:
                os.remove(OUTAGE_FILE)  # fichier illisible : sinon l'erreur reviendrait à chaque envoi
            except OSError:
                pass


def _clean(text, token) -> str:
    text = str(text)
    if token:
        text = text.replace(token, "***")
    return mask_token(text)[:300]


# --- Fichiers d'état : écriture atomique, fichiers corrompus ----------------------

def atomic_write(path: str, text: str):
    """tmp + fsync + os.replace, 3 essais sur PermissionError (antivirus / OneDrive)."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    for attempt in range(3):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            if attempt == 2:
                raise
            log.warning("%s verrouillé, nouvel essai dans 1 s", os.path.basename(path))
            time.sleep(1)


def quarantine(path: str, reason: str):
    """Renomme un fichier d'état illisible en <nom>.corrupt-<horodatage>, journalise et alerte (une fois)."""
    dest = f"{path}.corrupt-{datetime.now().strftime('%Y%m%d-%H%M%S')}"
    os.replace(path, dest)
    log.error("Fichier d'état illisible %s (%s) -> renommé %s, ré-initialisé", path, reason, dest)
    send_telegram_message(
        f"⚠️ <b>Fichier d'état illisible</b> : {esc(os.path.basename(path))} ({esc(reason[:150])})\n"
        f"Renommé en {esc(os.path.basename(dest))} ; ré-initialisé sans alerter les offres existantes.",
        admin=True)


def load_state(path: str, default, valid=None):
    """JSON d'état. Absent -> default. Vide, corrompu ou invalide (valid(data) faux) -> quarantaine + default."""
    if not os.path.exists(path):
        return default
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if valid is not None and not valid(data):
            raise ValueError("contenu inattendu")
        return data
    except ValueError as e:  # JSONDecodeError et UnicodeDecodeError en héritent
        quarantine(path, f"{type(e).__name__}: {e}")
        return default


# --- Cache des fiches détail : {source: {clé: {"stage", "lu", "title", ..., "ts"}}} ------
# Une fiche n'est ré-ouverte que si elle est nouvelle ; les clés disparues de la liste sont purgées.

_detail_lock = threading.Lock()


def _load_detail_cache() -> dict:
    try:
        return load_state(DETAIL_CACHE_FILE, {}, lambda d: isinstance(d, dict) and all(
            isinstance(v, dict) and all(isinstance(e, dict) for e in v.values()) for v in d.values()))
    except OSError as e:
        log.warning("detail_cache.json illisible (%s) : fiches ré-ouvertes", e)
        return {}


def detail_cache(source: str, keys) -> dict:
    """Entrées en cache de `source` limitées à `keys`. Une entrée tirée au hasard est retirée pour être
    ré-ouverte : si le format des fiches change, la source le voit (et lève) malgré le cache."""
    old = _load_detail_cache().get(source) or {}
    cache = {k: old[k] for k in map(str, keys) if k in old}
    if cache:
        cache.pop(random.choice(sorted(cache)))
    return cache


def save_detail_cache(source: str, cache: dict):
    """Remplace les entrées de `source` (horodate les nouvelles). Un échec d'écriture n'interrompt pas le scan."""
    today = datetime.now().strftime("%d/%m/%Y")
    for e in cache.values():
        e.setdefault("ts", today)
    with _detail_lock:  # lecture-modif-écriture : sources en parallèle (threads)
        data = _load_detail_cache()
        data[source] = cache
        try:
            atomic_write(DETAIL_CACHE_FILE, json.dumps(data, indent=1, ensure_ascii=False, sort_keys=True))
        except OSError as e:
            log.error("detail_cache.json non écrit : %s", e)


# --- Santé des sources : {nom: {"fails", "since", "alerted"}} + "_vie" ------------

def load_health() -> dict:
    return load_state(HEALTH_FILE, {}, lambda d: isinstance(d, dict))


def save_health(h: dict):
    atomic_write(HEALTH_FILE, json.dumps(h, indent=2, ensure_ascii=False))


def health_slot(h: dict, key: str, name: str) -> dict:
    """h[key][name] garanti être un dict : une valeur corrompue (liste, texte...) est réinitialisée, avec log."""
    if not isinstance(h.get(key), dict):
        if key in h:
            log.error("source_health.json : %r corrompu, réinitialisé", key)
        h[key] = {}
    if not isinstance(h[key].get(name), dict):
        if name in h[key]:
            log.error("source_health.json : %s/%s corrompu, réinitialisé", key, name)
        h[key][name] = {}
    return h[key][name]


RAW_ZERO_PASSES = 4


def record_raw_count(bank: str, count: int):
    """Offres BRUTES rendues par la source (avant filtres). 0 pendant 4 passages de suite alors qu'elle en a déjà
    rendu : UNE alerte admin (jamais d'exception ; rétablie dès qu'elle rend à nouveau des offres)."""
    try:
        h = load_health()
        st = health_slot(h, "_raw", bank)
        before = dict(st)
        if count > 0:
            st.update(seen=True, zero=0, alerted=False)
        else:
            st["zero"] = st.get("zero", 0) + 1
            if st["zero"] >= RAW_ZERO_PASSES and st.get("seen") and not st.get("alerted"):
                st["alerted"] = send_telegram_message(
                    f"⚠️ Source {esc(bank)} : 0 offre brute depuis {st['zero']} passages (elle en rendait avant)", admin=True)
        if st != before:
            save_health(h)
    except Exception as e:  # ne doit jamais faire échouer la source
        log.error("suivi des offres brutes de %s : %s", bank, e)


def short_error(error, limit: int = 120) -> str:
    """Erreur lisible pour une alerte : sans URL (API, token), espaces compactés, `limit` caractères max."""
    text = mask_token(f"{type(error).__name__}: {error}")
    text = re.sub(r"https?://([^/\s'\"()]+)[^\s'\"()]*", r"\1", text)  # URL -> hôte seul
    text = re.sub(r"(with url|url)\s*:\s*\S+", r"\1: …", text, flags=re.I)
    text = re.sub(r"\s+", " ", text).strip()
    return text if len(text) <= limit else text[:limit - 1].rstrip() + "…"


def disabled_status(path: str = None):
    """(noms désactivés, erreur) du kill-switch config/sources_disabled.json. Fichier invalide : (set(), message) ;
    absent : (set(), None). Relu à chaque appel."""
    path = path or DISABLED_FILE
    if not os.path.exists(path):
        return set(), None
    try:
        with open(path, "r", encoding="utf-8") as f:
            data = json.load(f)
        if not (isinstance(data, list) and all(isinstance(x, str) for x in data)):
            raise ValueError("liste de noms attendue")
    except (OSError, ValueError) as e:
        log.error("%s ignoré (%s) : aucune source désactivée", os.path.basename(path), e)
        return set(), f"{type(e).__name__}: {e}"
    return set(data), None


def load_disabled(path: str = None) -> set:
    """Kill-switch config/sources_disabled.json : liste de noms de sources / étapes à sauter. Relu à chaque passage."""
    return disabled_status(path)[0]


def _mark_seen(h: dict, name: str, today: str) -> bool:
    """h["_seen"][name] = date du dernier passage de la source (réussi ou non). True si la valeur a changé."""
    if not isinstance(h.get("_seen"), dict):
        h["_seen"] = {}
    before = h["_seen"].get(name)
    h["_seen"][name] = today
    return before != today


def record_health(name: str, error=None, now: datetime = None):
    """Succès (error=None) ou échec d'une source. 3e échec consécutif -> UNE alerte ; rétablissement -> UN message.
    Ne lève jamais sur une erreur de fichier (verrou antivirus...) : le passage continue avec les autres sources."""
    try:
        h = load_health()
    except OSError as err:
        log.error("source_health.json illisible (%s) : santé de %s non enregistrée", err, name)
        return
    e = h.get(name) or {"fails": 0, "since": None, "alerted": False}
    before = dict(e)
    now = now or datetime.now()
    today = now.strftime("%Y-%m-%d")
    seen_changed = _mark_seen(h, name, today)  # le message de vie ne compte « OK » que les sources vues aujourd'hui
    if isinstance(error, WorkdayMaintenance):  # ni échec, ni succès : `fails` inchangé, signalé au message de vie
        e["maint"] = today
        try:
            t0 = datetime.strptime(e.get("maint_since") or "", MAINT_FMT)
        except ValueError:
            t0 = now
            e["maint_since"] = now.strftime(MAINT_FMT)
        if not e.get("maint_alerted") and now - t0 > timedelta(hours=MAINT_ALERT_HOURS):  # 14/11 : 13 h aveugle
            e["maint_alerted"] = send_telegram_message(
                f"🛠️ Source {esc(name)} : maintenance Workday depuis {e['maint_since']} "
                f"(plus de {MAINT_ALERT_HOURS} h), source aveugle", admin=True)
        h[name] = e
        try:
            save_health(h)
        except OSError as err:
            log.error("source_health.json non écrit : %s", err)
        return
    e.pop("maint", None)
    if e.get("maint_alerted") and not send_telegram_message(
            f"✅ Source {esc(name)} : maintenance Workday terminée", admin=True):
        return  # message non parti : retenté au prochain passage
    e.pop("maint_since", None)
    e.pop("maint_alerted", None)
    if error is None:
        if e["alerted"] and not send_telegram_message(f"✅ Source {esc(name)} rétablie", admin=True):
            return  # message non parti : retenté au prochain succès
        e = {"fails": 0, "since": None, "alerted": False}
    else:
        e["fails"] += 1
        e["since"] = e["since"] or datetime.now().strftime("%d/%m/%Y %H:%M")
        if e["fails"] >= FAILS_BEFORE_ALERT and not e["alerted"]:
            e["alerted"] = send_telegram_message(
                f"⚠️ Source {esc(name)} en panne depuis {e['since']} : {esc(short_error(error))}", admin=True)
    if e != before or name not in h or seen_changed:
        h[name] = e
        try:
            save_health(h)
        except OSError as err:  # ne doit jamais interrompre le scan
            log.error("source_health.json non écrit : %s", err)


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    send_telegram_message("🤖 <b>Test du bot de veille stages/jobs</b>\n\nLe système de notification est opérationnel !")
