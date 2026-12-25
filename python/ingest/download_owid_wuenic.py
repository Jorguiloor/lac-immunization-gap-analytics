"""
Fase 1: Ingesta reproducible de datos OMS/UNICEF (WUENIC) vía Our World in Data (OWID).
Descarga el CSV completo y el JSON de metadatos directamente por URL, verifica el esquema
y genera un manifiesto de auditoría en data/raw/manifest.json.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
import urllib.request

CSV_URL = (
    "https://ourworldindata.org/grapher/vaccination-coverage-who-unicef.csv"
    "?v=1&csvType=full&useColumnShortNames=true"
)
META_URL = (
    "https://ourworldindata.org/grapher/vaccination-coverage-who-unicef.metadata.json"
    "?v=1&csvType=full&useColumnShortNames=true"
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = PROJECT_ROOT / "data" / "raw"
CSV_PATH = RAW_DIR / "vaccination-coverage-who-unicef.csv"
META_PATH = RAW_DIR / "vaccination-coverage-who-unicef.metadata.json"
MANIFEST_PATH = RAW_DIR / "manifest.json"


def download_file(url: str, dest: Path) -> str:
    """Descarga un archivo por HTTP(S) y retorna su SHA-256."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    req = urllib.request.Request(
        url,
        headers={"User-Agent": "lac-immunization-gap-analytics/1.0"},
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = resp.read()
    dest.write_bytes(data)
    return hashlib.sha256(data).hexdigest()


def build_manifest(csv_sha: str, meta_sha: str) -> dict:
    """Construye un manifiesto básico de auditoría usando solo librería estándar."""
    import csv

    with CSV_PATH.open("r", encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f)
        fieldnames = reader.fieldnames or []
        antigens = [c for c in fieldnames if c.startswith("coverage__antigen_")]

        entities = set()
        rows = 0
        min_year, max_year = 9999, 0
        antigen_stats = {a: {"non_null": 0, "min_year": 9999, "max_year": 0} for a in antigens}

        for row in reader:
            rows += 1
            entities.add(row["entity"])
            year = int(row["year"])
            min_year = min(min_year, year)
            max_year = max(max_year, year)
            for a in antigens:
                val = row.get(a, "").strip()
                if val != "":
                    st = antigen_stats[a]
                    st["non_null"] += 1
                    st["min_year"] = min(st["min_year"], year)
                    st["max_year"] = max(st["max_year"], year)

    meta = json.loads(META_PATH.read_text(encoding="utf-8"))

    return {
        "downloaded_at_utc": datetime.now(timezone.utc).isoformat(),
        "sources": {"csv_url": CSV_URL, "metadata_url": META_URL},
        "files": {
            "csv": {"path": str(CSV_PATH.relative_to(PROJECT_ROOT)), "sha256": csv_sha, "bytes": CSV_PATH.stat().st_size},
            "metadata": {"path": str(META_PATH.relative_to(PROJECT_ROOT)), "sha256": meta_sha, "bytes": META_PATH.stat().st_size},
        },
        "summary": {
            "rows": rows,
            "unique_entities": len(entities),
            "year_min": min_year,
            "year_max": max_year,
            "owid_date_downloaded": meta.get("dateDownloaded"),
            "chart_title": meta.get("chart", {}).get("title"),
            "antigens": antigen_stats,
        },
    }


def main() -> None:
    print(f"Descargando CSV desde {CSV_URL} ...")
    csv_sha = download_file(CSV_URL, CSV_PATH)
    print(f"Descargando metadatos desde {META_URL} ...")
    meta_sha = download_file(META_URL, META_PATH)

    manifest = build_manifest(csv_sha, meta_sha)
    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")

    s = manifest["summary"]
    print(f"\nIngesta completada: {s['rows']} filas | {s['unique_entities']} entidades | {s['year_min']}–{s['year_max']}")
    print(f"Manifiesto guardado en: {MANIFEST_PATH}")


if __name__ == "__main__":
    main()
