"""Registre des sources de stages (SOURCES : nom -> fetch() -> liste d'offres) ; réexporté par banks_scanner.

Ce module ne contient que les imports et la table : le coeur (état, filtres de périmètre, alertes) reste dans banks_scanner."""
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from internship_filter import is_internship  # noqa: E402


from sources.oracle_ce import fetch_oracle_ce  # noqa: E402,F401  (ré-export : tests, cargolux)


# robots.txt vérifié le 28/10/2026 (règle la plus longue gagne, RFC 9309) : evht.fa.ocs.oraclecloud.eu
# et api.socgen.com répondent 404 (aucune restriction) ; careers.societegenerale.com autorise "/" et
# "/sg-careers-offers/get-token" (seuls /admin/, /search/, /user/... sont interdits).
def fetch_edr():
    return fetch_oracle_ce("evht.fa.ocs.oraclecloud.eu", "CX_7001", "300000000468888;300000000468711")  # facettes Luxembourg ; France (pays, inclut Paris/Lyon/Toulouse)


from sources.sg import fetch_sg, _sg_location, SG_MAX_OFFERS  # noqa: E402,F401
from sources.sg_oracle import fetch_sg_with_oracle  # noqa: E402


def titled(fetch):
    """Sources non filtrées côté serveur : on garde les titres de stage."""
    return lambda: [j for j in fetch() if is_internship(j["title"])]


from sources import (caceis, creditagricole, deloitte, banquedeluxembourg, bcl, luxse,  # noqa: E402
                     ing, ubs, bdo, kpmg, pwc, deutscheboerse, spuerkeess, cssf, raiffeisen, indosuez, grantthornton,
                     alterdomus, lombardodier, arendt, deutschebank, nordea, forvismazars, statestreet, northerntrust,
                     apex, aztec, bny, aed, bil, langhamhall, foyer, wealins, advanzia, ey, bearingpoint, dekabank,
                     quintet, hsbc, blackrock, rothschildco, intesa, amazon, arcelormittal, ferrero, vistra, citco,
                     mandg, iqeq, tmf, esm, csc, utmost, lazard, jpmorgan, juliusbaer, fidelity, axa, natixis,
                     franklintempleton, candriam, ses, dzprivatbank, encevo, post, dws, swisslifeam, waystone, cargolux,
                     paypal, ardian, wellington, linklaters, invesco, blackstone, ssc, capitalgroup, apollo,
                     neubergerberman, brookfield, tarkett, ubp, vodafone, zurich, loyensloeff, baloise, unicredit,
                     paulwurth, luxtrust, listlu, luxinnovation, lalux, bakertilly, ayvens, tenaris, trustmoore,
                     mangopay, swissquote, ocorian, siapartners, elvingerhoss, jtc, capgemini, generali, lih,
                     studentlu, efinancialcareers)
from sources import iagora, pinpoint, avature, ashby, bluebook, stibbe  # noqa: E402  (ajouts sites/agrégateurs 2026-12)
from sources import ats_greenhouse, ats_jobvite, ats_oracle, ats_smartrecruiters, ats_successfactors, ats_talentbrew, ats_workable, ats_workday  # noqa: E402
from sources import ats_guidecom, ats_intervieweb, ats_lever, ats_sr_flat  # noqa: E402  (vague 2 banques 2026-12)
from sources import w2a_sites, w2a_sources, w2a_workday  # noqa: E402  (vague 2 autres 2026-12)
from sources import ats_talentsoft, revoir_sites  # noqa: E402  (revue a_revoir 2026-12)
from sources import abbl  # noqa: E402  (agrégateur ABBL 2026-12)
from sources import ats_skeeled, w3e_sources, w3e_workday  # noqa: E402  (vague 3 employeurs 2026-12)
from sources import w4s_sites, w4s_sources  # noqa: E402  (vague 4 STATEC 2026-12)
from sources import prestige_sites, prestige_sources, prestige_workday  # noqa: E402  (vague Prestige 2026-12)
from sources import cssf_fonds_sources  # noqa: E402  (vague 5 CSSF fonds 2026-12)
from sources import lpea  # noqa: E402  (agrégateur LPEA, vague 3 associations 2026-12)
from sources import lpea, w3a_sources, w3a_workday  # noqa: E402  (vague 3 associations 2026-12)
from sources import w4j_sources  # noqa: E402  (vague 4 repasse JS associations 2026-12)

# sources/ renvoient des stages LU + France ; scope.in_scope() (process_bank) garde LU (tout) et FR (finance).
SOURCES = {
    # BGL BNP Paribas retiré le 23/10/2026 : group.bnpparibas répond 403 (Akamai) y compris sur robots.txt ;
    # fetch_bgl ne passait qu'en imitant un navigateur jusqu'à obtenir le cookie anti-bot. À suivre à la main.
    "Société Générale Luxembourg": titled(lambda: fetch_sg_with_oracle(fetch_sg)),  # sg.py + tenant Oracle CX_1 (ids communs)
    "Edmond de Rothschild": titled(fetch_edr),
    "CACEIS": caceis.fetch_caceis,
    "Crédit Agricole (Amundi)": creditagricole.fetch_creditagricole,
    "Deloitte Luxembourg": deloitte.fetch_deloitte,
    "Banque de Luxembourg": banquedeluxembourg.fetch_banquedeluxembourg,
    "BCL": bcl.fetch_bcl,
    "LuxSE": luxse.fetch_luxse,
    "ING Luxembourg": ing.fetch_ing,
    "UBS Luxembourg": ubs.fetch_ubs,
    "BDO Luxembourg": bdo.fetch_bdo,
    "KPMG Luxembourg": kpmg.fetch_kpmg,
    "PwC Luxembourg": pwc.fetch_pwc,
    "Deutsche Börse / Clearstream": deutscheboerse.fetch_deutscheboerse,
    "Spuerkeess": spuerkeess.fetch_spuerkeess,
    "CSSF": cssf.fetch_cssf,
    "Banque Raiffeisen": raiffeisen.fetch_raiffeisen,
    "Indosuez Wealth Management": indosuez.fetch_indosuez,
    "Grant Thornton Luxembourg": grantthornton.fetch_grantthornton,
    "Alter Domus": alterdomus.fetch_alterdomus,
    "Lombard Odier": lombardodier.fetch_lombardodier,
    "Arendt": arendt.fetch_arendt,
    "Deutsche Bank Luxembourg": deutschebank.fetch_deutschebank,
    "Nordea Luxembourg": nordea.fetch_nordea,
    "Forvis Mazars Luxembourg": forvismazars.fetch_forvismazars,
    "State Street Luxembourg": statestreet.fetch_statestreet,
    "Northern Trust Luxembourg": northerntrust.fetch_northerntrust,
    "Apex Group Luxembourg": apex.fetch_apex,
    "Aztec Group Luxembourg": aztec.fetch_aztec,
    "BNY Luxembourg": bny.fetch_bny,
    "AED (État)": aed.fetch_aed,
    "BIL": bil.fetch_bil,
    "Langham Hall Luxembourg": langhamhall.fetch_langhamhall,
    "Foyer": foyer.fetch_foyer,
    "Wealins": wealins.fetch_wealins,
    "Advanzia Bank": advanzia.fetch_advanzia,
    "EY Luxembourg": ey.fetch_ey,
    "BearingPoint Luxembourg": bearingpoint.fetch_bearingpoint,
    "DekaBank Luxembourg": dekabank.fetch_dekabank,
    "Quintet Private Bank": quintet.fetch_quintet,
    "HSBC Luxembourg": hsbc.fetch_hsbc,
    "BlackRock Luxembourg": blackrock.fetch_blackrock,
    "Rothschild & Co Luxembourg": rothschildco.fetch_rothschildco,
    "Intesa Sanpaolo WM Luxembourg": intesa.fetch_intesa,
    "Amazon Luxembourg (finance)": amazon.fetch_amazon,
    "ArcelorMittal Luxembourg (finance)": arcelormittal.fetch_arcelormittal,
    "Ferrero Luxembourg": ferrero.fetch_ferrero,
    "Vistra Luxembourg": vistra.fetch_vistra,
    "Citco Luxembourg": citco.fetch_citco,
    "M&G Luxembourg": mandg.fetch_mandg,
    "IQ-EQ Luxembourg": iqeq.fetch_iqeq,
    "TMF Group Luxembourg": tmf.fetch_tmf,
    "ESM (Mécanisme européen de stabilité)": esm.fetch_esm,
    "CSC (ex-Intertrust) Luxembourg": csc.fetch_csc,
    "Lazard": lazard.fetch_lazard,
    "Utmost (ex-Lombard International)": utmost.fetch_utmost,
    "J.P. Morgan Luxembourg": jpmorgan.fetch_jpmorgan,
    "Julius Baer Luxembourg": juliusbaer.fetch_juliusbaer,
    "Fidelity International Luxembourg": fidelity.fetch_fidelity,
    "AXA Luxembourg": axa.fetch_axa,
    "Franklin Templeton Luxembourg": franklintempleton.fetch_franklintempleton,
    # Pictet : robots.txt "Disallow: /" -> non scrapé. Natixis : usage perso (29/10/2026), sources_disabled.json si partagé.
    "Natixis Luxembourg (perso)": natixis.fetch_natixis,  # API WordPress /app/wp-json (robots.txt n'interdit que les pages /emploi/)
    "Candriam": candriam.fetch_candriam, "SES": ses.fetch_ses, "POST Luxembourg": post.fetch_post,
    "DZ Privatbank Luxembourg": dzprivatbank.fetch_dzprivatbank, "Encevo / Creos": encevo.fetch_encevo,
    "DWS Luxembourg": dws.fetch_dws, "Swiss Life Asset Managers Luxembourg": swisslifeam.fetch_swisslifeam,
    "Waystone Luxembourg": waystone.fetch_waystone, "Cargolux": cargolux.fetch_cargolux, "PayPal Europe": paypal.fetch_paypal,
    "Ardian Luxembourg": ardian.fetch_ardian, "Wellington Luxembourg": wellington.fetch_wellington,
    "Linklaters Luxembourg": linklaters.fetch_linklaters, "Invesco Luxembourg": invesco.fetch_invesco,
    "Blackstone Luxembourg": blackstone.fetch_blackstone, "SS&C Luxembourg": ssc.fetch_ssc,
    "Capital Group Luxembourg": capitalgroup.fetch_capitalgroup, "Apollo Luxembourg": apollo.fetch_apollo,
    "Neuberger Berman Luxembourg": neubergerberman.fetch_neubergerberman,
    "Brookfield Luxembourg": brookfield.fetch_brookfield, "Tarkett Luxembourg": tarkett.fetch_tarkett,
    "UBP Luxembourg": ubp.fetch_ubp, "Vodafone Procurement Luxembourg": vodafone.fetch_vodafone,
    "Zurich Luxembourg": zurich.fetch_zurich, "Loyens & Loeff Luxembourg": loyensloeff.fetch_loyensloeff,
    "Baloise Luxembourg": baloise.fetch_baloise, "UniCredit Luxembourg": unicredit.fetch_unicredit,
    "Paul Wurth Luxembourg": paulwurth.fetch_paulwurth, "LuxTrust": luxtrust.fetch_luxtrust, "LIST": listlu.fetch_listlu,
    "Luxinnovation": luxinnovation.fetch_luxinnovation, "LALUX Assurances": lalux.fetch_lalux,
    "Baker Tilly Luxembourg": bakertilly.fetch_bakertilly,
    "Ayvens Luxembourg": ayvens.fetch_ayvens, "Tenaris Luxembourg": tenaris.fetch_tenaris,
    "Trustmoore": trustmoore.fetch_trustmoore, "Mangopay": mangopay.fetch_mangopay,
    "Swissquote": swissquote.fetch_swissquote, "Ocorian": ocorian.fetch_ocorian,
    "Sia Partners": siapartners.fetch_siapartners, "Elvinger Hoss": elvingerhoss.fetch_elvingerhoss,
    "JTC": jtc.fetch_jtc, "Capgemini / Sogeti Luxembourg": capgemini.fetch_capgemini,
    "Generali Luxembourg": generali.fetch_generali, "LIH (Luxembourg Institute of Health)": lih.fetch_lih,
    # Agrégateurs (dedup.AGGREGATORS : traités en dernier, offres déjà vues sur un site d'entreprise = mémorisées sans alerte).
    # Abandonnés le 08/12/2026 (robots.txt interdit ou défi anti-robot) : moovijob, fr.jobs.lu, alleyesonme.jobs, Welcome to the Jungle.
    "student.lu": studentlu.fetch_studentlu, "student.lu (jobs étudiants)": studentlu.fetch_studentlu_jobs,
    "eFinancialCareers": efinancialcareers.fetch_efinancialcareers,
    # BGL, BEI : robots.txt inaccessible (403 Akamai / WAF sur la page liste) ; Banque Havilland : n'existe plus (Rangecourt).
    # --- Ajouts sites/agrégateurs 2026-12 ---
    # iAgora : agrégateur (employeur presque toujours masqué : doublons possibles avec les sites d'entreprise, voir sources/iagora.py).
    "iAgora": iagora.fetch_iagora,
    "Ogier Luxembourg": pinpoint.fetch_ogier, "Baker McKenzie Luxembourg": avature.fetch_bakermckenzie,
    "Satispay Europe": ashby.fetch_satispay, "Stibbe Luxembourg": stibbe.fetch_stibbe,
    "Commission européenne (Blue Book)": bluebook.fetch_bluebook,
    # --- Ajouts ATS 2026-12 ---
    # Plateformes ATS standard (lecteurs génériques sources/ats_*.py, robots.txt vérifié le 15/12/2026). Chaque fonction renvoie
    # seulement les stages (keep_internship) ; les offres LU hors stage sont lues puis écartées. Écartés le 15/12/2026 : Hines (0 offre LU), Payoneer/Adyen (0 LU), Worldline et Allianz (liste non rendue / filtre lieu absent côté serveur), Citi.
    "Goldman Sachs Luxembourg": ats_oracle.fetch_goldmansachs,
    "A&O Shearman Luxembourg": ats_talentbrew.fetch_aoshearman,
    "Wavestone Luxembourg": ats_smartrecruiters.fetch_wavestone,
    "Mirabaud Luxembourg": ats_smartrecruiters.fetch_mirabaud,
    "Maples Group Luxembourg": ats_jobvite.fetch_maples,
    "Permira": ats_greenhouse.fetch_permira,
    "EQT": ats_greenhouse.fetch_eqt,
    "Eurobank Private Bank Luxembourg": ats_workable.fetch_eurobank,
    "Barclays Luxembourg": ats_workday.fetch_barclays,
    "Bank of America Luxembourg": ats_workday.fetch_bankofamerica,
    "Nomura Luxembourg": ats_successfactors.fetch_nomura,
    "Swiss Re Luxembourg": ats_successfactors.fetch_swissre,
    "SIX Luxembourg": ats_successfactors.fetch_six,
    # --- Vague 2 banques 2026-12 ---
    # Catalogue complet des banques LU : docs/catalogue_banques.csv. robots.txt vérifié le 15/12/2026 pour chaque hôte.
    "SEB Luxembourg": ats_lever.fetch_seb,
    "RiverBank Luxembourg": ats_sr_flat.fetch_riverbank,
    "MUFG Investor Services Luxembourg": ats_sr_flat.fetch_mufg,
    "Hauck Aufhäuser Lampe Luxembourg": ats_guidecom.fetch_hauck,
    "Mediobanca International (Luxembourg)": ats_intervieweb.fetch_mediobanca,
    "Riverty Bank Luxembourg": ats_successfactors.fetch_riverty,
    "Mizuho Luxembourg": ats_successfactors.fetch_mizuho,
    "Brown Brothers Harriman Luxembourg": ats_workday.fetch_bbh,
    "Rakuten Europe Bank": ats_workday.fetch_rakuten,
    # --- Vague 2 autres 2026-12 ---
    # Hors banques, lecteurs génériques (sources/w2a_*.py, ats_phenom.py, ats_personio.py), robots.txt vérifié le 15/12/2026. Écartés (voir docs/catalogue_entreprises.csv) :
    # Natixis IM (Jobvite US seulement), PartnerRe/Sopra Steria (SmartRecruiters redirige vers leur site), Patrizia/Carlyle (403 anti-robot), Crestbridge (UltiPro Disallow /).
    "Ares Luxembourg": w2a_workday.fetch_ares, "T. Rowe Price Luxembourg": w2a_workday.fetch_troweprice,
    "AllianceBernstein Luxembourg": w2a_workday.fetch_alliancebernstein, "Nuveen Luxembourg": w2a_workday.fetch_nuveen,
    "Goodyear Luxembourg": w2a_workday.fetch_goodyear,
    "Dentons Luxembourg": w2a_sources.fetch_dentons, "Cinven": w2a_sources.fetch_cinven, "SCOR Luxembourg": w2a_sources.fetch_scor,
    "Fanuc Europe (Luxembourg)": w2a_sources.fetch_fanuc, "Partners Group Luxembourg": w2a_sources.fetch_partnersgroup, "Avaloq Luxembourg": w2a_sources.fetch_avaloq, "Kuehne+Nagel Luxembourg": w2a_sources.fetch_kuehnenagel,
    "NTT DATA Luxembourg": w2a_sources.fetch_nttdata, "DuPont Luxembourg": w2a_sources.fetch_dupont,
    "Moore TK Luxembourg": w2a_sources.fetch_mooretk,
    "Bonn Steichen & Partners Luxembourg": w2a_sites.fetch_bsp, "OneLife": w2a_sites.fetch_onelife,
    # --- eqai 2026-12 ---
    # EFG : tenant Oracle fa-eqai-saasfaprod1 (CX_1001, robots 404), sondage par numéro dans oracle_probe.py (même clé). Accenture : Workday AccentureCareers (robots : Allow /AccentureCareers/).
    "EFG Bank Luxembourg": ats_oracle.fetch_efg, "Accenture Luxembourg": ats_workday.fetch_accenture,
    # --- Revoir 2026-12 ---
    # Revue des lignes a_revoir des catalogues (docs/catalogue_*.csv) ; robots.txt vérifié le 15/12/2026. LBBW / NORD/LB : SuccessFactors allemand (0 offre LU au test), CA-CIB : Talentsoft (pays LU/FR lus dans les facettes).
    "Credit Agricole CIB Luxembourg": ats_talentsoft.fetch_cacib,
    "LBBW Luxembourg": ats_successfactors.fetch_lbbw, "NORD/LB Luxembourg": ats_successfactors.fetch_nordlb,
    "John Deere Luxembourg": ats_successfactors.fetch_deere, "Bank of China Luxembourg": ats_smartrecruiters.fetch_bankofchina,
    "CIBC Capital Markets Luxembourg": w2a_workday.fetch_cibc, "Robeco Luxembourg": w2a_workday.fetch_robeco,
    "IEE Luxembourg": revoir_sites.fetch_iee,
    # --- ABBL 2026-12 ---
    # Agrégateur des offres des banques membres (sitemap + fiches rendues serveur, robots.txt ouvert le 15/12/2026) ; dedup.AGGREGATORS.
    "ABBL (offres des banques membres)": abbl.fetch_abbl,
    # --- CSSF 2026-12 ---
    # Recoupement catalogue / liste ECB des IFM (credit institutions LU, 15/12/2026) : lecteurs génériques, robots.txt vérifié le 15/12/2026 ; 0 offre LU lue.
    "Lloyds Bank Corporate Markets Luxembourg": ats_workday.fetch_lloyds, "BHW Bausparkasse Luxembourg": ats_workday.fetch_postbank,
    "Novo Banco Luxembourg": ats_successfactors.fetch_novobanco,
    # --- Vague 3 employeurs 2026-12 ---
    # Classement STATEC des principaux employeurs (docs/catalogue_employeurs.csv). Skeeled (ats_skeeled, page board rendue serveur, robots.txt ouvert) :
    # stages + jobs étudiants (kind=job_etudiant) ; Avery Dennison / ARHS : SmartRecruiters ; Sword : Workable ; ISS : SuccessFactors ; Dennemeyer : Workday (0 offre LU au test).
    "Auchan Luxembourg": ats_skeeled.fetch_auchan, "Luxlait": ats_skeeled.fetch_luxlait, "Delhaize Luxembourg": ats_skeeled.fetch_delhaize,
    "Arcus (Kanner Jugend a Famill)": ats_skeeled.fetch_arcus, "Autopolis": ats_skeeled.fetch_autopolis, "Socom": ats_skeeled.fetch_socom,
    "CJF": ats_skeeled.fetch_cjf, "Rotarex": ats_skeeled.fetch_rotarex, "ONET Luxembourg": ats_skeeled.fetch_onet,
    "Centre Hospitalier du Nord": ats_skeeled.fetch_chdn, "Fondation Kräizbierg": ats_skeeled.fetch_kraizbierg,
    "Fondation Lëtzebuerger Kannerduerf": ats_skeeled.fetch_kannerduerf, "Fonds du Logement": ats_skeeled.fetch_fondsdulogement,
    "Avery Dennison Luxembourg": w3e_sources.fetch_averydennison, "ARHS Luxembourg": w3e_sources.fetch_arhs,
    "Sword Technologies Luxembourg": w3e_sources.fetch_sword, "Dennemeyer Luxembourg": w3e_workday.fetch_dennemeyer,
    "ISS Luxembourg": w3e_sources.fetch_iss,
    # --- Vague 3 associations 2026-12 ---
    # LPEA (private equity LU) : tableau d'offres des membres (sitemap + fiches rendues serveur, robots.txt ouvert le 15/12/2026) ; dedup.AGGREGATORS.
    "LPEA (offres des membres)": lpea.fetch_lpea,
    # Membres ACA / LPEA : lecteurs génériques, ids repérés sur le lien carrières du site du membre (annuaires lus le 15/12/2026), robots.txt vérifié à la lecture réelle.
    "EisnerAmper Luxembourg": w3a_workday.fetch_eisneramper,
    "AIG Europe Luxembourg": w3a_workday.fetch_aig,
    "SI Insurance (Europe) / Sompo": w3a_workday.fetch_sompo,
    "Lloyd's Insurance Company (Lloyd's Europe)": w3a_workday.fetch_lloydseurope,
    "Acolin Luxembourg (Broadridge)": w3a_workday.fetch_broadridge,
    "ICG Luxembourg": w3a_workday.fetch_icg,
    "Hogan Lovells Luxembourg": w3a_workday.fetch_hoganlovells,
    "Mourant Luxembourg": w3a_workday.fetch_mourant,
    "Norton Rose Fulbright Luxembourg": w3a_workday.fetch_nortonrose,
    "SEI Investments Luxembourg": w3a_workday.fetch_sei,
    "Triton Luxembourg": w3a_workday.fetch_triton,
    "Goodwin Procter Luxembourg": w3a_workday.fetch_goodwin,
    "Corpay Luxembourg": w3a_workday.fetch_corpay,
    "FE fundinfo Luxembourg": w3a_sources.fetch_fefundinfo,
    "Avega Luxembourg": w3a_sources.fetch_avega,
    "Prime AIFM Luxembourg": w3a_sources.fetch_primeaifm,
    "DM Financial Luxembourg": w3a_sources.fetch_dmfinancial,
    "Norvestor Luxembourg": w3a_sources.fetch_norvestor,
    "Pemberton Luxembourg": w3a_sources.fetch_pemberton,
    "RFA Luxembourg": w3a_sources.fetch_rfa,
    "TPG Luxembourg": w3a_sources.fetch_tpg,
    "Convex Europe": w3a_sources.fetch_convex,
    "Finologee": w3a_sources.fetch_finologee,
    "IK Partners Luxembourg": w3a_sources.fetch_ikpartners,
    "Simpson Thacher Luxembourg": w3a_workday.fetch_simpsonthacher,
    "Carta Luxembourg": w3a_sources.fetch_carta,
    # --- Vague 4 repasse 2026-12 ---
    "Embankment Luxembourg": w4j_sources.fetch_embankment,
    "Legalfly Luxembourg": w4j_sources.fetch_legalfly,
    "PAI Partners Luxembourg": w4j_sources.fetch_paipartners,
    # --- Vague 4 STATEC 2026-12 ---
    # Classement STATEC rangs 201-387 (docs/catalogue_employeurs.csv) : lecteurs génériques, lectures réelles du 16/12/2026 (robots.txt contrôlé).
    # Skeeled : SNHBM, INCA ; Lever : Sfeir, PM-International ; SuccessFactors : LISER, Meliá ; Phenom : Thales, DHL ; Breezy : Cronos ; sites propres : Philharmonie, Losch, Päiperléck.
    "SNHBM": w4s_sources.fetch_snhbm, "INCA Ingénieurs Conseils Associés": w4s_sources.fetch_inca,
    "Sfeir Benelux": w4s_sources.fetch_sfeir, "PM-International": w4s_sources.fetch_pminternational,
    "LISER": w4s_sources.fetch_liser, "Meliá Luxembourg": w4s_sources.fetch_melia,
    "Thales Luxembourg": w4s_sources.fetch_thales, "DHL Express Luxembourg": w4s_sources.fetch_dhl,
    "Cronos Europa Luxembourg": w4s_sources.fetch_cronos, "Philharmonie Luxembourg": w4s_sites.fetch_philharmonie,
    "Losch Luxembourg": w4s_sites.fetch_losch, "Päiperléck": w4s_sites.fetch_paiperleck,
    # --- Prestige 2026-12 ---
    # docs/catalogue_prestige.csv : employeurs prestigieux de la finance à Paris (lectures réelles du 17/12/2026, robots.txt contrôlé).
    # tal.net : Jefferies, Moelis, Perella Weinberg, L.E.K. ; Teamtailor : Kepler Cheuvreux ; Phenom : BCG ; SuccessFactors : CFM, Fitch ; TalentBrew : Moody's ;
    # Greenhouse : Point72, Squarepoint, Jump Trading, Tower Research ; SmartRecruiters : Roland Berger, Sycomore ; Workday : Kearney, Freshfields ; sites : Euronext, Comgest.
    "Jefferies Paris": prestige_sources.fetch_jefferies, "Moelis Paris": prestige_sources.fetch_moelis,
    "Perella Weinberg Partners Paris": prestige_sources.fetch_pwp, "L.E.K. Consulting Paris": prestige_sources.fetch_lek,
    "Kepler Cheuvreux Paris": prestige_sources.fetch_kepler, "BCG Paris": prestige_sources.fetch_bcg,
    "CFM Paris": prestige_sources.fetch_cfm, "Fitch Ratings Paris": prestige_sources.fetch_fitch,
    "Moody's Paris": prestige_sources.fetch_moodys, "Point72 Paris": prestige_sources.fetch_point72,
    "Squarepoint Capital Paris": prestige_sources.fetch_squarepoint, "Jump Trading Paris": prestige_sources.fetch_jump,
    "Tower Research Capital Paris": prestige_sources.fetch_tower, "Roland Berger Paris": prestige_sources.fetch_rolandberger,
    "Sycomore AM Paris": prestige_sources.fetch_sycomore, "Kearney Paris": prestige_workday.fetch_kearney,
    "Freshfields Paris": prestige_workday.fetch_freshfields, "Euronext": prestige_sites.fetch_euronext,
    "Comgest": prestige_sites.fetch_comgest,
    # --- Vague 5 CSSF fonds 2026-12 ---
    # docs/catalogue_cssf_fonds.csv : ManCos (ch. 15/16) et AIFM des listes CSSF NUMERO_SIGNALETIQUE_SOCIETE_DE_GESTION.zip / IDENTIFIANTS_AIFM.zip du 17/12/2026.
    # Lever : Harrison Street ; BambooHR (nouveau lecteur générique ats_bamboohr) : BlueOrchard.
    "Harrison Street Luxembourg": cssf_fonds_sources.fetch_harrison_street, "BlueOrchard Luxembourg": cssf_fonds_sources.fetch_blueorchard,
}
