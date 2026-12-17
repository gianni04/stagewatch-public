"""Filtres de titre « stage » (regex), purs et sans dépendance : réexportés par banks_scanner.

Règle UNIQUE pour toutes les sources (scripts/sources/*.py) : `keep_internship(titre)` = `is_internship` ET non `not_internship`.
Les sources ne gardent un filtre local que pour un signal propre au site (type de contrat, facette serveur, catégorie)."""
import re


INTERNSHIP_REGEX = re.compile(
    r"\b(?:interns?|intern?ships?|stagiaire?s?|traineeships?|trainees?|(?<!private )placement"
    r"|summer[- ](?:analyst|intern|associate)s?|off[- ]cycle)\b"
    r"|(?<!early[ -])(?<!late[ -])(?<!growth[ -])(?<!seed[ -])\bstages?\b"  # pas « early stage »
    r"|praktik", re.IGNORECASE)  # « praktik » sans \b : Pflichtpraktikum, Sommerpraktikum, Praktikantenstelle, Praktika...


NOT_INTERNSHIP = re.compile(
    r"alternan|altern[ée]\b|apprenti|apprentice|ausbildung|azubi|duales?[- ]studium|working student|werkstudent|job [ée]tudiant|student job"
    r"|graduate\W+(?:\w+\W+)?(?:programme|program|scheme)|\bCDI\b|\bCDD\b|\bpermanent (?:contract|position|role)\b", re.IGNORECASE)


# « Graduate Programme » n'exclut pas un titre qui annonce aussi explicitement un stage (« Graduate Programme Intern »)
EXPLICIT_STAGE = re.compile(r"\b(interns?|internships?|stages?|stagiaires?)\b", re.IGNORECASE)


def not_internship(title: str) -> bool:
    """Vrai si le titre est exclu (alternance, CDI, graduate programme...), sauf graduate + mot de stage explicite."""
    found = [m.group(0).lower() for m in NOT_INTERNSHIP.finditer(title)]
    # idem « Stagiaire/Alternant » : mot de stage explicite + seule l'alternance en cause -> gardé
    return bool(found) and not (EXPLICIT_STAGE.search(title)
                                and all(x.startswith(("graduate", "alternan")) for x in found))


# Job étudiant (source student.lu, kind=job_etudiant) : « job étudiant / student job / working student » est le but ; on
# n'écarte que les contrats évidents hors étudiant.
NOT_STUDENT_JOB = re.compile(r"alternan|altern[ée]\b|apprenti|apprentice|ausbildung|azubi|duales?[- ]studium|\bCDI\b|\bCDD\b"
                             r"|\bpermanent (?:contract|position|role)\b", re.IGNORECASE)


def job_excluded(job: dict) -> bool:
    """not_internship(titre) pour toutes les sources ; pour une offre kind=job_etudiant, seulement NOT_STUDENT_JOB."""
    title = job.get("title", "")
    return bool(NOT_STUDENT_JOB.search(title)) if job.get("kind") == "job_etudiant" else not_internship(title)


def is_internship(title: str) -> bool:
    return bool(title and INTERNSHIP_REGEX.search(title)) and "alternance" not in title.lower()


def keep_internship(title: str) -> bool:
    """Règle unique des sources : titre de stage ET non exclu (alternance, CDI, graduate programme...)."""
    return is_internship(title) and not not_internship(title)
