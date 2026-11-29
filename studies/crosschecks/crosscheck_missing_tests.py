"""Analyze quad modules with missing FINAL_COLD or FINAL_WARM E_SUMMARY tests.

Reports which tests are missing and the module's current location and institution.
"""

from __future__ import annotations

import pandas as pd

from itkprod.grading import COLD_ESUMMARY_COLS, PARQUET

WARM_ESUMMARY_COLS = [
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.ADC_CALIBRATION.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.ANALOG_READBACK.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.DATA_TRANSMISSION.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.INJECTION_CAPACITANCE.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.LP_MODE.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.MIN_HEALTH_TEST.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.PIXEL_FAILURE_ANALYSIS.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.SLDO.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.TUNING_TUNED.data_available",
    "GRADING.MODULE/FINAL_WARM.E_SUMMARY.VCAL_CALIBRATION.data_available",
]


def _short(col: str) -> str:
    return col.split("E_SUMMARY.")[1].replace(".data_available", "")


def _missing_summary(df_stage: pd.DataFrame, cols: list[str], stage_label: str) -> None:
    """Print missing-test summary for modules that have at least 1 test in cols."""
    has_any = df_stage[cols].max(axis=1) == 1
    ddf = df_stage[has_any].copy()
    print(f"\nQuad modules with at least 1 {stage_label} E_SUMMARY test: {len(ddf)}")

    rows = []
    for _, row in ddf.iterrows():
        missing = [_short(c) for c in cols if row[c] == 0]
        rows.append(
            {
                "serial_number": row.get("MODULE.serialNumber", ""),
                "module_type": row.get("GRADING.MODULE.module_type", ""),
                "cluster": row.get("MODULE.cluster_code", ""),
                "institution_code": row.get("MODULE.institution_code", ""),
                "current_location": row.get("MODULE.currentLocation_code", ""),
                "n_missing": len(missing),
                "missing_tests": ", ".join(missing) if missing else "-",
            }
        )

    result = pd.DataFrame(rows).sort_values(
        ["cluster", "institution_code", "n_missing"],
        ascending=[True, True, False],
    )

    print(f"\n=== {stage_label}: missing tests by assembly cluster ===")
    cluster_summary = (
        result.groupby(["cluster", "institution_code"])
        .agg(
            modules=("serial_number", "count"),
            fully_complete=("n_missing", lambda x: (x == 0).sum()),
            has_missing=("n_missing", lambda x: (x > 0).sum()),
        )
        .sort_values(["cluster", "modules"], ascending=[True, False])
    )
    print(cluster_summary.to_string())

    print(f"\n=== {stage_label}: modules missing each E_SUMMARY test ===")
    for c in cols:
        n = (ddf[c] == 0).sum()
        print(f"  {_short(c)}: {n} missing ({100 * n / len(ddf):.1f}%)")

    incomplete = result[result["n_missing"] > 0].reset_index(drop=True)
    print(f"\n=== {stage_label}: per-module detail — {len(incomplete)} modules with at least 1 missing test ===")
    print(
        incomplete[["serial_number", "module_type", "cluster", "institution_code", "current_location", "n_missing", "missing_tests"]]
        .to_string(index=False)
    )


def main() -> None:
    df = pd.read_parquet(PARQUET)

    quads = df[df["GRADING.MODULE.module_type"].str.contains("quad", na=False)].copy()
    print(f"Total quad modules: {len(quads)}")

    _missing_summary(quads, COLD_ESUMMARY_COLS, "FINAL_COLD")

    # Only modules that have reached or passed FINAL_WARM (stage order >= 14)
    quads_post_warm = quads[quads["MODULE.currentStage_order"] >= 14]
    print(f"\nQuad modules that have passed through FINAL_WARM: {len(quads_post_warm)}")
    _missing_summary(quads_post_warm, WARM_ESUMMARY_COLS, "FINAL_WARM")


if __name__ == "__main__":
    main()
