"""Repository-root-anchored paths, so every script works from any working directory.

Layout:
    data/          raw parquet exports + graded parquets   (gitignored)
    metadata/      configuration JSON / CSV                 (tracked)
    cache/         API caches (pcb_data.json)               (gitignored)
    web/           the published website: index.html (tracked) + plots/, inventory/ (generated)
    output/<study>/  outputs of studies/<study>/*.py        (gitignored)
"""

import os
from pathlib import Path

ROOT = Path(os.environ.get("ITKPROD_ROOT", Path(__file__).resolve().parents[2]))

DATA = ROOT / "data"
METADATA = ROOT / "metadata"
CACHE = ROOT / "cache"
WEB = ROOT / "web"
PLOTS = WEB / "plots"
INVENTORY = WEB / "inventory"
INDEX_HTML = WEB / "index.html"
OUTPUT = ROOT / "output"

# Graded parquets produced by monitoring/grade.py (module-grading).
GRADED_PARQUET = DATA / "graded.parquet"
GRADED_V100_PARQUET = DATA / "graded_v1.0.0.parquet"

# Checkout of https://gitlab.cern.ch/atlas-itk/pixel/module/module-grading
MODULE_GRADING = Path(os.environ.get("MODULE_GRADING_DIR", ROOT.parent / "module-grading"))

for _d in (PLOTS, INVENTORY, OUTPUT):
    _d.mkdir(parents=True, exist_ok=True)


def study_output(script_file: str) -> Path:
    """Output directory for a study script: output/<name of the script's folder>/.

    Usage at the top of studies/<study>/foo.py:  OUTPUT = study_output(__file__)
    """
    d = OUTPUT / Path(script_file).resolve().parent.name
    d.mkdir(parents=True, exist_ok=True)
    return d
