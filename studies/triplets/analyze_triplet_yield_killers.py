"""Top-5 yield killers per L0 triplet flavor.

Triplet flavor is encoded in serial number characters 6-7:
  04 → assembled by PIXEL_MODULE_NORWAY
  54 → assembled by PIXEL_MODULE_ITALY
  S4 → assembled by PIXEL_MODULE_SPAIN

Denominator: triplet modules at or past the FINAL_COLD pipeline stage, or in
UNHAPPY/GRAVEYARD. Modules currently at QC_CROSSCHECK are excluded even if
FINAL_COLD data exists from an earlier pass, since QC_CROSSCHECK means the
module has been sent back for retesting and isn't done yet.

Numerator: GRADING.GRADE.loadable (passes any loadable grading profile).
Missing-data failures from UNHAPPY/GRAVEYARD modules are excluded.
"""

from __future__ import annotations

import json
from collections import defaultdict

from itkprod.grading import (
    FAILURE_TYPE_CATEGORIES,
    FAILURE_TYPE_LABELS,
    PARQUET,
    UG_STAGES,
    YELLOW_GRADE_COL,
    classify_failure_type,
    format_failure_label,
    load_triplets,
    merge_failure_blobs,
)

# SN chars 6-7 → human-readable flavor label
FLAVOR_MAP = {
    "04": "Norway (04)",
    "54": "Italy (54)",
    "S4": "Spain (S4)",
}


def _flavor(sn: str) -> str:
    code = sn[6:8] if len(sn) > 7 else "?"
    return FLAVOR_MAP.get(code, f"Unknown ({code})")



def main() -> None:
    triplets, _ = load_triplets(PARQUET)
    triplets["_flavor"] = triplets["MODULE.serialNumber"].apply(_flavor)

    print(f"Denominator: {len(triplets)} triplet modules")
    print()

    flavors = sorted(triplets["_flavor"].dropna().unique())

    hits: dict[str, dict[str, set]] = {f: defaultdict(set) for f in flavors}
    totals: dict[str, int] = {}

    for flavor in flavors:
        grp = triplets[triplets["_flavor"] == flavor]
        totals[flavor] = len(grp)

        failed = grp[grp[YELLOW_GRADE_COL] == 0]
        for _, row in failed.iterrows():
            sn = row.get("MODULE.serialNumber", "")
            row_is_ug = row.get("MODULE.currentStage_code") in UG_STAGES
            failure_json = merge_failure_blobs(
                row.get("GRADING.FAILURE.electrical.green_electrical"),
                row.get("GRADING.FAILURE.non_electrical.green_nonelectrical"),
            )
            if not failure_json:
                hits[flavor]["Incomplete testing"].add(sn)
                continue
            try:
                failures = json.loads(failure_json)
            except (TypeError, json.JSONDecodeError):
                continue
            for key, details in failures.items():
                if row_is_ug and details.get("reason") == "data_unavailable":
                    continue
                hits[flavor][format_failure_label(key, details)].add(sn)

    for flavor in flavors:
        n_total = totals[flavor]
        grp = triplets[triplets["_flavor"] == flavor]
        n_pass = int((grp[YELLOW_GRADE_COL] == 1).sum())
        n_failed = n_total - n_pass
        yield_pct = 100 * n_pass / n_total if n_total else 0

        print(f"{'=' * 60}")
        print(f"Flavor: {flavor}")
        print(f"  Total: {n_total}  Pass (yellow): {n_pass}  Fail: {n_failed}  Yield: {yield_pct:.1f}%")
        print(f"  {'Rank':<5} {'Modules affected':>17}  Failure reason")
        print(f"  {'-'*4} {'-'*17}  {'-'*40}")

        ranked = sorted(hits[flavor].items(), key=lambda kv: len(kv[1]), reverse=True)
        for rank, (label, sns) in enumerate(ranked[:5], 1):
            n = len(sns)
            pct = 100 * n / n_total
            print(f"  {rank:<5} {n:>8} ({pct:>4.1f}%)   {label}")

        # Elec / non-elec breakdown of all yellow-failing modules
        failed = grp[grp[YELLOW_GRADE_COL] == 0]
        type_counts: dict[str, int] = {k: 0 for k in FAILURE_TYPE_CATEGORIES}
        for _, frow in failed.iterrows():
            failure_json = merge_failure_blobs(
                frow.get("GRADING.FAILURE.electrical.green_electrical"),
                frow.get("GRADING.FAILURE.non_electrical.green_nonelectrical"),
            )
            t = classify_failure_type(failure_json)
            if t in type_counts:
                type_counts[t] += 1
        parts = [
            f"{FAILURE_TYPE_LABELS[k]}: {type_counts[k]} ({100 * type_counts[k] / n_total:.1f}%)"
            for k in FAILURE_TYPE_CATEGORIES
            if type_counts[k]
        ]
        if parts:
            print(f"  Failure type: " + "  |  ".join(parts))
        print()


if __name__ == "__main__":
    main()
