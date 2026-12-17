"""Vague 3 « employeurs » : Workday (lecteur générique ats_workday). robots.txt de dennemeyer.wd3.myworkdayjobs.com (2026-12-15) :
seulement « Disallow: /refreshFacet/ ». Module classé « Workday » (hôte myworkdayjobs.com ci-dessous) : limiteur sériel de http_util."""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sources.ats_workday import fetch_workday  # noqa: E402


def fetch_dennemeyer() -> list[dict]:
    return fetch_workday("dennemeyer.wd3.myworkdayjobs.com", "dennemeyer", ["dennemeyer_careers"], "Dennemeyer Luxembourg")


if __name__ == "__main__":
    import http_util
    sys.stdout.reconfigure(encoding="utf-8")
    http_util.install()
    print(fetch_dennemeyer())
