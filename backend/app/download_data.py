"""Download official monthly archives into the ignored local data/raw folder."""

from __future__ import annotations

import argparse
import json
import urllib.error
import urllib.request
from pathlib import Path

from backend.app.paths import RAW

DATASETS = {
    "status": "estat-estacions-bicing",
    "stations": "informacio-estacions-bicing",
}
API = "https://opendata-ajuntament.barcelona.cat/data/api/3/action/package_show?id={}"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--year", type=int, default=2024)
    parser.add_argument("--months", nargs="+", default=["01"], help="Month numbers; default: 01")
    args = parser.parse_args()
    RAW.mkdir(parents=True, exist_ok=True)

    for kind, dataset in DATASETS.items():
        request = urllib.request.Request(API.format(dataset), headers={"User-Agent": "DockWatch/0.1"})
        with urllib.request.urlopen(request, timeout=30) as response:
            package = json.load(response)["result"]
        for month in args.months:
            prefix = f"{args.year}_{int(month):02d}_"
            resource = next((item for item in package["resources"] if item["name"].startswith(prefix)), None)
            if resource is None:
                raise SystemExit(f"No {kind} archive found for {prefix} in the official catalog.")
            target = RAW / resource["name"]
            if target.exists() and target.stat().st_size == resource.get("size"):
                print(f"Already present: {target.name}")
                continue
            print(f"Downloading {target.name} ({resource.get('size', 'unknown')} bytes)")
            try:
                download = urllib.request.Request(
                    resource["url"],
                    headers={"User-Agent": "Mozilla/5.0 (compatible; DockWatch/0.1)"},
                )
                with urllib.request.urlopen(download, timeout=120) as response, target.open("wb") as output:
                    output.write(response.read())
            except urllib.error.HTTPError as error:
                target.unlink(missing_ok=True)
                raise SystemExit(
                    f"Official archive download failed with HTTP {error.code}. "
                    "Use the DATASET.md links to download the archive in a browser "
                    "and save it in data/raw/."
                ) from error


if __name__ == "__main__":
    main()
