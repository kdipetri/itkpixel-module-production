#!/usr/bin/env python3
"""Copy the parquet export from EOS to data/ (lxplus / UChicago AF, where /eos is mounted).

Usage:
    python3 copy_parquets_eos.py [--eos-dir DIR]

Copies the parquets listed in the export's index.html (the same set as the web page that
download_parquets.py reads). Default DIR is the latest export (latest_preproc symlink);
pass e.g. .../parquets_archive/2026-12-03/collected for an older one.
"""

import argparse
import re
import shutil
import sys
from pathlib import Path

from itkprod.paths import DATA

EOS_DIR  = Path("/eos/atlas/atlascerngroupdisk/det-itk/general/pixels/modules_reporting"
                "/parquets_archive/latest_preproc")
DATA_DIR = DATA


def copy_parquets(eos_dir=EOS_DIR):
    eos_dir = Path(eos_dir).resolve()
    if not eos_dir.is_dir():
        print(f"{eos_dir} not found — is /eos mounted here? Use download_parquets.py instead.")
        sys.exit(1)
    DATA_DIR.mkdir(exist_ok=True)
    print(f"Copying from {eos_dir}\n")

    index = eos_dir / "index.html"
    names = re.findall(r'href="([^"]+\.parquet)"', index.read_text()) if index.exists() else []
    names = [Path(n).name for n in names] or sorted(f.name for f in eos_dir.glob("*.parquet"))
    if not names:
        print("No parquet files found.")
        sys.exit(1)

    for name in names:
        src, dest = eos_dir / name, DATA_DIR / name
        tmp = dest.with_name(dest.name + ".part")   # never leave a truncated parquet behind
        print(f"  {name} ... ", end="", flush=True)
        shutil.copyfile(src, tmp)
        if tmp.stat().st_size != src.stat().st_size:
            tmp.unlink(missing_ok=True)
            raise IOError(f"{name}: copied size differs from source")
        tmp.replace(dest)
        print(f"{dest.stat().st_size / 1e6:.1f} MB")
    print("\nDone.")


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--eos-dir", default=str(EOS_DIR))
    copy_parquets(ap.parse_args().eos_dir)
