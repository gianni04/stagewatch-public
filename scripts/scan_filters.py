"""Filtres du scan par numéro (extraits de schroders_internships_scanner.py pour le garder sous 500 lignes) :
titre de stage (`is_internship`) et périmètre Luxembourg + France finance (`lu_fr_perimeter`, utilisé par Lazard)."""
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from scope import in_scope
from internship_filter import keep_internship, is_internship as is_internship_title

# « trainee » / « placement » seuls : trop ambigus (Graduate Trainee, Private Placement) -> 2e signal Oracle requis (propre au site)
WEAK_REGEX = re.compile(r"\b(trainees?|placement)\b", re.IGNORECASE)
# 2e signal : type de requisition / catégorie Oracle (Early Careers, Emerging Talent, Intern)
EARLY_CAREERS_REGEX = re.compile(r"\b(early careers?|emerging talent|interns?|internships?)\b", re.IGNORECASE)


def is_internship(title: str, req_context: str = "") -> bool:
    """Règle centrale (keep_internship) ; propre au scan Oracle : un titre qui ne tient qu'à trainee/placement exige le 2e signal."""
    if not keep_internship(title):
        return False
    return is_central_strong(title) or bool(EARLY_CAREERS_REGEX.search(req_context or ""))


def is_central_strong(title: str) -> bool:
    """Le titre garde un mot de stage une fois « trainee/placement » retirés."""
    return is_internship_title(WEAK_REGEX.sub(" ", title))


def lu_fr_perimeter(job: dict) -> bool:
    """Luxembourg (tout) + France (intitulés finance), comme la liste publique (scope.in_scope)."""
    return in_scope(job.get("PrimaryLocation") or "", job.get("Title") or "", job.get("PrimaryLocationCountry"))
