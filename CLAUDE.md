# Instructions pour Claude Code — Projet `job-monitor`

## 1. Contexte du candidat
- **Profil :** Utilisateur, étudiant en 3e année de Bachelor en Sciences Économiques (spécialisation Finance) à l'Université du Luxembourg.
- **Objectif :** Stage de 4 à 6 mois à temps plein débutant en **octobre 2026**.
- **Cibles prioritaires :** 
  - **Lieux :** 1. Luxembourg (UCITS/AIFM, banques privées, dépositaires) | 2. Paris | 3. Suisse / Belgique.
  - **Métiers :** Risk Management (Market, Credit, Liquidity, VaR), Quantitative Finance, Asset Management, Corporate Finance / M&A.
  - **Certifications :** AMF (90/89), Bloomberg BMC/BFF/BQL, LSEG Workspace.

---

## 2. Architecture du système de veille

Dépôt GitHub privé : `https://github.com/UTILISATEUR_GITHUB/job-monitor.git` (branche `main`).

```text
gallant-nobel/
├── .github/workflows/
│   └── monitor_jobs.yml               # Workflow Cloud GitHub Actions (cron toutes les 15 min de 8h à 20h45 Paris)
├── config/
│   ├── quintet_state.txt              # Statut page Quintet (CLOSED ou OPEN_OR_CHANGED)
│   ├── schroders_known_internships.json # IDs des stages Schroders déjà alertés (scan 0-5000)
│   ├── schroders_known_jobs.json      # IDs globaux Schroders
│   └── telegram.json                  # Credentials Bot Telegram (exclu de Git)
├── scripts/
│   ├── check_all_offers.py            # Orchestrateur centralisé (appelé par local + GitHub Actions)
│   ├── schroders_internships_scanner.py # Scanner multi-thread haute performance Schroders (0 à 5000)
│   ├── schroders_startup_check.py     # Script d'alerte bureau Windows au démarrage
│   └── notify_telegram.py             # Client d'envoi Telegram Bot
├── GATES.md                           # Ledger d'acceptation unlazy (4/4 gates validés)
├── requirements.txt                   # Dépendances (requests>=2.31.0)
└── .gitignore                         # Protection stricte de telegram.json, *.env, etc.
```

---

## 3. Détails techniques des intégrations

### A. Schroders (Oracle Cloud HCM)
- **Scanner 0 à 5 000 :** `scripts/schroders_internships_scanner.py`
  - Endpoint REST direct : `https://ekbq.fa.em2.oraclecloud.com/hcmRestApi/resources/latest/recruitingCEJobRequisitionDetails?expand=all&onlyData=true&finder=ById;Id=%22{jid}%22`
  - URL offre publique : `https://ekbq.fa.em2.oraclecloud.com/hcmUI/CandidateExperience/en/sites/Schroders-Careers/job/{jid}`
  - Concurrence : `ThreadPoolExecutor(max_workers=50)` avec `requests.Session` (5000 requêtes en ~25s).
  - Regex stricte mot entier : `re.compile(r'\b(intern|internship|stage|stagiaire|trainee|placement)\b', re.IGNORECASE)` (élimine faux positifs type "Internal Auditor").
  - Formatage : Entreprise, Poste, Lieu (Pays résolu), Lien direct.

### B. Quintet Private Bank
- **Vérification :** `scripts/check_all_offers.py` -> `check_quintet()`
  - URL : `https://www.quintet.com/en-gb/your-career-at-quintet/graduates-and-interns`
  - Détection : présence de `"no Graduate Programme intake for 2026"` -> alerte Telegram si changement.

### C. Bot Telegram
- **Bot :** `@Job_world_67_bot`
- **Config :** `config/telegram.json` (`bot_token`, `chat_id`), jamais commité.
- **Secrets GitHub Actions :** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`.

---

## 4. Double automatisation active

1. **Locale Windows :** Tâche planifiée `JobOffersMonitor_15min`
   - Déclenchée toutes les 15 min de 8h à 20h.
   - Lance `pythonw.exe scripts/check_all_offers.py` en tâche de fond invisible.
2. **Cloud GitHub Actions :** `.github/workflows/monitor_jobs.yml`
   - Cron : `'*/15 6-18 * * *'` (08h00 - 20h45 Paris).
   - Injecte les secrets, lance `check_all_offers.py`, et commit/push l'état mis à jour automatiquement.

---

## 5. Commandes de test rapides
```bash
# Test d'envoi Telegram
python scripts/notify_telegram.py

# Test du scanner Schroders (plage rapide 2145-2165)
python scripts/schroders_internships_scanner.py --test-run

# Exécution complète locale (Schroders + Quintet)
python scripts/check_all_offers.py

# Vérification du statut de la tâche Windows
powershell -Command "Get-ScheduledTaskInfo -TaskName 'JobOffersMonitor_15min'"
```

---

## 6. Règles d'or pour étendre le système
1. **Ajouter une banque/institution :** Créer `scripts/<nom>_scanner.py`, l'importer dans `scripts/check_all_offers.py`, et ajouter son fichier d'état `config/<nom>_known_jobs.json` dans le `git add` du workflow `.github/workflows/monitor_jobs.yml`.
2. **Sécurité :** Ne JAMAIS commiter `config/telegram.json` ou de secret en clair.
3. **Format des alertes Telegram :** Conserver la structure standard :
   - 🏢 **Entreprise :** Nom
   - 💼 **Poste :** Intitulé
   - 📍 **Lieu :** Ville (Pays)
   - 🔗 **Lien :** URL directe vers l'offre

---

## 7. Règles Strictes de Rédaction des Candidatures (INTERDITS ABSOLUS)
Ne JAMAIS écrire ces formules sous AUCUN prétexte dans les lettres ou emails :
- ❌ **INTERDIT :** "À l'attention de l'équipe de recrutement," (utiliser sobrement "Madame, Monsieur," ou cibler le nom)
- ❌ **INTERDIT :** "Je me tiens à votre entière disposition pour échanger avec vous sur ma motivation lors d'un prochain entretien."
- ❌ **INTERDIT :** "Dans cette attente, je vous prie d'agréer, Madame, Monsieur, l'expression de mes salutations distinguées."
- **Terminaisons autorisées :** "Bien cordialement,", "Sincèrement,", "Yours sincerely,", "Best regards,". Style direct, concis, orienté action et chiffres.

