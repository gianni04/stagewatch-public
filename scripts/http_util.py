"""Couche HTTP polie, installée une fois au démarrage (install()) en enveloppant requests.Session.request :
couvre requests.get/post et toutes les Session de tous les modules sans les éditer.

- User-Agent honnête unique (UA) à la place de tout autre (sauf hôtes de UA_EXCEPTIONS) ;
- robots.txt vérifié pour chaque hôte (RFC 9309, cache 24 h en mémoire, et sur disque si enable_robots_cache()) :
  règle la plus longue gagne, Allow à égalité ; 4xx = aucune restriction ; 5xx / injoignable = règles périmées
  du cache disque si elles existent, sinon on s'abstient (429 = limite de débit, traité comme 5xx, jamais « interdit ») ;
- limiteur Workday (*.myworkdayjobs.com, *.myworkdaysite.com) : la limite de débit est partagée par toute l'infrastructure
  Workday, quel que soit le tenant. Une seule requête Workday en vol (verrou global entre threads), au moins WD_INTERVAL s
  entre deux requêtes ; sur 429 : AUCUNE pause ni retentative, Workday est « refroidi » pour le reste du passage (les
  requêtes Workday suivantes lèvent WorkdayCooled sans rien envoyer) ; cadence : workday_due() (un passage sur deux).
  Conformité à la limite, pas un contournement ;
- compteur de requêtes par hôte, journalisé par log_counts() en fin de passage.
Non couvert : urllib (sources/bny.py, qui vérifie déjà robots.txt avec le même UA) et les redirections.
"""
import ast
import json
import logging
import os
import re
import sys
import threading
import time
from collections import Counter
from urllib.parse import urlsplit

import requests

# Format standard des robots (« Mozilla/5.0 (compatible; Nom/version; ...) », comme Googlebot) : se déclare robot,
# mais accepté par SG, Crédit Agricole, Spuerkeess, TMF et Utmost, qui refusaient « StageWatch/1.0 (...) » seul (29/10/2026).
UA = "Mozilla/5.0 (compatible; StageWatch/1.0; veille de stages etudiants Luxembourg; respecte robots.txt)"
UA_TOKEN = "stagewatch"  # jeton produit comparé aux lignes User-agent de robots.txt
# Hôtes qui garderaient l'UA d'origine de leur source : aucun (plus d'imitation de navigateur).
UA_EXCEPTIONS = set()
# API utilisées avec nos propres identifiants (pas du scraping) : pas de contrôle robots.txt.
ROBOTS_SKIP = {"api.telegram.org"}
ROBOTS_TTL = 24 * 3600
ROBOTS_STALE_MAX = 7 * 24 * 3600  # plafond d'âge des règles périmées réutilisées si robots.txt est indisponible

# Limiteur Workday
WD_SUFFIXES = (".myworkdayjobs.com", ".myworkdaysite.com")
WD_INTERVAL = 1.5      # s minimum entre le début de deux requêtes Workday (tous tenants confondus)

log = logging.getLogger("http_util")
_wd_lock = threading.Lock()  # une seule requête Workday en vol
_wd_last = 0.0  # time.monotonic() de la dernière requête Workday terminée
_wd_cooled = False  # un 429 Workday a été reçu pendant ce passage
_sleep = time.sleep  # indirection pour les tests


def is_workday_host(host: str) -> bool:
    host = (host or "").lower()
    return host.endswith(WD_SUFFIXES)


_wd_src_cache = {}


def _code_mentions_workday(source: str) -> bool:
    """Vrai si un littéral de chaîne du CODE (hors docstrings ; les commentaires ne sont pas des littéraux) contient « myworkday »."""
    tree = ast.parse(source)
    docs = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and node.body:
            first = node.body[0]
            if isinstance(first, ast.Expr) and isinstance(first.value, ast.Constant) and isinstance(first.value.value, str):
                docs.add(id(first.value))
    return any(isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
               and "myworkday" in n.value.lower() for n in ast.walk(tree))


def source_uses_workday(fetch) -> bool:
    """Vrai si le module de la source `fetch` appelle un hôte Workday (littéral de code, pas commentaire/docstring) : ses requêtes passent par le limiteur sériel."""
    mod = sys.modules.get(getattr(fetch, "__module__", None) or "")
    path = getattr(mod, "__file__", None)
    if not path:
        return False
    if path not in _wd_src_cache:
        try:
            with open(path, "r", encoding="utf-8") as f:
                _wd_src_cache[path] = _code_mentions_workday(f.read())
        except (OSError, SyntaxError, ValueError):
            _wd_src_cache[path] = False
    return _wd_src_cache[path]


class WorkdayCooled(Exception):
    """Workday a répondu 429 pendant ce passage : requête (ou source) reportée au prochain passage, sans pause ni échec de santé."""
    MSG = "Workday 429 : reporté au prochain passage"


def reset_workday_cooling():
    """Début de passage : Workday n'est plus refroidi."""
    global _wd_cooled
    _wd_cooled = False


def is_workday_cooled(e) -> bool:
    """Vrai si `e` (ou une exception de sa chaîne __cause__/__context__) est un WorkdayCooled."""
    for _ in range(6):
        if e is None:
            return False
        if isinstance(e, WorkdayCooled):
            return True
        e = e.__cause__ or e.__context__
    return False


def workday_due(now=None) -> bool:
    """Cadence : les sources Workday ne tournent qu'un passage sur deux (lancement à :00 / :30, soit toutes les 30 min)."""
    from datetime import datetime
    return (now or datetime.now()).minute % 30 < 15


def start_pass(todo, now=None):
    """Début de passage : réarme Workday. Hors cadence, retire de `todo` [(nom, fetch)] les sources Workday (sautées
    volontairement : ni appel, ni santé, ni alerte). Sinon l'ordre des sources Workday tourne d'un passage Workday à
    l'autre (départ = n° de demi-heure epoch // 1800 modulo leur nombre, sans état) : un 429 précoce ne prive pas toujours les mêmes."""
    from datetime import datetime
    reset_workday_cooling()
    now = now or datetime.now()
    wd = [t for t in todo if source_uses_workday(t[1])]
    rest = [t for t in todo if not source_uses_workday(t[1])]
    if not workday_due(now):
        log.info("Sources Workday : passage sauté (cadence)")
        return rest
    k = int(now.timestamp() // 1800) % len(wd) if wd else 0
    return rest + wd[k:] + wd[:k]


def _wd_send(send):
    """Exécute send() (une requête Workday) sous le limiteur. 429 : pas de pause, pas de retentative, Workday refroidi."""
    global _wd_last, _wd_cooled
    with _wd_lock:
        if _wd_cooled:
            raise WorkdayCooled(WorkdayCooled.MSG)
        gap = WD_INTERVAL - (time.monotonic() - _wd_last)
        if gap > 0:
            _sleep(gap)
        try:
            r = send()
        finally:
            _wd_last = time.monotonic()
        if r.status_code == 429:
            _wd_cooled = True
            log.warning("Workday : 429 (%s), refroidi jusqu'à la fin du passage", getattr(r, "url", ""))
            raise WorkdayCooled(WorkdayCooled.MSG)
        return r


class WorkdayMaintenance(Exception):
    """Tenant Workday en maintenance (page community.workday.com/maintenance-page, /wday/drs/outage, ERR_TENANT_OUTAGE)."""


def check_workday_maintenance(r):
    """Lève WorkdayMaintenance si la réponse (ou une de ses redirections) signale une maintenance Workday."""
    for x in [*r.history, r]:
        loc = (x.headers.get("Location") or "") + " " + (x.url or "")
        if "community.workday.com/maintenance-page" in loc or "/wday/drs/outage" in loc:
            raise WorkdayMaintenance(f"maintenance Workday (HTTP {x.status_code})")
    if r.status_code >= 500 and "ERR_TENANT_OUTAGE" in r.text:
        raise WorkdayMaintenance(f"maintenance Workday (HTTP {r.status_code}, ERR_TENANT_OUTAGE)")
counts = Counter()
_robots = {}  # origine -> (expiration, règles | None = aucune restriction) ; les échecs ne sont pas mémorisés
_lock = threading.Lock()
_origin_locks = {}  # origine -> verrou du téléchargement de son robots.txt


# --- robots.txt (RFC 9309) ---------------------------------------------------

def parse_robots(text: str, token: str = UA_TOKEN) -> list:
    """Règles [(allow, motif)] du groupe qui nous vise (notre jeton, sinon « * »)."""
    groups, agents, rules, in_rules = [], [], [], False
    for line in text.splitlines():
        line = line.split("#", 1)[0].strip()
        if ":" not in line:
            continue
        field, value = (x.strip() for x in line.split(":", 1))
        field = field.lower()
        if field == "user-agent":
            if in_rules:  # nouvelle ligne User-agent après des règles : nouveau groupe
                groups.append((agents, rules))
                agents, rules, in_rules = [], [], False
            agents.append(value.lower())
        elif field in ("allow", "disallow") and agents:
            in_rules = True
            if value:  # « Disallow: » vide = rien d'interdit
                rules.append((field == "allow", value))
    if agents:
        groups.append((agents, rules))
    # groupes de même agent fusionnés ; le groupe de notre jeton remplace « * »
    mine = [rs for a, rs in groups if token in (x.split("/")[0] for x in a)]
    if not mine:
        mine = [rs for a, rs in groups if "*" in a]
    return [r for rs in mine for r in rs]


def _match(pattern: str, path: str) -> bool:
    rx = "".join(".*" if c == "*" else re.escape(c) for c in pattern.rstrip("$"))
    return re.match(rx + ("$" if pattern.endswith("$") else ""), path) is not None


def allowed(rules, path: str) -> bool:
    """Règle la plus longue qui correspond ; Allow gagne à égalité ; aucune règle = autorisé."""
    best = None  # (longueur, allow)
    for allow, pattern in rules or ():
        if _match(pattern, path):
            cand = (len(pattern), allow)
            if best is None or cand > best:
                best = cand
    return best is None or best[1]


# Cache disque (config/robots_cache.json) : {origine: {"ts": epoch, "rules": [[allow, motif]] | null}}.
# Inactif tant que enable_robots_cache() n'a pas été appelée (production : check_all_offers.py ; pas dans les tests).
_cache_file = None
_disk_lock = threading.Lock()


def enable_robots_cache(path: str):
    global _cache_file
    _cache_file = path


def _disk_read() -> dict:
    try:
        with open(_cache_file, "r", encoding="utf-8") as f:
            data = json.load(f)
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError, TypeError):
        return {}


def _disk_get(origin: str):
    """(âge en s, règles) de l'entrée disque de l'origine, ou None (absente, invalide, cache inactif)."""
    if not _cache_file:
        return None
    e = _disk_read().get(origin)
    if isinstance(e, dict) and isinstance(e.get("ts"), (int, float)) and isinstance(e.get("rules"), (list, type(None))):
        return time.time() - e["ts"], e["rules"]
    return None


def _disk_put(origin: str, rules):
    if not _cache_file:
        return
    with _disk_lock:  # sources en parallèle : lecture-modif-écriture exclusive (un seul processus : verrou de passage)
        data = _disk_read()
        data[origin] = {"ts": time.time(), "rules": None if rules is None else [list(r) for r in rules]}
        try:
            tmp = _cache_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=1)
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, _cache_file)
        except OSError as e:
            log.error("robots_cache.json non écrit : %s", e)


def _robots_rules(session, origin: str, ua: str):
    with _lock:
        origin_lock = _origin_locks.setdefault(origin, threading.Lock())
    with origin_lock:  # un seul téléchargement par site, sans bloquer les autres sites (sources en parallèle)
        now = time.monotonic()
        hit = _robots.get(origin)
        if hit and hit[0] > now:
            return hit[1]
        disk = _disk_get(origin)
        if disk and disk[0] < ROBOTS_TTL:  # entrée disque encore fraîche (un processus ne dure que 15 min)
            _robots[origin] = (now + ROBOTS_TTL - disk[0], disk[1])
            return disk[1]
        host = urlsplit(origin).hostname or origin

        def unavailable(why, cause):
            if disk and disk[0] < ROBOTS_STALE_MAX:  # règles périmées (< 7 jours) plutôt que s'abstenir
                log.warning("robots.txt de %s indisponible (%s) : règles périmées réutilisées", host, why)
                return disk[1]
            raise RuntimeError(f"robots.txt de {host} indisponible ({why}) : on s'abstient") from cause
        with _lock:
            counts[host] += 1
        # 5xx / injoignable : règles périmées si on en a, sinon on s'abstient ; l'erreur réseau est chaînée
        for attempt in (1, 2):  # 2 essais : certains sites (Avature/TMF) timeoutent au hasard
            try:
                def send():
                    return _orig(session, "GET", origin + "/robots.txt", headers={"User-Agent": ua}, timeout=15)
                r = _wd_send(send) if is_workday_host(host) else send()
                break
            except requests.RequestException as e:
                if attempt == 2:
                    return unavailable("injoignable", e)
                time.sleep(3)
        check_workday_maintenance(r)
        if r.status_code >= 500 or r.status_code == 429:  # 429 = limite de débit, pas une interdiction
            return unavailable(f"HTTP {r.status_code}", requests.HTTPError(f"HTTP {r.status_code}", response=r))
        rules = parse_robots(r.text) if r.status_code < 400 else None  # 4xx : aucune restriction
        _robots[origin] = (now + ROBOTS_TTL, rules)
        _disk_put(origin, rules)
        return rules


# --- enveloppe de requests.Session.request ----------------------------------

_orig = None


def _polite_request(self, method, url, *args, **kwargs):
    parts = urlsplit(url)
    host = (parts.hostname or "").lower()
    headers = dict(kwargs.get("headers") or {})
    if host not in UA_EXCEPTIONS:
        headers = {k: v for k, v in headers.items() if k.lower() != "user-agent"}
        headers["User-Agent"] = UA
        kwargs["headers"] = headers
    ua = headers.get("User-Agent") or self.headers.get("User-Agent") or UA
    if host and host not in ROBOTS_SKIP and parts.path != "/robots.txt":
        target = requests.models.PreparedRequest()
        target.prepare_url(url, kwargs.get("params"))
        p = urlsplit(target.url)
        rules = _robots_rules(self, f"{p.scheme}://{p.netloc}", ua)
        if not allowed(rules, (p.path or "/") + ("?" + p.query if p.query else "")):
            raise RuntimeError(f"robots.txt interdit {url}")
    with _lock:
        counts[host] += 1
    kwargs.setdefault("timeout", 30)  # jamais d'attente infinie
    if is_workday_host(host):
        r = _wd_send(lambda: _orig(self, method, url, *args, **kwargs))
    else:
        r = _orig(self, method, url, *args, **kwargs)
    check_workday_maintenance(r)
    return r


def install():
    """Idempotent. À appeler une fois au démarrage du processus."""
    global _orig
    if getattr(requests.Session.request, "_stagewatch", False):
        return
    _orig = requests.Session.request
    _polite_request._stagewatch = True
    requests.Session.request = _polite_request


def log_counts():
    """Journalise puis remet à zéro le compteur de requêtes par hôte."""
    with _lock:
        items = sorted(counts.items(), key=lambda kv: (-kv[1], kv[0]))
        counts.clear()
    if items:
        log.info("Requêtes par hôte (%d au total) : %s", sum(n for _, n in items),
                 ", ".join(f"{h}={n}" for h, n in items))
