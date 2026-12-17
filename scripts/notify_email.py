"""Copie e-mail des alertes de stage (en plus de Telegram) : Gmail perso -> adresse étudiante.

Config : config/email.json (ignoré par git, modèle : config/email.example.json)
  {"smtp_host": "smtp.gmail.com", "smtp_port": 587, "user": "utilisateur@example.com",
   "password": "<mot de passe d'application Gmail>", "to": "etudiant@uni.lu", "subject_prefix": "[Stage LU]"}
Sans fichier de config : rien n'est envoyé (Telegram seul). Un échec d'e-mail est journalisé et
n'empêche jamais l'alerte Telegram ; il n'est pas retenté (pas de doublon dans la boîte).
Rangement : une règle Outlook « objet commence par [Stage LU] » -> dossier choisi.
"""
import html
import json
import logging
import os
import re
import smtplib
from email.message import EmailMessage
from email.utils import formatdate, make_msgid

CONFIG_PATH = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "config", "email.json")
log = logging.getLogger("notify_email")


def load_config():
    if not os.path.exists(CONFIG_PATH):
        return None
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            cfg = json.load(f)
    except (OSError, ValueError) as e:
        log.error("config/email.json illisible : %s", type(e).__name__)
        return None
    missing = [k for k in ("smtp_host", "user", "password", "to") if not str(cfg.get(k) or "").strip()]
    if missing:
        log.error("config/email.json incomplet (%s) : e-mail désactivé.", ", ".join(missing))
        return None
    return cfg


def _field(card: str, label: str) -> str:
    m = re.search(rf"{label}\s*:\s*</b>\s*(.+)", card)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def build_email(card: str, apply_url: str = None, cfg: dict = None) -> EmailMessage:
    """Carte Telegram (HTML simple : <b>, <i>, <a>) -> e-mail HTML + texte."""
    cfg = cfg or {}
    company, title = _field(card, "Entreprise"), _field(card, "Poste")
    prefix = str(cfg.get("subject_prefix") or "[Stage LU]").strip()
    subject = f"{prefix} {company} – {title}" if company or title else f"{prefix} Nouvelle offre"
    subject = " ".join(subject.split())  # jamais de saut de ligne dans un en-tête (injection / rejet SMTP)
    body_html = card.replace("\n", "<br>\n")
    if apply_url:
        body_html += f'<br><br><a href="{html.escape(apply_url, quote=True)}">📝 Postuler directement</a>'
    text = html.unescape(re.sub(r"<[^>]+>", "", card.replace("<br>", "\n")))
    links = re.findall(r'href="([^"]+)"', card) + ([apply_url] if apply_url else [])
    if links:
        text += "\n\n" + "\n".join(html.unescape(u) for u in links)
    msg = EmailMessage()
    msg["Subject"] = subject[:250]
    msg["From"] = cfg.get("from") or cfg.get("user", "")
    msg["To"] = cfg.get("to", "")
    msg["Date"] = formatdate(localtime=True)
    msg["Message-ID"] = make_msgid(domain="stagewatch.local")
    msg.set_content(text)
    msg.add_alternative(f"<html><body style=\"font-family:Arial,sans-serif\">{body_html}</body></html>", subtype="html")
    return msg


def send_offer_email(card: str, apply_url: str = None):
    """Envoie la copie e-mail d'une alerte. True envoyé, False échec (journalisé), None si pas de config/email.json."""
    if not os.path.exists(CONFIG_PATH):
        return None  # e-mail non utilisé : rien à signaler
    cfg = load_config()
    if not cfg:
        return False
    if "MOT_DE_PASSE" in str(cfg["password"]):
        log.error("E-mail : mot de passe d'application non renseigné dans config/email.json.")
        return False
    try:
        msg = build_email(card, apply_url, cfg)
        with smtplib.SMTP(cfg["smtp_host"], int(cfg.get("smtp_port") or 587), timeout=20) as s:
            s.starttls()
            s.login(cfg["user"], cfg["password"])
            s.send_message(msg)
        log.info("E-mail envoyé : %s", msg["Subject"])
        return True
    except smtplib.SMTPAuthenticationError as e:
        log.error("E-mail : authentification refusée par %s (code %s) : vérifier mot de passe / SMTP AUTH.",
                  cfg.get("smtp_host"), e.smtp_code)
    except Exception as e:  # le mot de passe n'apparaît jamais dans ces exceptions
        log.error("E-mail non envoyé : %s: %s", type(e).__name__, str(e)[:150])
    return False


if __name__ == "__main__":  # test manuel : python scripts/notify_email.py
    logging.basicConfig(level=logging.INFO)
    demo = ("🎓 <b>NOUVELLE OFFRE DE STAGE (TEST)</b>\n\n🏢 <b>Entreprise :</b> Test StageWatch\n"
            "💼 <b>Poste :</b> Stage de démonstration\n📍 <b>Lieu :</b> Luxembourg\n"
            '🔗 <b>Lien :</b> <a href="https://www.uni.lu">Consulter l\'offre</a>')
    print("OK" if send_offer_email(demo) else "ÉCHEC : voir le message ci-dessus")
