"""Périmètre de la veille : Luxembourg (tous les stages) + France (stages finance uniquement).

API : is_france, is_luxembourg, is_finance, in_scope. Aucun accès réseau.
"""
import re
import unicodedata


def _norm(text) -> str:
    """minuscules, sans accents, ponctuation -> espaces (les tirets/apostrophes deviennent des espaces)."""
    s = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    s = re.sub(r"[^a-z0-9&]+", " ", s.lower())
    return " " + s.strip() + " "


def _words(names) -> re.Pattern:
    return re.compile(r"\b(?:" + "|".join(_norm(n).strip() for n in names) + r")\b")


FR_CODES = {"FR", "FRA", "250"}
LU_CODES = {"LU", "LUX", "442"}

_FR_CITIES = _words([
    "Paris", "Ile-de-France", "IDF", "La Défense", "Courbevoie", "Puteaux", "Nanterre", "Boulogne-Billancourt",
    "Issy-les-Moulineaux", "Levallois-Perret", "Neuilly-sur-Seine", "Saint-Denis", "Montreuil", "Rueil-Malmaison",
    "Colombes", "Clichy", "Montrouge", "Charenton-le-Pont", "Vincennes", "Massy", "Saint-Ouen", "Marne-la-Vallée",
    "Saint-Quentin-en-Yvelines", "Guyancourt", "Versailles", "Evry", "Créteil", "Vélizy-Villacoublay", "Cergy",
    "Hauts-de-Seine", "Yvelines", "Val-de-Marne", "Seine-Saint-Denis",
    "Lyon", "Villeurbanne", "Marseille", "Toulouse", "Nice", "Nantes", "Strasbourg", "Montpellier", "Bordeaux",
    "Lille", "Rennes", "Reims", "Le Havre", "Grenoble", "Dijon", "Angers", "Nîmes", "Aix-en-Provence", "Le Mans",
    "Amiens", "Tours", "Limoges", "Clermont-Ferrand", "Metz", "Besançon", "Orléans", "Rouen", "Mulhouse", "Caen",
    "Saint-Étienne", "Sophia Antipolis", "Villeneuve-d'Ascq", "Roubaix", "Tourcoing", "Niort", "Poitiers", "Pau",
    "La Rochelle", "Annecy", "Chambéry", "Avignon", "Perpignan", "Brest", "Lorient", "Vannes", "Quimper",
    "Auvergne-Rhône-Alpes", "Occitanie", "Nouvelle-Aquitaine", "Provence-Alpes-Côte d'Azur", "Bretagne", "Normandie",
    "Hauts-de-France", "Grand Est", "Pays de la Loire", "Centre-Val de Loire", "Bourgogne-Franche-Comté", "Corse",
])
_FR_WEAK = re.compile(r"\bfrance\b|\bfrench\b|\bfrancaise?\b|\bfr\b")
_FR_FRA_TOKEN = re.compile(r"(?:^|[,;/|]|\s-\s)\s*fra\s*(?:[,;/|)]|$)", re.I)

# lieu explicitement non français (pays / grandes villes) : neutralise un « France » issu d'un nom d'entité
_FOREIGN = _words([
    "Germany", "Deutschland", "Frankfurt", "Berlin", "Munich", "München", "Hamburg", "Düsseldorf", "Cologne", "Köln",
    "United Kingdom", "UK", "England", "London", "Edinburgh", "Manchester", "Ireland", "Dublin", "Belgium", "Belgique",
    "Brussels", "Bruxelles", "Antwerp", "Netherlands", "Amsterdam", "Spain", "España", "Madrid", "Barcelona", "Italy",
    "Italia", "Milan", "Milano", "Rome", "Roma", "Switzerland", "Suisse", "Schweiz", "Zurich", "Geneva", "Genève",
    "Basel", "Austria", "Vienna", "Portugal", "Lisbon", "Poland", "Warsaw", "Czech", "Prague", "Sweden", "Stockholm",
    "Denmark", "Copenhagen", "Norway", "Oslo", "Finland", "Helsinki", "Greece", "Athens", "Romania", "Bucharest",
    "Hungary", "Budapest", "Turkey", "Istanbul", "United States", "USA", "US", "New York", "Boston", "Chicago",
    "San Francisco", "Houston", "Dallas", "Canada", "Toronto", "Montreal", "Montréal", "Vancouver", "Mexico", "Brazil",
    "São Paulo", "Sao Paulo", "Argentina", "Singapore", "Hong Kong", "China", "Shanghai", "Beijing", "Japan", "Tokyo",
    "India", "Mumbai", "Bangalore", "Australia", "Sydney", "Dubai", "UAE", "Saudi Arabia", "Egypt", "Morocco", "Maroc",
    "Casablanca", "Tunisia", "Tunisie", "Algeria", "Algérie", "Senegal", "Sénégal", "Ivory Coast", "Côte d'Ivoire",
    "South Africa", "Johannesburg",
])
_PARIS_ELSEWHERE = re.compile(r"\bparis (?:tx|texas|ontario|kentucky|tennessee|ky|tn)\b")

_LU_WORDS = _words([
    "Luxembourg", "Luxemburg", "Luxemburgo", "Lussemburgo", "Lëtzebuerg", "Kirchberg", "Belval", "Esch-sur-Alzette",
    "Strassen", "Bertrange", "Howald", "Senningerberg", "Munsbach", "Leudelange", "Findel", "Windhof", "Gasperich",
    "Contern", "Mamer", "Capellen", "Bettembourg", "Differdange", "Dudelange", "Sandweiler", "Hesperange",
    "Walferdange", "Steinfort", "Junglinster", "Grevenmacher", "Ettelbruck", "Diekirch", "Schifflange", "Niederanven",
    "Foetz", "Bascharage", "Kayl", "Wasserbillig", "Remich", "Bonnevoie", "Cloche d'Or", "Merl", "Hamm", "Limpertsberg",
    "Clausen", "Hollerich", "Cessange", "Weimerskirch", "Dommeldange", "Beggen", "Bereldange", "Mersch", "Wiltz",
    "Echternach", "Roeser", "Livange", "Sanem", "Petange", "Pétange", "Rodange", "Mondercange", "Mondorf-les-Bains",
    "Kehlen", "Steinsel", "Lorentzweiler", "Rumelange", "Bivange", "Alzingen", "Itzig", "Hobscheid",
    "Betzdorf", "Kopstal", "Wiltzermuhle", "Schlindermanderscheid", "Colmar-Berg", "Belvaux",
    "Grand Duchy", "Grand-Duché", "Esch/Alzette", "Esch-Alzette",
    "Schuttrange", "Bissen", "Heisdorf", "Kockelscheuer", "Bridel", "Niederkorn", "Weimershof", "Vianden", "Clervaux",
    "Larochette", "Troisvierges",
])
# communes dont le nom existe aussi à l'étranger (Berchem à Anvers, Eich en Allemagne...) : refusées si un pays/ville étranger est cité
_LU_AMBIGUOUS = _words(["Roost", "Olm", "Berchem", "Syren", "Cents", "Belair", "Eich", "Esch"])
_LU_TOKEN = re.compile(r"\bl\s?\d{4}\b|\blux\b")
# « LU » : en majuscules dans le texte d'origine (ni « Lu'an », ni « Lu-Lu »), ou isolé par virgule / parenthèse / bornes
_LU_ISO = re.compile(r"\bLU\b|(?i:(?:^|[,;(/|]|\s-\s)\s*lu\s*(?:[,;)/|]|$))")


def is_luxembourg(location: str, country_code: str = None) -> bool:
    if country_code and str(country_code).strip().upper() in LU_CODES:
        return True
    n = _norm(location)
    if _LU_WORDS.search(n) or _LU_TOKEN.search(n) or _LU_ISO.search(str(location or "").strip()):
        return True
    return bool(_LU_AMBIGUOUS.search(n)) and not _FOREIGN.search(n)


def is_known_foreign(location: str) -> bool:
    """Pays / grande ville étrangère explicitement citée (lieu écarté en connaissance de cause, pas « inconnu »)."""
    return bool(_FOREIGN.search(_norm(location)))


def is_france(location: str, country_code: str = None) -> bool:
    if country_code and str(country_code).strip().upper() in FR_CODES:
        return True
    n = _norm(location)
    strong = bool(_FR_CITIES.search(n)) and not _PARIS_ELSEWHERE.search(n) or bool(_FR_FRA_TOKEN.search(str(location or "")))
    if strong:
        # « Nice » est aussi un mot anglais : seul, sans autre indice français, on reste prudent quand un lieu étranger est cité
        return True
    if _FR_WEAK.search(n):
        return not _FOREIGN.search(n)  # « France » seul, ou « France, Paris » ; pas « BNP Paribas France, Milan »
    return False


_NOT_FIN = re.compile(r"\b(?:service|help|it|support) desk\b|\bhelpdesk\b")
_FINANCE = re.compile(
    r"\brisks?\b|\brisques?\b|\bmarch[ea]s?\b|\bmarkets?\b|\btrading\b|\btraders?\b|\bdesk\b|\bquant\w*"
    r"|\bstructureurs?\b|\bstructuration\b|\bstructur(?:ing|ed)\b|\bderiv\w*|\bderivatives?\b|\bderivatifs?\b"
    r"|\balm\b|\btresorerie\b|\btreasury\b|\basset (?:management|manager)\b|\bgestion d actifs\b"
    r"|\bgestion de (?:portefeuilles?|patrimoine|fortune)\b|\bportfolios?\b|\binvest\w*|\bm ?& ?a\b|\bm and a\b"
    r"|\bfusions? (?:et )?acquisitions?\b|\bcorporate finance\b|\bfinanc\w*|\bcredits?\b|\bcompliance\b"
    r"|\bconformite\b|\baml\b|\bkyc\b|\bblanchiment\b|\baudit (?:financier|interne|comptable)\b"
    r"|\b(?:internal|statutory|financial) audit\b|\bcontroles? de gestion\b|\bcontroll?ing\b|\bcontroleurs? de gestion\b"
    r"|\bcomptab\w*|\baccounting\b|\bfunds?\b|\bfonds\b|\bvaluation\b|\bactuari\w*|\bequity\b|\bequities\b"
    r"|\bfixed income\b|\btaux\b|\bfx\b|\bforex\b|\bwealth\b|\bprivate (?:banking|equity|debt)\b|\bpricing\b"
    r"|\bhedg\w*|\b(?:middle|front|back) office\b|\bbanque\b|\bbanking\b|\bbanker\b|\bbourse\b|\bsecurities\b"
    r"|\bdett\w*|\bdebt\b|\blbo\b|\bliquidity\b|\bliquidite\b|\bregulatory\b|\breglementaire\b|\bbasel\w*|\bbale\b")


def is_finance(title: str) -> bool:
    n = _NOT_FIN.sub(" ", _norm(title))
    return bool(_FINANCE.search(n))


# --- Étiquette de domaine (information sur la carte, ne filtre rien ; is_finance reste le filtre France) -----
_FINANCE_LABEL = re.compile(
    r"\baudit\w*|\btax\w*|\bfiscal\w*|\bcustod\w*|\bcash management\b|\btransfer agen\w*|\bdepositar\w*"
    r"|\bfund (?:admin\w*|services?|operations?|accounting)\b|\bcapital markets?\b|\bsecurities services\b"
    r"|\bcorporate actions?\b|\bsettlements?\b|\breconciliations?\b|\breporting financier\b|\blending\b"
    r"|\bprivate client\w*|\bbank\w*|\bpaiements?\b|\bpayments?\b")
_NOT_FINANCE_LABEL = re.compile(
    r"\blegal\b|\bjuridique\b|\bjuriste\b|\blawyer\b|\bcounsel\b|\bparalegal\b|\bit\b|\binformatique\b"
    r"|\bdevelopers?\b|\bsoftware\b|\bdevops\b|\bcyber\w*|\bhr\b|\bhuman resources\b"
    r"|\bressources humaines\b|\brecruit\w*|\btalent acquisition\b|\bmarketing\b|\bcommunications?\b"
    r"|\bengineer\w*|\bengineering\b|\bingenieurs?\b|\bfacilit\w*|\blogisti\w*|\bprocurement\b"
    r"|\bachats\b|\bmaintenance\b|\bmecanique\b")
DOMAIN_FINANCE, DOMAIN_NOT_FINANCE = "finance", "hors finance probable"


def domain_label(title: str):
    """« finance », « hors finance probable » ou None (titre ambigu ou sans indice : pas d'étiquette).
    Plus large que is_finance (audit, fiscalité, custody, transfer agency, cash management...), car elle n'écarte rien."""
    norm = _norm(title)
    n = _NOT_FIN.sub(" ", norm)
    fin = bool(_FINANCE.search(n) or _FINANCE_LABEL.search(n))
    non = bool(_NOT_FINANCE_LABEL.search(n)) or bool(_NOT_FIN.search(norm))
    if fin and non:
        return None  # « Legal & Compliance », « Financial Engineering », « IT Risk »
    return DOMAIN_FINANCE if fin else DOMAIN_NOT_FINANCE if non else None


def domain_line(title: str) -> str:
    """Ligne de carte « Domaine : ... » (avec saut de ligne initial), ou chaîne vide."""
    label = domain_label(title)
    return f"\n🏷️ <b>Domaine :</b> {label}" if label else ""


def in_scope(location: str, title: str, country_code: str = None) -> bool:
    """Luxembourg : tout. France : seulement les intitulés finance."""
    return is_luxembourg(location, country_code) or (is_france(location, country_code) and is_finance(title))


if __name__ == "__main__":
    T = [
        (is_france, ("Paris", None), True), (is_france, ("La Défense, France", None), True),
        (is_france, ("Île-de-France", None), True), (is_france, ("Lyon (69)", None), True),
        (is_france, ("", "FR"), True), (is_france, ("", "fra"), True), (is_france, ("", "250"), True),
        (is_france, ("Frankfurt (FRA)", None), False), (is_france, ("BNP Paribas France, Milan, Italy", None), False),
        (is_france, ("France", None), True), (is_france, ("Paris, Texas", None), False),
        (is_france, ("London", None), False), (is_france, ("Luxembourg", None), False),
        (is_france, ("Boulogne-Billancourt, Île-de-France, France", None), True),
        (is_france, ("Saint-Étienne", None), True), (is_france, ("Nanterre", "FR"), True),
        (is_luxembourg, ("Luxembourg", None), True), (is_luxembourg, ("Kirchberg", None), True),
        (is_luxembourg, ("Luxemburg-Stadt", None), True), (is_luxembourg, ("", "LU"), True),
        (is_luxembourg, ("L-2449 Luxembourg", None), True), (is_luxembourg, ("Paris", None), False),
        (is_finance, ("Stage Risk Management",), True), (is_finance, ("Stagiaire Marchés de capitaux",), True),
        (is_finance, ("Stage - Contrôle de gestion H/F",), True), (is_finance, ("Internship M&A",), True),
        (is_finance, ("Stage Trésorerie",), True), (is_finance, ("Stage Marketing digital",), False),
        (is_finance, ("Stage Service Desk IT",), False), (is_finance, ("Stage Ressources Humaines",), False),
        (is_finance, ("Stage Gestion d'actifs",), True), (is_finance, ("Quantitative Analyst Intern",), True),
        (is_finance, ("Stage Développeur Java",), False), (is_finance, ("Assistant chargé d'affaires dette privée LBO",), True),
        (in_scope, ("Luxembourg", "Stage RH", None), True), (in_scope, ("Paris", "Stage RH", None), False),
        (in_scope, ("Paris", "Stage Risques de marché", None), True), (in_scope, ("Milan", "Stage Risk", None), False),
        (in_scope, ("", "Stage Credit", "FR"), True),
    ]
    bad = [(f.__name__, a, exp) for f, a, exp in T if f(*a) != exp]
    for b in bad:
        print("ECHEC", b)
    print(f"{len(T) - len(bad)}/{len(T)} OK")
