"""Print number of quad modules in each pipeline stage."""

from __future__ import annotations

import pandas as pd

from itkprod.grading import COLD_ESUMMARY_COLS, PARQUET


def main() -> None:
    df = pd.read_parquet(PARQUET)
    is_quad = df["GRADING.MODULE.module_type"].str.contains("quad", na=False)
    quads = df[is_quad].copy()

    present_cols = [c for c in COLD_ESUMMARY_COLS if c in quads.columns]
    quads["_has_fc_esummary"] = quads[present_cols].max(axis=1) == 1

    counts = quads["MODULE.currentStage_code"].value_counts(dropna=False).sort_values(ascending=False)
    total = len(quads)

    print(f"Quad modules by stage  (total: {total})\n")
    print(f"  {'Stage':<45} {'N':>5}  {'%':>6}  {'FC E_SUMMARY':>14}")
    print(f"  {'-'*45} {'-----'}  {'------'}  {'----------':>14}")
    for stage, n in counts.items():
        grp = quads[quads["MODULE.currentStage_code"] == stage]
        n_es = grp["_has_fc_esummary"].sum()
        es_str = f"{n_es}/{n} ({100*n_es/n:.0f}%)"
        print(f"  {str(stage):<45} {n:>5}  {100*n/total:>5.1f}%  {es_str:>14}")


if __name__ == "__main__":
    main()
