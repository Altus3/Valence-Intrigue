"""Download the current FRA datasets from data.transportation.gov and the
FHWA National Bridge Inventory.

    python -m railxing.fetch --dest raw

The inventory file is large (hundreds of MB); downloads stream to disk.
"""

import argparse
import datetime as dt
import os
import shutil
import sys
import urllib.error
import urllib.request
import zipfile

from .config import INCIDENT_DATASET_ID, INVENTORY_DATASET_ID, NBI_URL, SOCRATA_CSV_URL


def download(dataset_id, dest):
    fetch_url(SOCRATA_CSV_URL.format(id=dataset_id), dest)


def fetch_url(url, dest):
    tmp = dest + ".part"
    print(f"Downloading {url}\n  -> {dest}", file=sys.stderr)
    req = urllib.request.Request(url, headers={"User-Agent": "railxing-pipeline"})
    with urllib.request.urlopen(req, timeout=120) as resp, open(tmp, "wb") as out:
        shutil.copyfileobj(resp, out, length=1 << 20)
    os.replace(tmp, dest)
    print(f"  {os.path.getsize(dest) / 1e6:.1f} MB", file=sys.stderr)


def download_nbi(year, dest_dir):
    """FHWA posts each year's NBI around mid-year; fall back a year if the
    requested one is not up yet."""
    years = [year] if year else [dt.date.today().year, dt.date.today().year - 1]
    for y in years:
        zpath = os.path.join(dest_dir, f"nbi{y}.zip")
        try:
            fetch_url(NBI_URL.format(year=y), zpath)
        except urllib.error.HTTPError as e:
            print(f"  NBI {y}: {e}", file=sys.stderr)
            continue
        with zipfile.ZipFile(zpath) as z:
            names = [n for n in z.namelist() if n.lower().endswith((".txt", ".csv"))]
            if not names:
                raise SystemExit(f"{zpath}: no delimited file inside")
            with z.open(names[0]) as src, open(os.path.join(dest_dir, "nbi.txt"), "wb") as out:
                shutil.copyfileobj(src, out, length=1 << 20)
        print(f"  NBI {y} -> {os.path.join(dest_dir, 'nbi.txt')}", file=sys.stderr)
        return
    raise SystemExit("Could not download the NBI; pass --nbi-year or download it by hand")


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--dest", default="raw")
    p.add_argument("--inventory-id", default=INVENTORY_DATASET_ID)
    p.add_argument("--incidents-id", default=INCIDENT_DATASET_ID)
    p.add_argument("--nbi-year", type=int, help="National Bridge Inventory year (default: latest)")
    p.add_argument("--skip-nbi", action="store_true")
    a = p.parse_args(argv)
    os.makedirs(a.dest, exist_ok=True)
    download(a.inventory_id, os.path.join(a.dest, "inventory.csv"))
    download(a.incidents_id, os.path.join(a.dest, "incidents.csv"))
    if not a.skip_nbi:
        download_nbi(a.nbi_year, a.dest)


if __name__ == "__main__":
    main()
