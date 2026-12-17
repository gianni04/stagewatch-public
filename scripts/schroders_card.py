"""Carte d'alerte d'une offre trouvée par le scan par numéro (Schroders, Edmond de Rothschild), extraite de
schroders_internships_scanner.py pour garder ce fichier sous 500 lignes."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from notify_telegram import esc
from scope import domain_line

COUNTRIES = {"LU": "Luxembourg", "FR": "France", "GB": "Royaume-Uni", "CH": "Suisse", "SG": "Singapour",
             "US": "États-Unis", "DE": "Allemagne", "HK": "Hong Kong", "JP": "Japon", "IT": "Italie", "ES": "Espagne",
             "NL": "Pays-Bas", "BE": "Belgique", "IE": "Irlande"}

def is_unpublished(job: dict) -> bool:
    """Trouvée par numéro, ExternalPostedStartDate vide : pas publiée (page « no longer available », candidature fermée)."""
    return "ExternalPostedStartDate" in job and not job["ExternalPostedStartDate"]

def card_text(job: dict, t, published: bool = False) -> str:
    """Formate une fiche d'offre conforme : Entreprise, Poste, Lieu (Pays), Lien.
    published : offre déjà signalée avant sa publication, désormais ouverte à la candidature."""
    title = esc(job.get("Title") or "Titre inconnu")
    loc = esc(job.get("PrimaryLocation") or "")
    cc = job.get("PrimaryLocationCountry", "")
    jid = job.get("Id", "")
    url = t.job_url(jid)

    country_name = esc(COUNTRIES.get(cc, cc) or "")
    if country_name and country_name.lower() not in loc.lower():
        full_loc = f"{loc} ({country_name})"
    else:
        full_loc = loc or country_name or "Non précisé"
    note = ""
    if is_unpublished(job):
        note = "<i>Pas encore publiée : la candidature peut ne pas être ouverte.</i>\n"
    head = f"🎓 <b>NOUVELLE OFFRE DE STAGE ({t.label})</b>"
    if published:
        head = f"✅ <b>MAINTENANT PUBLIÉE ({t.label})</b>"
        note = "<i>Candidature ouverte (offre déjà signalée avant sa publication).</i>\n"

    return (
        f"{head}\n{note}\n"
        f"🏢 <b>Entreprise :</b> {t.name}\n"
        f"💼 <b>Poste :</b> {title}\n"
        f"📍 <b>Lieu :</b> {full_loc}{domain_line(job.get('Title') or '')}\n"
        f"🔗 <b>Lien :</b> <a href=\"{url}\">Consulter l'offre #{jid}</a>"
    )
