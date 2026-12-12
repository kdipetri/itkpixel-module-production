"""Data loading and selections for the Final Warm study (final_warm_case.py).

Base selection S0 ("production quads"), used by every argument unless stated:
  - graded by module-grading, which keeps only MODULE.isProduction_all (drops the ~270 quads flagged
    pre-production, incl. IS_PREPRODUCTION_MODULE);
  - module type quad (GRADING.MODULE.module_type);
  - BM batch not in metadata/excluded_bm_batches.json (pre-production batches);
  - not MODULE/NOTCONSIDEREDINYIELDS.
  This is `itkprod.grading.load_quads()[1]` (all stages, stuck included). Each argument then adds only the
  cut it needs (tested at both stages, same software versions, ...); those cuts are listed in SELECTIONS
  and printed in the note.

Test results come from the raw export (data/df_pixel_modules_expanded_with_qc.parquet), read only for
the S0 serials and only for the columns below; pass / fail at a stage from the grading failure blob.
"""
from __future__ import annotations

import json
import re

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from itkprod.grading import PARQUET as GRADED, STUCK_COL, load_quads
from itkprod.paths import DATA

RAW = DATA / "df_pixel_modules_expanded_with_qc.parquet"
BLOB = "GRADING.FAILURE.electrical.yellow_electrical_and_modules_with_cc"   # loosest electrical path
IW, PPW, UNM, TC, FW, FC = ("MODULE/INITIAL_WARM", "MODULE/POST_PARYLENE_WARM", "MODULE/PARYLENE_UNMASKING",
                            "MODULE/THERMAL_CYCLES", "MODULE/FINAL_WARM", "MODULE/FINAL_COLD")
LOAD_STAGES = ["OB_LOADED_MODULE_CELL/FINAL_WARM", "OB_LOADED_MODULE_CELL/RECEPTION",
               "OB_LOADED_MODULE_CELL/FINAL_COLD"]
IV_STAGES = [IW, PPW, UNM, TC, FW, FC]
# every module-site stage with an IV_MEASURE record in the export (for the IVs-per-module count)
ALL_IV_STAGES = ["MODULE/" + s for s in ["WIREBONDING", "WIREBOND_PROTECTION", "INITIAL_WARM", "INITIAL_COLD",
                                         "PARYLENE_MASKING", "PARYLENE_UNMASKING", "POST_PARYLENE_WARM",
                                         "POST_PARYLENE_COLD", "THERMAL_CYCLES", "FINAL_WARM", "FINAL_COLD",
                                         "LONG_TERM_STABILITY_TEST", "QC_CROSSCHECK"]]
CHIPS = "1234"
CORE_COLUMN = 3072          # pixels per core column
FW_TESTS = ["IV_MEASURE", "ADC_CALIBRATION", "ANALOG_READBACK", "SLDO", "VCAL_CALIBRATION",
            "INJECTION_CAPACITANCE", "LP_MODE", "DATA_TRANSMISSION", "MIN_HEALTH_TEST", "TUNING",
            "PIXEL_FAILURE_ANALYSIS"]
# chip-level E_SUMMARY fields used for the tune / pixel comparisons
CHIP_FIELDS = ["MIN_HEALTH_THRESHOLD_MEAN", "MIN_HEALTH_THRESHOLD_SIGMA", "MIN_HEALTH_NOISE_MEAN",
               "MIN_HEALTH_TEST_YARR_VERSION", "MIN_HEALTH_TEST_MEASUREMENT_DATE",
               "TUNING_TUNED_THRESHOLD_MEAN", "TUNING_TUNED_THRESHOLD_SIGMA", "TUNING_TUNED_NOISE_MEAN",
               "TUNING_YARR_VERSION", "PIXEL_FAILURE_FAILING_PIXELS", "PIXEL_FAILURE_TUNING_BAD",
               "PIXEL_FAILURE_ANALYSIS_YARR_VERSION", "PIXEL_FAILURE_ANALYSIS_ANALYSIS_VERSION",
               "PIXEL_FAILURE_ANALYSIS_MEASUREMENT_DATE", "PIXEL_FAILURE_COLUMN_DISABLED"]
IV_FIELDS = ["passed_QC2p10p5", "LEAK_PER_AREA", "BREAKDOWN_VOLTAGE", "MEASUREMENT_DATE", "TEMP",
             "institution_code", "IV_ARRAY_time"]


def norm_version(v) -> str | None:
    """git-describe YARR version 'v1.5.5-12-gabcdef0-dirty' -> 'v1.5.5-12-gabcdef0'; None if absent."""
    m = re.match(r"(v[\d.]+)(?:-(\d+)-g([0-9a-f]{7}))?", str(v).strip())
    return None if not m else m.group(1) + (f"-{m.group(2)}-{m.group(3)}" if m.group(2) else "")


def es(stage: str, field: str) -> str:
    return f"MODULE.{stage}.E_SUMMARY.{field}"


def ivc(stage: str, field: str) -> str:
    return f"MODULE.{stage}.IV_MEASURE.{field}"


def _ts(s: pd.Series) -> pd.Series:
    return pd.to_datetime(s, utc=True, errors="coerce", format="ISO8601")


# ── failure blob ──────────────────────────────────────────────────────────────
def stage_cuts(blob, stage: str) -> dict:
    """{cut: entry} of out-of-range cuts at `stage`. Missing data is ignored (it is a separate grading
    outcome, see note C3), and IV codes 0 / 2 are 'no test', not a failure."""
    out = {}
    if not isinstance(blob, str) or len(blob) < 3:
        return out
    for k, d in json.loads(blob).items():
        if d.get("stage") != stage or d.get("reason") == "data_unavailable":
            continue
        if "IV_MEASURE.passed" in k and d.get("actual") in (0, 2):
            continue
        cut = k.split(".E_SUMMARY.")[-1] if ".E_SUMMARY." in k else k.split("/", 1)[-1].split(".", 1)[-1]
        out[cut] = d
    return out


def missing_at(blob, stage: str) -> bool:
    """True if the grading records missing data (data_unavailable) at `stage`."""
    if not isinstance(blob, str) or len(blob) < 3:
        return False
    return any(d.get("stage") == stage and d.get("reason") == "data_unavailable" for d in json.loads(blob).values())


FAMILY = {"ANALOG_READBACK": "Analog readback", "PIXEL_FAILURE_ANALYSIS": "Pixel failure analysis",
          "MIN_HEALTH_TEST": "Minimum health", "TUNING_TUNED": "Tuning", "TUNING": "Tuning",
          "ADC_CALIBRATION": "ADC calibration", "VCAL_CALIBRATION": "VCAL calibration",
          "DATA_TRANSMISSION": "Data transmission", "SLDO": "SLDO", "LP_MODE": "LP mode",
          "INJECTION_CAPACITANCE": "Injection capacitance"}


def family(cut: str) -> str:
    """Test family of a cut name from stage_cuts."""
    if cut.startswith("IV_MEASURE"):
        return "IV"
    if "DISABLED_COLUMNS" in cut:
        return "Disabled core columns"
    if cut.startswith("MODULE_BAD_PIXEL") or cut.startswith("MODULE_"):
        return "Module bad pixels"
    return FAMILY.get(cut.split(".")[0], cut.split(".")[0])


# ── loading ───────────────────────────────────────────────────────────────────
def raw_columns() -> list[str]:
    cols = ["MODULE.serialNumber", "MODULE.institution_code", "MODULE.currentStage_code", "MODULE.stages",
            "MODULE.cts", "MODULE.hasParent_OB_LOADED_MODULE_CELL",
            "MODULE.MODULE/THERMAL_CYCLES.THERMAL_CYCLING.MEASUREMENT_DATE"]
    for st in [IW, PPW, FW, FC] + LOAD_STAGES:
        cols += [es(st, x) for x in ["date", "institution_code", "ANALYSIS_VERSION", "MODULE_SLDO",
                                     "MODULE_MIN_HEALTH_TEST", "MODULE_TUNING", "MODULE_LP_MODE",
                                     "MODULE_DISABLED_COLUMNS_NUMBER", "MODULE_BAD_PIXEL_NUMBER"]]
        cols += [es(st, f"{f}_{c}") for f in CHIP_FIELDS for c in CHIPS]
        cols += [es(st, f"{t}_MEASUREMENT_{x}_1") for t in FW_TESTS for x in ("DURATION", "DATE")]
    for st in IV_STAGES + LOAD_STAGES:
        cols += [ivc(st, f) for f in IV_FIELDS]
    cols += [ivc(FW, "MEASUREMENT_DURATION")]
    cols += [ivc(st, "passed_QC2p10p5") for st in ALL_IV_STAGES]
    return cols


def load(extra_raw: list[str] | None = None) -> dict:
    """Return dict with
    q      : S0 frame (one row per quad, index serial), graded columns + raw columns
    denom  : bool Series, S0 module is in the yield denominator (at Final Cold+, Unhappy / Graveyard, or stuck)
    raw_n  : number of quads in the export (for the selection table)
    """
    denom_df, allq = load_quads()
    sns = list(allq["MODULE.serialNumber"])
    graded_extra = [BLOB, f"{es(FW, 'GRADING.MODULE_DISABLED_COLUMNS_NUMBER')}",
                    f"{es(FC, 'GRADING.MODULE_DISABLED_COLUMNS_NUMBER')}"]
    gsch = set(pq.read_schema(GRADED).names)
    g = pd.read_parquet(GRADED, columns=["MODULE.serialNumber"] + [c for c in graded_extra if c in gsch])
    g = g.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    sch = set(pq.read_schema(RAW).names)
    cols = list(dict.fromkeys(c for c in raw_columns() + (extra_raw or []) if c in sch))
    raw = pq.read_table(RAW, columns=cols, filters=[("MODULE.serialNumber", "in", sns)]).to_pandas()
    raw = raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    keep = ["MODULE.serialNumber", "BARE_MODULE_0.batch_number", STUCK_COL, "MODULE.currentStage_code"]
    q = allq[keep].drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    q = q.rename(columns={"MODULE.currentStage_code": "stage_now"})     # normalized (LOADED etc.)
    q = q.join(g).join(raw.drop(columns=["MODULE.currentStage_code"]))
    q["batch"] = q["BARE_MODULE_0.batch_number"]
    exp = pq.read_table(RAW, columns=["MODULE.serialNumber", "MODULE.isProduction_all"]).to_pandas()
    exp = exp.drop_duplicates("MODULE.serialNumber")
    counts = {"export modules": len(exp),
              "export production (isProduction_all)": int(exp["MODULE.isProduction_all"].fillna(False).sum()),
              "graded quads, excl. pre-production BM batches (S0)": len(q)}
    return {"q": q, "denom": pd.Series(q.index.isin(set(denom_df["MODULE.serialNumber"])), index=q.index),
            "counts": counts, "raw_cols": set(cols), "loading": load_loading()}


def load_loading() -> pd.DataFrame:
    """All export quads with a loading-site test record (OB_LOADED_MODULE_CELL stages, not HR), with the
    module-site FW / FC and loading-stage chip fields. Not restricted to S0: every loading-site *warm* record
    in the export is on a pre-production module (isProduction_all False), so section 7 needs them;
    `production` marks the S0-type modules."""
    sch = set(pq.read_schema(RAW).names)
    probe = ["MODULE.serialNumber", "MODULE.isProduction_all"] + [es(st, x) for st in LOAD_STAGES
                                                                  for x in ("date", "institution_code")]
    d = pq.read_table(RAW, columns=[c for c in probe if c in sch]).to_pandas().drop_duplicates("MODULE.serialNumber")
    has = np.zeros(len(d), bool)
    for st in LOAD_STAGES:
        has |= (d[es(st, "date")].notna() & (d[es(st, "institution_code")] != "HR")).values
    sns = list(d.loc[has, "MODULE.serialNumber"])
    cols = ["MODULE.serialNumber", "MODULE.isProduction_all"]
    for st in [FW, FC] + LOAD_STAGES:
        cols += [es(st, "date"), es(st, "institution_code")] + [es(st, f"{f}_{c}") for f in CHIP_FIELDS for c in CHIPS]
        cols += [es(st, f"MODULE_{t}") for t in FW_TESTS[1:]] + [ivc(st, "date")]
    x = pq.read_table(RAW, columns=[c for c in dict.fromkeys(cols) if c in sch],
                      filters=[("MODULE.serialNumber", "in", sns)]).to_pandas()
    x = x.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    x["production"] = x["MODULE.isProduction_all"].fillna(False).astype(bool)
    return x


def chip_frame(q: pd.DataFrame, stage: str, fields=CHIP_FIELDS) -> pd.DataFrame:
    """One row per (serial, chip) at `stage`: the chip-level fields (versions normalized, numbers numeric)
    plus the stage's institution and date."""
    parts = []
    for c in CHIPS:
        d = pd.DataFrame(index=q.index)
        for f in fields:
            col = es(stage, f"{f}_{c}")
            d[f] = q[col] if col in q else np.nan
        d["inst"] = q.get(es(stage, "institution_code"))
        d["date"] = _ts(q[es(stage, "date")]) if es(stage, "date") in q else pd.NaT
        d["chip"] = c
        parts.append(d)
    d = pd.concat(parts).reset_index().set_index(["MODULE.serialNumber", "chip"])
    for f in fields:
        if f.endswith("_VERSION") and "ANALYSIS_VERSION" not in f:
            d[f] = d[f].map(norm_version)
        elif f.endswith(("DATE",)) or "ANALYSIS_VERSION" in f:
            d[f] = d[f].astype(str).where(d[f].notna())
        else:
            d[f] = pd.to_numeric(d[f], errors="coerce")
    return d


def iv_code(q: pd.DataFrame, stage: str) -> pd.Series:
    """'pass' / 'fail' / NaN (no real IV test) from IV_MEASURE.passed_QC2p10p5 (1 / 15; 0, 2 = no test)."""
    col = ivc(stage, "passed_QC2p10p5")
    if col not in q:
        return pd.Series(np.nan, index=q.index, dtype=object)
    return pd.to_numeric(q[col], errors="coerce").map({1: "pass", 15: "fail"})


def iv_num(q: pd.DataFrame, stage: str, field: str) -> pd.Series:
    col = ivc(stage, field)
    if col not in q:
        return pd.Series(np.nan, index=q.index)
    return pd.to_numeric(q[col], errors="coerce").replace(-999, np.nan)


def iv_time(q: pd.DataFrame, stage: str) -> pd.Series:
    col = ivc(stage, "MEASUREMENT_DATE")
    return _ts(q[col]) if col in q else pd.Series(pd.NaT, index=q.index)


def iv_sweep_minutes(q: pd.DataFrame, stage: str) -> pd.Series:
    """Duration of the IV sweep (first to last point of IV_ARRAY_time), minutes."""
    def span(x):
        try:
            a = np.asarray(x, dtype=float)
            return (np.nanmax(a) - np.nanmin(a)) / 60 if a.size > 1 else np.nan
        except (TypeError, ValueError):
            return np.nan
    col = ivc(stage, "IV_ARRAY_time")
    return q[col].apply(span) if col in q else pd.Series(np.nan, index=q.index)


def stage_signoff(stages, code: str, first=True):
    x = [s["dateTime"] for s in (stages if stages is not None and not isinstance(stages, float) else [])
         if s.get("code") == code]
    if not x:
        return pd.NaT
    return pd.Timestamp(min(x) if first else max(x))


def same_versions(q: pd.DataFrame, a: str, b: str) -> pd.Series:
    """Module tested with the same software at stages a and b: pixel failure analysis + tuning YARR versions
    (normalized) and the E_SUMMARY + pixel failure analysis analysis versions equal."""
    def v(st, f):
        return q[es(st, f)].map(norm_version) if es(st, f) in q else pd.Series(None, index=q.index)
    def s(st, f):
        return q[es(st, f)].astype(str) if es(st, f) in q else pd.Series("nan", index=q.index)
    pfa_a, pfa_b = v(a, "PIXEL_FAILURE_ANALYSIS_YARR_VERSION_1"), v(b, "PIXEL_FAILURE_ANALYSIS_YARR_VERSION_1")
    return (pfa_a.notna() & (pfa_a == pfa_b)
            & (v(a, "TUNING_YARR_VERSION_1") == v(b, "TUNING_YARR_VERSION_1"))
            & (s(a, "ANALYSIS_VERSION") == s(b, "ANALYSIS_VERSION"))
            & (s(a, "PIXEL_FAILURE_ANALYSIS_ANALYSIS_VERSION_1") == s(b, "PIXEL_FAILURE_ANALYSIS_ANALYSIS_VERSION_1")))
