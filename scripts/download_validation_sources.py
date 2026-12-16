"""Cache official CPV vocabularies and the selected ONRC snapshot locally."""

from __future__ import annotations

import hashlib
import json
import subprocess
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data/raw/reference"
CPV_URL = "https://ted.europa.eu/documents/d/ted/cpv_2008_xml"
CROSSWALK_URL = "https://ted.europa.eu/documents/d/ted/correspondance_2003-2007_en"
ONRC_PACKAGE = "firme-19-10-2026"


def sha256(path):
    h = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(4 * 1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def get(url, path, expected=None):
    if not path.exists():
        tmp = path.with_suffix(path.suffix + ".download")
        subprocess.run(
            [
                "curl",
                "--fail",
                "--location",
                "--silent",
                "--show-error",
                "--retry",
                "2",
                "--max-time",
                "180",
                url,
                "-o",
                str(tmp),
            ],
            check=True,
        )
        if expected and tmp.stat().st_size != expected:
            raise ValueError("Source download size mismatch")
        tmp.replace(path)
    if expected and path.stat().st_size != expected:
        raise ValueError("Cached source size mismatch")
    return {
        "url": url,
        "path": str(path.relative_to(ROOT)),
        "sha256": sha256(path),
        "bytes": path.stat().st_size,
    }


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    catalog = OUT / "onrc-package-2026-10-19.json"
    subprocess.run(
        [
            "curl",
            "--fail",
            "--location",
            "--silent",
            "--show-error",
            "--max-time",
            "60",
            f"https://data.gov.ro/api/3/action/package_show?id={ONRC_PACKAGE}",
            "-o",
            str(catalog),
        ],
        check=True,
    )
    payload = json.loads(catalog.read_text())
    if not payload.get("success"):
        raise ValueError("ONRC package lookup failed")
    package = payload["result"]
    resource = next(r for r in package["resources"] if r["name"].upper() == "OD_FIRME.CSV")
    onrc = get(resource["url"], OUT / "onrc-2026-10-19.csv", int(resource["size"]))
    onrc.update(
        snapshot_date="2026-10-19",
        package_url="https://data.gov.ro/dataset/" + ONRC_PACKAGE,
        license_title=package["license_title"],
        resource_id=resource["id"],
    )
    cpv = get(CPV_URL, OUT / "cpv-2008.zip")
    xml = OUT / "cpv-2008.xml"
    # Always extract from the archive whose digest enters the validation manifest.
    try:
        with zipfile.ZipFile(OUT / "cpv-2008.zip") as archive:
            xml.write_bytes(archive.read("cpv_2008.xml"))
    except NotImplementedError:
        with xml.open("wb") as output:
            subprocess.run(
                ["unzip", "-p", str(OUT / "cpv-2008.zip"), "cpv_2008.xml"],
                stdout=output,
                check=True,
            )
    crosswalk = get(CROSSWALK_URL, OUT / "cpv-correspondence.xlsx")
    manifest = {
        "onrc": onrc,
        "cpv2008": cpv,
        "cpv2003_crosswalk": crosswalk,
        "cpv_xml_sha256": sha256(xml),
        "cpv_documentation": "https://ted.europa.eu/ro/simap/cpv",
        "scope": "Only ONRC company basics; no legal-representative or personal-address tables are ingested.",
    }
    (OUT / "validation_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(json.dumps({k: v.get("bytes") for k, v in manifest.items() if isinstance(v, dict)}))


if __name__ == "__main__":
    main()
