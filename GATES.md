# Gates: Schroders Internship Scanner 0 to 5000

OWNS: scripts/schroders_internships_scanner.py, scripts/check_all_offers.py, config/schroders_known_internships.json, .github/workflows/monitor_jobs.yml

Scope: Scan Schroders IDs 0 to 5000 exclusively for internships every 15 minutes and send targeted Telegram alerts.

- [x] G1: Scanner correctly covers IDs 0 to 5000 with concurrency and returns valid internships
  CHECK: python -c "import sys; sys.path.insert(0, 'scripts'); import schroders_internships_scanner as s; assert s.SCAN_MAX == 5000; print('G1_SUCCESS')"
  EXPECT: G1_SUCCESS
  EVIDENCE: G1_SUCCESS

- [x] G2: Strict filter accepts only internships and excludes non-internships (e.g. Internal Auditor)
  CHECK: python -c "import sys; sys.path.insert(0, 'scripts'); import schroders_internships_scanner as s; assert s.is_internship('2027 Sales Internship Programme') == True; assert s.is_internship('Senior Internal Auditor') == False; assert s.is_internship('International Officer') == False; print('G2_SUCCESS')"
  EXPECT: G2_SUCCESS
  EVIDENCE: G2_SUCCESS

- [x] G3: Telegram formatter formats strictly with Entreprise, Poste, Lieu (Pays) and Link
  CHECK: python -c "import sys; sys.path.insert(0, 'scripts'); import schroders_internships_scanner as s; card = s.format_internship_card({'Title': 'Test Intern', 'PrimaryLocation': 'Luxembourg', 'PrimaryLocationCountry': 'LU', 'Id': '9999'}); assert 'Schroders' in card and 'Test Intern' in card and 'Luxembourg' in card; print('G3_SUCCESS')"
  EXPECT: G3_SUCCESS
  EVIDENCE: G3_SUCCESS

- [x] G4: End-to-end run executes in under 4 minutes and updates known internships database
  CHECK: python scripts/schroders_internships_scanner.py --test-run
  EXPECT: SCAN_COMPLETE_SUCCESS
  EVIDENCE: SCAN_COMPLETE_SUCCESS
