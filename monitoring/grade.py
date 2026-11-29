#!/usr/bin/env python3
"""Grade all modules with module-grading and write the graded parquet to data/.

Runs module-grading's run_grading() on data/df_pixel_modules_expanded_with_qc.parquet,
with the same settings as module-grading/run.py (failure analysis on, analysis_columns.json).

    python3 monitoring/grade.py                 # working tree of ../module-grading -> data/graded.parquet
    python3 monitoring/grade.py --ref v1.0.0    # a tag/commit of module-grading   -> data/graded_v1.0.0.parquet

--ref grades with the code AND config (examples/grading_rules.json, criteria/) from that git
ref, extracted to a temporary directory, so the result does not depend on what is checked out.
The module-grading checkout defaults to ../module-grading (override: --module-grading or
$MODULE_GRADING_DIR).
"""

import argparse
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

from itkprod.paths import DATA, MODULE_GRADING

INPUT = DATA / "df_pixel_modules_expanded_with_qc.parquet"

# Runs inside the module-grading tree (cwd), so relative config defaults resolve there.
RUNNER = """
import sys
sys.path.insert(0, "src")
from module_grading.grading.run_grading import run_grading
run_grading(
    parquet_path=sys.argv[1],
    grading_rules_path="examples/grading_rules.json",
    criteria_dir="examples/criteria/",
    output_path=sys.argv[2],
    include_failure_analysis=True,
    analysis_config_path="examples/analysis_columns.json",
)
"""


def grade(tree: Path, output: Path) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output.with_suffix(".parquet.tmp")
    print(f"Grading {INPUT.name} with {tree} -> {output}", flush=True)
    subprocess.run([sys.executable, "-c", RUNNER, str(INPUT), str(tmp_out)], cwd=tree, check=True)
    tmp_out.replace(output)  # only replace the old file once grading succeeded


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module-grading", type=Path, default=MODULE_GRADING, help="module-grading checkout")
    ap.add_argument("--ref", default=None, help="git tag/commit to grade with (default: working tree)")
    ap.add_argument("-o", "--output", type=Path, default=None,
                    help="output parquet (default: data/graded.parquet, or data/graded_<ref>.parquet with --ref)")
    args = ap.parse_args()

    if not INPUT.exists():
        sys.exit(f"Missing {INPUT} - run `make data` first.")
    mg = args.module_grading.resolve()
    if not (mg / "src" / "module_grading").is_dir():
        sys.exit(f"module-grading checkout not found at {mg} (set --module-grading or $MODULE_GRADING_DIR)")

    if args.ref is None:
        grade(mg, args.output or DATA / "graded.parquet")
        return

    output = args.output or DATA / f"graded_{args.ref}.parquet"
    with tempfile.TemporaryDirectory(prefix="module-grading-") as tmp:
        archive = Path(tmp) / "src.tar"
        subprocess.run(["git", "-C", str(mg), "archive", "--format=tar", "-o", str(archive), args.ref], check=True)
        tree = Path(tmp) / "tree"
        with tarfile.open(archive) as tf:
            tf.extractall(tree, filter="data")
        # _version.py is generated at install time (hatch-vcs), so it is not in git.
        version_file = tree / "src" / "module_grading" / "_version.py"
        if not version_file.exists():
            version_file.write_text(f'version = "{args.ref}"\n')
        grade(tree, output)


if __name__ == "__main__":
    main()
