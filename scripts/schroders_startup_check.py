"""Vérification Schroders au démarrage de session (lancée par schroders_check.vbs).

N'alerte QUE les stages au Luxembourg, avec le même filtre et le même état que
schroders_internships_scanner.py (pas de doublon avec la tâche de 15 min).
"""
import logging
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from notify_telegram import send_telegram_message, apply_url_for
from schroders_internships_scanner import format_internship_card, load_known, save_known, fetch_public_list, lu_internships

log = logging.getLogger("schroders_startup")

JOB_URL = "https://ekbq.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/Schroders-Careers/job/{}"


def main():
    known = load_known()  # None = 1er passage (ou fichier corrompu mis en quarantaine)
    # liste publique seulement, jamais le scan complet (lancé à l'ouverture de session : doit rester léger)
    jobs, _total = fetch_public_list()
    lu = lu_internships(jobs)
    if known is None:
        # Première initialisation silencieuse : on enregistre le stock sans alerter
        save_known(str(j.get("Id")) for j in lu)
        log.info(f"{len(jobs)} offres Schroders lues, base initialisée avec {len(lu)} stage(s) LU (sans alerte).")
        return
    new = [j for j in lu if str(j.get("Id")) not in known]
    for j in new:
        if send_telegram_message(format_internship_card(j), with_letter_button=True,
                                 apply_url=apply_url_for(JOB_URL.format(j["Id"]))):
            save_known([j["Id"]])  # non envoyé -> retenté au prochain passage
    log.info(f"{len(jobs)} offres Schroders lues, {len(new)} nouveau(x) stage(s) LU.")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO)
    main()
