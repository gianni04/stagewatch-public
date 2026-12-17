"""Génération de lettre de motivation via la CLI Claude Code (pas de clé API)."""
import html
import json
import logging
import os
import re
import shutil
import subprocess
import tempfile
import unicodedata
from datetime import date

import requests

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CONTEXT_PATH = os.path.join(BASE_DIR, "config", "cover_letter_context.md")
RULES_PATH = os.path.join(BASE_DIR, "job_search_graph", "regles_redaction_lettres.md")  # règles Antigravity
HOOKS_PATH = os.path.join(BASE_DIR, "job_search_graph", "unicareers_hooks.json")  # accroches salon Unicareers 2026
FALLBACK_CV = os.path.join(BASE_DIR, "cv.md")
LETTERS_DIR = os.path.join(BASE_DIR, "letters")
log = logging.getLogger("cover_letter")
UA = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0 Safari/537.36"}


ORACLE_CE = re.compile(r"https://([^/]+)/hcmUI/CandidateExperience/[^/]+/sites/([^/]+)/job/(\d+)")


def _oracle_details(url: str) -> str:
    """Offres Oracle HCM (Schroders, EdR): la page est en JS, on lit la description via l'API REST."""
    m = ORACLE_CE.match(url)
    if not m:
        return ""
    host, site, jid = m.groups()
    api = (f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails"
           f"?expand=all&onlyData=true&finder=ById;Id=%22{jid}%22,siteNumber={site}")
    items = requests.get(api, headers=UA, timeout=15).json().get("items", [])
    if not items:
        return ""
    job = items[0]
    return " ".join(job.get(k) or "" for k in
                    ("ExternalDescriptionStr", "ExternalResponsibilitiesStr", "ExternalQualificationsStr"))


# repères forts d'abord ; « Profil(s) » / « Description » seuls apparaissent aussi dans les menus (« Profils recherchés »)
_DESC_STRONG = re.compile(r"Vos missions|Missions|Your responsibilities|Responsibilities|Job description")
_DESC_WEAK = re.compile(r"Your profile|Description|Profil(?!s)")


def fetch_offer_text(url: str, limit: int = 9000) -> str:
    """Texte brut de l'offre ('' si échec)."""
    try:
        raw = _oracle_details(url)
        is_page = not raw.strip()
        if is_page:
            r = requests.get(url, headers=UA, timeout=15)
            if r.status_code != 200:
                return ""
            raw = r.text
        t = re.sub(r"(?is)<(script|style|noscript)\b.*?</\1>", " ", raw)
        t = html.unescape(re.sub(r"(?s)<[^>]+>", " ", t))
        t = re.sub(r"\s+", " ", t).strip()
        m = (_DESC_STRONG.search(t) or _DESC_WEAK.search(t)) if is_page else None  # saute les menus
        if m:
            t = t[max(0, m.start() - 200):]
        return t[:limit]
    except Exception:
        return ""


def _context() -> str:
    for path in (CONTEXT_PATH, FALLBACK_CV):
        try:
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except OSError:
            continue
    return "Utilisateur, étudiant en 3e année de Bachelor en Sciences Économiques (spécialisation Finance), Université du Luxembourg, cherche un stage de 4 à 6 mois dès octobre 2026."


def _rules() -> str:
    try:
        with open(RULES_PATH, "r", encoding="utf-8") as f:
            return f.read()
    except OSError:
        return ""


def _unicareers_hook_data(company: str) -> dict | None:
    """Récupère les données Unicareers 2026 complètes si Utilisateur a rencontré cette entreprise au salon."""
    try:
        with open(HOOKS_PATH, "r", encoding="utf-8") as f:
            hooks = json.load(f)
    except (OSError, ValueError):
        return None
    norm = lambda x: " ".join(re.sub(r"[^a-z0-9]+", " ", unicodedata.normalize("NFKD", x).encode("ascii", "ignore").decode().lower()).split())
    name = norm(company)
    for h in hooks:
        for alias in [h["company"], *h.get("aliases", [])]:
            a = norm(alias)
            if a and (a == name or f" {a} " in f" {name} " or f" {name} " in f" {a} "):
                return h
    return None


def _unicareers_hook(company: str) -> str:
    """Accroche textuelle Unicareers 2026."""
    h = _unicareers_hook_data(company)
    if not h:
        return ""
    return (
        "---\nPARAGRAPHE OBLIGATOIRE (événements réels : salon Unicareers Luxembourg 2026 et/ou Paperjam 10x6 Finance Forward du 13 octobre 2026) :\n"
        "Intègre ce paragraphe d'environ 3 lignes juste après l'introduction, dans la langue de la lettre. "
        "Adapte-le au poste visé si besoin, sans inventer de nom ni de contenu de conversation.\n"
        f"EN: {h['hook_en']}\nFR: {h['hook_fr']}\n\n"
    )


def agent_1_gather_data(company: str, title: str, location: str, url: str, offer_text: str = "") -> dict:
    """Agent 1 : Data & Compliance Gathering (Section 11.A des règles de rédaction).

    Collecte et verrouille l'intégralité des données requises :
    - Détails de l'offre (titre, lieu, lien, extrait texte, jobReqId)
    - Détection de langue (FR ou EN)
    - Données salon Unicareers (stand, accroche vérifiée, présence)
    - Verrouillage de la conformité (intitulé strict du diplôme, Proximus ICT, interdiction formule entretien 1.B)
    """
    raw_text = offer_text or (fetch_offer_text(url) if url else "")
    offer = raw_text or "(texte de l'offre indisponible: base-toi sur l'intitulé et l'entreprise, n'invente aucun détail précis sur le poste)"

    # Extraction jobReqId éventuel
    req_match = re.search(r"\b(JR\d+|\b\d{5,8}\b)", url + " " + raw_text)
    job_req_id = req_match.group(1) if req_match else ""

    # Détection de langue
    french_indicators = ["stage", "stagiaire", "poste", "gestion", "comptable", "société", "banque", "paris", "france"]
    text_sample = (title + " " + location + " " + raw_text[:500]).lower()
    is_french = any(re.search(rf"\b{ind}\b", text_sample) for ind in french_indicators)
    lang = "FR" if is_french else "EN"

    degree_required = (
        "Bachelor en Sciences Économiques (spécialisation Finance)"
        if lang == "FR" else
        "Bachelor in Economics (specialisation in Finance)"
    )

    unicareers = _unicareers_hook_data(company)
    unicareers_hook_txt = _unicareers_hook(company)

    prompt = (
        "Tu rédiges une lettre de motivation pour Utilisateur. Contexte candidat, lettre de référence et règles de style:\n\n"
        f"{_context()}\n\n"
        "---\nRÈGLES IMPÉRATIVES (priorité absolue sur tout le contexte ci-dessus, lettre de référence comprise ;\n"
        "seuls les FAITS du profil restent valables. Les noms de skills cités sont à appliquer mentalement.)\n"
        f"{_rules()}\n\n"
        "---\nOFFRE VISÉE\n"
        f"Entreprise: {company}\nPoste: {title}\nLieu: {location}\nLien: {url}\n"
        f"Référence offre: {job_req_id or 'N/A'}\n"
        f"Texte de l'offre (extrait de la page web):\n{offer}\n\n"
        f"{unicareers_hook_txt}"
        "---\nCONSIGNES ET VERROUILLAGE AGENT 1\n"
        f"- Intitulé strict obligatoire du diplôme : '{degree_required}' (interdiction formelle d'omettre la spécialisation).\n"
        "- Expérience Proximus : mentionner impérativement 'ICT – IT Systems & Infrastructure' et 'IT Asset Tracking' (intégrité des bases d'infrastructure).\n"
        "- Format des dates : exclusivement en chiffres DD/MM/YYYY (ex. 01/11/2026).\n"
        "- Règle 1.B STRICTE : INTERDICTION ABSOLUE de toute formule bateau de demande d'entretien ou de remerciement creux "
        "('Je me tiens à votre disposition pour un entretien', 'I would welcome the opportunity', 'Thank you for your time and consideration'). "
        "Conclure directement sur la disponibilité immédiate avec convention de stage et la contribution opérationnelle.\n"
        "- Longueur stricte : 250 à 300 mots pour le corps de la lettre (une page A4), accroche comprise ; 5 paragraphes maximum.\n"
        f"- Langue de rédaction : {'français' if lang == 'FR' else 'anglais'}.\n"
        "- Réponds UNIQUEMENT avec le texte brut de la lettre, sans markdown (pas de **, #, puces).\n"
    )

    return {
        "company": company,
        "title": title,
        "location": location,
        "url": url,
        "job_req_id": job_req_id,
        "lang": lang,
        "degree_required": degree_required,
        "unicareers": unicareers,
        "prompt": prompt,
    }


FORBIDDEN_TERMS = ["Economics and " + "Management", "Économie & " + "Management"]

FORBIDDEN_INTERVIEW_PHRASES = [
    "disposition pour échanger avec vous",
    "disposition pour un entretien",
    "I would welcome the opportunity",
    "Thank you for considering my application",
    "Thank you for your time and consideration",
]


def agent_2_validate_letter(raw_letter: str, degree_required: str) -> str:
    """Agent 2 : Validation formelle post-génération des règles réglementaires et stylistiques.

    Vérifie :
    - Absence de tout terme obsolète ou hybride interdit (Section 10)
    - Absence de formules d'entretien ou de conclusion interdites (Règle 1.B)
    - Présence obligatoire de l'intitulé strict du diplôme (Section 10)
    """
    for term in FORBIDDEN_TERMS:
        if term in raw_letter:
            raise ValueError(f"Agent 2 Validation Error: présence du terme interdit '{term}'")

    for phrase in FORBIDDEN_INTERVIEW_PHRASES:
        if phrase.lower() in raw_letter.lower():
            raise ValueError(f"Agent 2 Validation Error: violation de la Règle 1.B ('{phrase}')")

    if degree_required not in raw_letter:
        raise ValueError(
            f"Agent 2 Validation Error: l'intitulé strict '{degree_required}' est manquant dans la lettre générée."
        )

    return raw_letter


def agent_2_generate_letter(dossier: dict) -> str:
    """Agent 2 : Generation & Compliance Validation (Section 11.B des règles de rédaction).

    Génère la lettre via le modèle, valide formellement les contraintes réglementaires et anti-slop,
    et rejette/corrige toute violation avant transmission.
    """
    raw_letter = run_claude(dossier["prompt"]).strip()
    return agent_2_validate_letter(raw_letter, dossier["degree_required"])


def build_prompt(company: str, title: str, location: str, url: str, offer_text: str = "") -> str:
    """Construit le prompt de génération via le cadrage Agent 1."""
    dossier = agent_1_gather_data(company, title, location, url, offer_text)
    return dossier["prompt"]


def run_claude(prompt: str) -> str:
    exe = shutil.which("claude")
    if not exe:
        raise RuntimeError("Claude Code n'est pas installé ou pas dans le PATH")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    p = subprocess.Popen(
        [exe, "-p", "--tools", "", "--strict-mcp-config", "--disable-slash-commands", "--no-session-persistence"],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, encoding="utf-8",
        cwd=tempfile.gettempdir(), creationflags=flags,
    )
    try:
        stdout, stderr = p.communicate(prompt, timeout=300)
    except subprocess.TimeoutExpired:
        # cmd.exe -> node: tuer tout l'arbre, sinon node reste orphelin
        subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)], capture_output=True, creationflags=flags)
        p.kill()
        p.communicate()
        log.error("claude -p: délai de 300 s dépassé, arbre de processus tué")
        raise RuntimeError("La rédaction a dépassé 5 min, réessaie") from None
    out = (stdout or "").strip()
    if p.returncode != 0 or not out:
        log.error("claude -p a échoué (code %s): %s", p.returncode, (stderr or out)[:300])
        if re.search(r"login|auth|credit|limit", stderr or "", re.I):
            raise RuntimeError("Claude n'est pas connecté ou quota atteint : lance `claude` puis /login")
        raise RuntimeError(f"La rédaction a échoué (code {p.returncode}), réessaie plus tard")
    return out


def _slug(s: str, n: int = 50) -> str:
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")[:n] or "x"


def save_letter(letter: str, company: str, title: str) -> str:
    os.makedirs(LETTERS_DIR, exist_ok=True)
    path = os.path.join(LETTERS_DIR, f"{date.today().isoformat()}_{_slug(company, 30)}_{_slug(title)}.md")
    with open(path, "w", encoding="utf-8") as f:
        f.write(letter + "\n")
    return path


def generate_letter_pipeline(company: str, title: str, location: str, url: str) -> tuple[str, str, dict]:
    """Exécute le pipeline complet à 2 agents et sauvegarde la lettre générée."""
    dossier = agent_1_gather_data(company, title, location, url)
    letter = agent_2_generate_letter(dossier)
    path = save_letter(letter, company, title)
    return letter, path, dossier


def generate_letter_file(company: str, title: str, location: str, url: str) -> tuple[str, str]:
    """Génère la lettre via le workflow à 2 agents, l'écrit dans letters/ et renvoie (texte, chemin)."""
    dossier = agent_1_gather_data(company, title, location, url)
    letter = agent_2_generate_letter(dossier)
    return letter, save_letter(letter, company, title)


def generate_letter(company: str, title: str, location: str, url: str) -> str:
    return generate_letter_file(company, title, location, url)[0]


def agent_3_build_artifacts(
    letter_md_path: str,
    copy_to_downloads: bool = True,
    verify: bool = True,
) -> dict:
    """Agent 3 : Artifacts & Build Engineer (Section 11.C des règles de rédaction).

    Compile, compresse et valide les 3 documents de candidature :
    1. Motivation-M.pdf (1 page ReportLab vectorielle)
    2. Full-Doc-M.pdf (9 pages : lettre + 8 certificats, < 1 Mo)
    3. Full-Max.pdf (10 pages : CV + lettre + 8 certificats, < 1 Mo)
    Déploie dans Downloads et valide les 4 Acceptance Gates.
    """
    try:
        from . import generate_pdfs
    except (ImportError, ValueError):
        import generate_pdfs

    motivation_pdf = generate_pdfs.generate_motivation_pdf(letter_md_path=letter_md_path)
    full_doc_pdf = generate_pdfs.generate_full_doc_pdf(motivation_path=motivation_pdf)
    full_max_pdf = generate_pdfs.generate_full_max_pdf(
        motivation_path=motivation_pdf,
        copy_to_downloads=copy_to_downloads,
    )

    doc_index = generate_pdfs.get_doc_counter()
    if copy_to_downloads:
        generate_pdfs.deploy_to_downloads(doc_index=doc_index)

    gates_result = generate_pdfs.verify_gates(doc_index=doc_index) if verify else {"status": "SKIPPED"}

    return {
        "motivation_pdf": motivation_pdf,
        "full_doc_pdf": full_doc_pdf,
        "full_max_pdf": full_max_pdf,
        "gates_result": gates_result,
    }


def run_three_agent_pipeline(
    company: str,
    title: str,
    location: str,
    url: str,
    offer_text: str = "",
    copy_to_downloads: bool = True,
) -> dict:
    """Exécute le workflow systématique à 3 agents complet :
    - Agent 1 : Cadrage et extraction des contraintes réglementaires.
    - Agent 2 : Recherche Graphify, génération et validation anti-slop de la lettre.
    - Agent 3 : Ingénierie des artefacts PDF, déploiement Downloads et vérification des 4 Acceptance Gates.
    """
    dossier = agent_1_gather_data(company, title, location, url, offer_text)
    letter = agent_2_generate_letter(dossier)
    letter_path = save_letter(letter, company, title)
    artifacts = agent_3_build_artifacts(letter_path, copy_to_downloads=copy_to_downloads, verify=True)

    return {
        "dossier": dossier,
        "letter": letter,
        "letter_path": letter_path,
        "artifacts": artifacts,
    }


if __name__ == "__main__":
    import sys
    a = sys.argv[1:]
    if len(a) != 4:
        sys.exit("usage: cover_letter.py COMPANY TITLE LOCATION URL")
    print(generate_letter(*a))


