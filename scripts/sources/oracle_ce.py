"""Oracle HCM Candidate Experience : lecteur partagé (ré-exporté par banks_scanner pour les tests et cargolux)."""
import requests


# Cargolux (site GroundStaff, facette LU) renvoie 0 offre brute de façon normale (source_health : 456 passages à 0,
# jamais >0) : un vrai zéro n'y est pas une panne.
ALLOW_EMPTY_HOSTS = {"cargolux-iajigs.fa.ocs.oraclecloud.com"}


def fetch_oracle_ce(host: str, site: str, location_facet: str) -> list:
    """Oracle HCM Candidate Experience (liste publique, filtrée par lieu côté serveur)."""
    import banks_scanner  # import local : banks_scanner importe les sources
    api = f"https://{host}/hcmRestApi/resources/latest/recruitingCEJobRequisitions"
    jobs, offset = [], 0
    while True:
        finder = (f"findReqs;siteNumber={site},selectedLocationsFacet={location_facet},"
                  f"facetsList=LOCATIONS,limit=50,offset={offset},sortBy=POSTING_DATES_DESC")
        r = requests.get(api, params={"onlyData": "true", "expand": "requisitionList", "finder": finder},
                         headers={**banks_scanner.UA, "Accept": "application/json"}, timeout=20)
        r.raise_for_status()
        items = r.json().get("items") or []
        data = items[0] if items else {}
        total = data.get("TotalJobsCount")
        if "requisitionList" not in data or not isinstance(total, int):
            raise RuntimeError(f"{host} : réponse Oracle sans requisitionList / TotalJobsCount (API modifiée ?)")
        for req in data["requisitionList"]:
            jobs.append({
                "id": req["Id"], "title": req["Title"], "location": req.get("PrimaryLocation"),
                "url": f"https://{host}/hcmUI/CandidateExperience/en/sites/{site}/job/{req['Id']}",
            })
        offset += 50
        if offset >= total or not data["requisitionList"]:
            if len(jobs) != total:
                raise RuntimeError(f"{host} : {len(jobs)} offres lues sur {total} annoncées")
            if not jobs and host not in ALLOW_EMPTY_HOSTS:  # 0 brut = API/facette cassée (EDR LU+FR : jamais 0)
                raise RuntimeError(f"{host} : 0 offre (TotalJobsCount=0) alors que l'API répondait jusqu'ici (facette changée ?)")
            return jobs
