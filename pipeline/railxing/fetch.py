"""Download the current FRA datasets from data.transportation.gov.

    python -m railxing.fetch --dest raw

The inventory file is large (hundreds of MB); downloads stream to disk.
"""

import argparse
import os
import shutil
import sys
import urllib.request

from .config import INCIDENT_DATASET_ID, INVENTORY_DATASET_ID, SOCRATA_CSV_URL


def download(dataset_id, dest):
    url = SOCRATA_CSV_URL.format(id=dataset_id)
    tmp = dest + ".part"
    print(f"Downloading {url}\n  -> {dest}", file=sys.stderr)
    req = urllib.request.Request(url, headers={"User-Agent": "railxing-pipeline"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
        shutil.copyfileobj(resp, out, length=1 << 20)
    os.replace(tmp, dest)
    print(f"  {os.path.getsize(dest) / 1e6:.1f} MB", file=sys.stderr)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dest", default="raw")
    p.add_argument("--inventory-id", default=INVENTORY_DATASET_ID)
    p.add_argument("--incidents-id", default=INCIDENT_DATASET_ID)
    a = p.parse_args(argv)
    os.makedirs(a.dest, exist_ok=True)
    download(a.inventory_id, os.path.join(a.dest, "inventory.csv"))
    download(a.incidents_id, os.path.join(a.dest, "incidents.csv"))


if __name__ == "__main__":
    main()
