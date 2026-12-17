"""Cargolux : Oracle HCM CE (cargolux-iajigs.fa.ocs.oraclecloud.com, site CargoluxGroundStaff, facette Luxembourg).

Reutilise banks_scanner.fetch_oracle_ce (import local : banks_scanner importe les sources). Filtre stage sur le titre.
"""
from internship_filter import keep_internship  # noqa: E402

HOST, SITE, FACET = "cargolux-iajigs.fa.ocs.oraclecloud.com", "CargoluxGroundStaff", "300000000470365"


def fetch_cargolux() -> list:
    import banks_scanner
    jobs = banks_scanner.fetch_oracle_ce(HOST, SITE, FACET)  # leve si structure Oracle changee
    return [{"id": str(j["id"]), "title": (j["title"] or "").strip(), "location": j.get("location") or "Luxembourg",
             "url": j["url"]}
            for j in jobs if keep_internship(j["title"] or "")]


if __name__ == "__main__":
    import http_util
    http_util.install()
    for j in fetch_cargolux():
        print(j)
