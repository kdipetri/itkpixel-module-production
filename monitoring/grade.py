#!/usr/bin/env python3
"""Grade all modules with module-grading and write the graded parquet to data/.

Runs module-grading's run_grading() on data/df_pixel_modules_expanded_with_qc.parquet,
with the same settings as module-grading/run.py (failure analysis on, analysis_columns.json).

    python3 monitoring/grade.py                 # working tree of ../module-grading -> data/graded.parquet
    python3 monitoring/grade.py --ref v1.0.0    # a tag/commit of module-grading   -> data/graded_v1.0.0.parquet
    python3 monitoring/grade.py --input X.parquet -o Y.parquet   # another export (e.g. a what-if copy)

--ref grades with the code AND config (examples/grading_rules.json, criteria/) from that git
ref, extracted to a temporary directory, so the result does not depend on what is checked out.
The module-grading checkout defaults to ../module-grading (override: --module-grading or
$MODULE_GRADING_DIR).

Speed: the export has ~45k columns, but grading reads only a few hundred. Loading all of them
makes module-grading hold several ~4 GB copies of the table, which swaps on an 8 GB machine.
So by default grading runs on a pruned copy of the export (the columns of every test type /
stage named in the criteria files, plus all top-level component fields), and the GRADING
output is then attached to the full export with pyarrow. The result has the same rows and
columns as grading the full export. --full grades the full export directly (slow; for checks).
"""

import argparse
import collections
import json
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path

import pyarrow as pa
import pyarrow.parquet as pq

from itkprod.paths import DATA, MODULE_GRADING

INPUT = DATA / "df_pixel_modules_expanded_with_qc.parquet"
SERIAL = "MODULE.serialNumber"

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

# Derived columns compare a stage with its warm/cold partner (e.g. Final Warm vs Initial Cold
# via the alternative stage), so a stage named in the criteria brings its partners along.
STAGE_PARTNERS = {
    "MODULE/INITIAL_WARM": ["MODULE/INITIAL_COLD"],
    "MODULE/INITIAL_COLD": ["MODULE/INITIAL_WARM"],
    "MODULE/FINAL_WARM": ["MODULE/FINAL_COLD", "MODULE/INITIAL_WARM", "MODULE/INITIAL_COLD"],
    "MODULE/FINAL_COLD": ["MODULE/FINAL_WARM", "MODULE/INITIAL_WARM", "MODULE/INITIAL_COLD"],
}


def _as_list(x):
    return [x] if isinstance(x, str) else list(x)


def grading_columns(tree: Path, names: list[str]) -> list[str]:
    """Input columns grading can read, from the criteria / analysis config in `tree`.

    Columns are <COMPONENT>.<STAGE>.<TEST>.<FIELD>. Keeps every column of each test type a
    criteria file names, at the stages it names (secondary criteria inherit STAGE from their
    master; ALTERNATIVE_STAGE and warm/cold partner stages included; no STAGE anywhere = any
    stage), plus every top-level component field (<COMPONENT>.<FIELD>: flags, stages, cts, ...).
    """
    ex = tree / "examples"
    rules = json.loads((ex / "grading_rules.json").read_text())["rules"]
    crit = {r["criteria"]: json.loads((ex / r["criteria"]).read_text()) for r in rules}
    master = {r["bitmap"]: crit[r["criteria"]] for r in rules if r.get("is_master")}

    stages_of = collections.defaultdict(set)
    any_stage = set()
    for r in rules:
        for key, spec in crit[r["criteria"]].items():
            if key.startswith("FORBIDDEN") or not isinstance(spec, dict):
                continue
            test = key.split(".")[0]
            src = spec if "STAGE" in spec else master[r["bitmap"]].get(key, {})
            if "STAGE" not in src:
                any_stage.add(test)
                continue
            stages = _as_list(src["STAGE"])
            for alt in src.get("ALTERNATIVE_STAGE", {}).values():
                stages += _as_list(alt)
            stages_of[test].update(stages)

    analysis = json.loads((ex / "analysis_columns.json").read_text()).get("derived_columns", [])
    extra = {d["args"]["stage"] for d in analysis if "stage" in d.get("args", {})}
    stages_of["E_SUMMARY"].update(extra)
    for test, stages in stages_of.items():
        stages.update(p for s in list(stages) for p in STAGE_PARTNERS.get(s, []))

    def keep(name: str) -> bool:
        parts = name.split(".")
        if len(parts) <= 2:
            return True
        stage, test = parts[1], parts[2]
        return test in any_stage or stage in stages_of.get(test, ())

    return [n for n in names if keep(n)]


def attach_to_full(graded_path: Path, full_path: Path, output: Path) -> None:
    """Write `output`: every column of the (pruned-input) graded file, plus the remaining raw
    columns of the full export for the same rows, in the export's column order."""
    graded = pq.read_table(graded_path)
    full = pq.read_table(full_path)
    row_of = {sn: i for i, sn in enumerate(full.column(SERIAL).to_pylist())}
    take = pa.array([row_of[sn] for sn in graded.column(SERIAL).to_pylist()], type=pa.int64())

    have = set(graded.column_names)
    names, cols = [], []
    for name in full.column_names:  # export order; graded version wins (derived/overwritten columns)
        names.append(name)
        cols.append(graded.column(name) if name in have else full.column(name).take(take))
    seen = set(full.column_names)
    for name in graded.column_names:  # GRADING.* and other new columns
        if name not in seen:
            names.append(name)
            cols.append(graded.column(name))
    del full
    out = pa.Table.from_arrays(cols, names=names).replace_schema_metadata(graded.schema.metadata)
    pq.write_table(out, output)


def grade(tree: Path, output: Path, full: bool = False, input_path: Path = INPUT) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    tmp_out = output.with_suffix(".parquet.tmp")
    t0 = time.time()
    if full:
        print(f"Grading {input_path.name} (all columns) with {tree} -> {output}", flush=True)
        subprocess.run([sys.executable, "-c", RUNNER, str(input_path), str(tmp_out)], cwd=tree, check=True)
    else:
        schema = pq.read_schema(input_path)
        cols = grading_columns(tree, schema.names)
        print(f"Grading {input_path.name} with {tree} -> {output}\n"
              f"  pruned input: {len(cols):,} of {len(schema.names):,} columns", flush=True)
        with tempfile.TemporaryDirectory(prefix="grade-", dir=output.parent) as tmp:
            pruned, graded = Path(tmp) / "input.parquet", Path(tmp) / "graded.parquet"
            pq.write_table(pq.read_table(input_path, columns=cols), pruned)  # keeps the export's metadata
            subprocess.run([sys.executable, "-c", RUNNER, str(pruned), str(graded)], cwd=tree, check=True)
            print(f"  graded in {time.time() - t0:.0f} s; attaching to the full export ...", flush=True)
            attach_to_full(graded, input_path, tmp_out)
    tmp_out.replace(output)  # only replace the old file once grading succeeded
    print(f"  done in {time.time() - t0:.0f} s: {output}", flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--module-grading", type=Path, default=MODULE_GRADING, help="module-grading checkout")
    ap.add_argument("--ref", default=None, help="git tag/commit to grade with (default: working tree)")
    ap.add_argument("-o", "--output", type=Path, default=None,
                    help="output parquet (default: data/graded.parquet, or data/graded_<ref>.parquet with --ref)")
    ap.add_argument("--full", action="store_true", help="grade the full export (no column pruning; slow)")
    ap.add_argument("--input", type=Path, default=INPUT, help=f"export to grade (default: {INPUT})")
    args = ap.parse_args()

    if not args.input.exists():
        sys.exit(f"Missing {args.input} - run `make data` first.")
    mg = args.module_grading.resolve()
    if not (mg / "src" / "module_grading").is_dir():
        sys.exit(f"module-grading checkout not found at {mg} (set --module-grading or $MODULE_GRADING_DIR)")

    if args.ref is None:
        grade(mg, args.output or DATA / "graded.parquet", full=args.full, input_path=args.input)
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
        grade(tree, output, full=args.full, input_path=args.input)


if __name__ == "__main__":
    main()
