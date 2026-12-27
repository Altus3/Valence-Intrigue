"""Step 1 of the pipeline: download the government data files.

    python -m railxing.fetch --dest raw

Writes three files that the later steps read:

    raw/inventory.csv   every US railroad crossing (FRA Form 71)
    raw/incidents.csv   every reported train/vehicle collision (FRA Form 57)
    raw/nbi.txt         every US highway bridge (FHWA National Bridge Inventory)

The inventory is hundreds of megabytes, so files are copied to disk in
chunks instead of being held in memory.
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

COPY_CHUNK_BYTES = 1 << 20  # 1 MB


def fetch_url(url, dest):
    """Download a URL to a file.

    We write to "<dest>.part" and rename it at the end. If the download is
    interrupted, a half-finished file can never be mistaken for a good one.
    """
    partial = dest + ".part"
    print(f"Downloading {url}\n  -> {dest}", file=sys.stderr)
    request = urllib.request.Request(url, headers={"User-Agent": "railxing-pipeline"})
    with urllib.request.urlopen(request, timeout=120) as response, open(partial, "wb") as out:
        shutil.copyfileobj(response, out, length=COPY_CHUNK_BYTES)
    os.replace(partial, dest)
    print(f"  {os.path.getsize(dest) / 1e6:.1f} MB", file=sys.stderr)


def download(dataset_id, dest):
    """Download one FRA dataset from data.transportation.gov."""
    fetch_url(SOCRATA_CSV_URL.format(id=dataset_id), dest)


def download_nbi(year, dest_dir):
    """Download the bridge inventory and unzip it to nbi.txt.

    A new year's file appears around mid-year. If no year was asked for, try
    this year and then fall back to last year.
    """
    this_year = dt.date.today().year
    for y in [year] if year else [this_year, this_year - 1]:
        zip_path = os.path.join(dest_dir, f"nbi{y}.zip")
        try:
            fetch_url(NBI_URL.format(year=y), zip_path)
        except urllib.error.HTTPError as e:
            print(f"  NBI {y}: {e}", file=sys.stderr)
            continue
        text_path = os.path.join(dest_dir, "nbi.txt")
        _extract_first_table(zip_path, text_path)
        print(f"  NBI {y} -> {text_path}", file=sys.stderr)
        return
    raise SystemExit("Could not download the NBI; pass --nbi-year or download it by hand")


def _extract_first_table(zip_path, dest):
    """Copy the first .txt or .csv file inside a zip to dest."""
    with zipfile.ZipFile(zip_path) as archive:
        names = [n for n in archive.namelist() if n.lower().endswith((".txt", ".csv"))]
        if not names:
            raise SystemExit(f"{zip_path}: no delimited file inside")
        with archive.open(names[0]) as src, open(dest, "wb") as out:
            shutil.copyfileobj(src, out, length=COPY_CHUNK_BYTES)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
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
