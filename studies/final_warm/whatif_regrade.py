#!/usr/bin/env python3
"""What-if regrade: how yields change if Final Warm (FW) is dropped.

    PYTHONPATH=src python3 studies/final_warm/whatif_regrade.py            # prepare + grade (~8 min / scenario) + compare
    PYTHONPATH=src python3 studies/final_warm/whatif_regrade.py --compare  # compare only (reuse graded what-if files)

Scenarios (same export, same module-grading working tree as data/graded.parquet = baseline):
  A  FC only: every MODULE.MODULE/FINAL_WARM.* test column null (the FW IV included). Criteria: FINAL_WARM removed
     from every STAGE list, the IV criterion included (FC is the only electrical gate; no warm IV is graded), LP mode
     (FW only today) graded at IW.
  B  IW in place of FW: data as A; every FW criterion graded explicitly at IW instead (LP mode and the IV included:
     the IV is graded on the IW IV and FC).
In both, IW IV records that are not real tests (codes 0 / 2) are nulled, so a missing IW IV is missing data rather than
an IV failure.
Both scenarios include the proposed cold-leakage cut: an FC IV with raw (cold, not normalised) leakage per area above
FC_COLD_LEAK_CUT = 0.2 uA/cm2 (mqat QC2p10p5.LEAK_PER_AREA, at Vop) is graded as an IV failure (its passed_QC2p10p5
code is set to 15 in the input). The module-grading IV criterion is one pass-code cut for FW and FC together, so a
stage-specific leakage cut is applied in the data instead.
Comparison sample: every chip at SLDO nominal input current 6.25 A and on the current IREF trim
(TARGET_IREF_TRIM_VERSION 1, AR_IREF_TRIM = target) at IW, and at FW / FC where measured, with complete IW data
(nothing graded as missing at IW in B). The full yield denominator is shown for reference.

The modified module-grading trees (examples/ edited) and inputs live in cache/final_warm_whatif/; inputs are
pruned to the grading columns of all scenario trees. Grading runs through monitoring/grade.py (--input,
--module-grading). Outputs: output/final_warm/whatif_*.{csv,png}, whatif_regrade.md.
Sample: S0 yield denominator (load_quads()[0], stuck counted as failed), as in the yield plots, outer-system
quads only (serial 20UPGM2; thin L1 quads left out, as in final_warm_case).
"""
from __future__ import annotations

import argparse
import copy
import importlib.util
import json
import os
import shutil
import subprocess
import sys
from collections import Counter

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow as pa
import pyarrow.compute as pc
import pyarrow.parquet as pq

from itkprod.grading import LOADABLE_COL, PARQUET as BASELINE, TIER_COLS, load_quads
from itkprod.paths import CACHE, MODULE_GRADING, ROOT, study_output

OUTPUT = study_output(__file__)
WORK = CACHE / "final_warm_whatif"
RAW = ROOT / "data" / "df_pixel_modules_expanded_with_qc.parquet"
FW, FC, IW = "MODULE/FINAL_WARM", "MODULE/FINAL_COLD", "MODULE/INITIAL_WARM"
PP_IV_STAGES = ["MODULE/THERMAL_CYCLES", "MODULE/POST_PARYLENE_WARM", "MODULE/PARYLENE_UNMASKING"]
BLOB = "GRADING.FAILURE.electrical.yellow_electrical_and_modules_with_cc"
FC_COLD_LEAK_CUT = 0.2    # uA/cm2, raw cold leakage at Vop: FC IV fails above it (proposed cut, both scenarios)
SCEN = {"A": f"FC only, no warm IV (LP mode at IW), FC cold leakage <= {FC_COLD_LEAK_CUT}",
        "B": f"IW graded in place of FW (IW IV + FC IV), FC cold leakage <= {FC_COLD_LEAK_CUT}"}
NOM_IIN = 6.25            # A, SLDO nominal input current required on every chip
IREF_VERSION = "1"        # current IREF trim (TARGET_IREF_TRIM_VERSION)
TIERS = {"green": TIER_COLS["green"], "loadable": LOADABLE_COL,
         "loadable, no non-el.": TIER_COLS["electrical_loadable_nonel_no_requirements"]}

_spec = importlib.util.spec_from_file_location("grade", ROOT / "monitoring" / "grade.py")
grade_mod = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(grade_mod)


# ── criteria edits ────────────────────────────────────────────────────────────
def edit_criteria(key: str, spec: dict, scen: str) -> dict:
    """Return the edited copy of one test's criteria (spec has STAGE etc.)."""
    if not isinstance(spec, dict) or "STAGE" not in spec:
        return spec
    s = copy.deepcopy(spec)
    stages = [s["STAGE"]] if isinstance(s["STAGE"], str) else list(s["STAGE"])
    if FW not in stages:
        return s
    alt = s.get("ALTERNATIVE_STAGE", {})
    alt.pop(FW, None)
    lp_only = stages == [FW]
    if scen == "A" and not lp_only:
        stages = [x for x in stages if x != FW]                              # FC only
    else:                                                                    # B, or LP mode in A: grade IW instead
        stages = [IW if x == FW else x for x in stages]
    s["STAGE"] = stages
    if alt:
        s["ALTERNATIVE_STAGE"] = alt
    else:
        s.pop("ALTERNATIVE_STAGE", None)
    return s


def build_tree(scen: str):
    tree = WORK / f"tree_{scen}"
    if tree.exists():
        shutil.rmtree(tree)
    for sub in ("src", "examples"):
        shutil.copytree(MODULE_GRADING / sub, tree / sub, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    changes = []
    for f in sorted((tree / "examples" / "criteria").glob("*.json")):
        d = json.loads(f.read_text())
        new = {k: (edit_criteria(k, v, scen) if not k.startswith("FORBIDDEN") else v) for k, v in d.items()}
        for k in d:
            if new[k] != d[k]:
                changes.append((scen, f.name, k, json.dumps({x: d[k].get(x) for x in ("STAGE", "ALTERNATIVE_STAGE")}),
                                json.dumps({x: new[k].get(x) for x in ("STAGE", "ALTERNATIVE_STAGE")})))
        f.write_text(json.dumps(new, indent=2))
    if True:
        # the module-level E_SUMMARY criterion reads GRADING.MODULE_DISABLED_COLUMNS_NUMBER, a derived column that
        # module-grading computes only at FW (IW-filled) and FC: add it at IW so IW can be graded explicitly
        ac = tree / "examples" / "analysis_columns.json"
        cfg = json.loads(ac.read_text())
        cfg["derived_columns"].append({
            "name": f"MODULE.{IW}.E_SUMMARY.GRADING.MODULE_DISABLED_COLUMNS_NUMBER",
            "function": "module_grading.grading.analysis_functions.disabled_columns_number_module",
            "args": {"stage": IW, "use_alternative_stage": False}, "prefix": False})
        ac.write_text(json.dumps(cfg, indent=2))
        changes.append((scen, "analysis_columns.json", "derived column", "", f"{IW} GRADING.MODULE_DISABLED_COLUMNS_NUMBER"))
    return tree, changes


# ── inputs ────────────────────────────────────────────────────────────────────
def build_inputs(trees):
    names = pq.read_schema(RAW).names
    cols = sorted(set().union(*(grade_mod.grading_columns(t, names) for t in trees)), key=names.index)
    tab = pq.read_table(RAW, columns=cols)
    # modules with a real warm IV after parylene (code 1 / 15 at TC, PPW or unmasking): for the note only
    has_pp = np.zeros(tab.num_rows, bool)
    for st in PP_IV_STAGES:
        c = f"MODULE.{st}.IV_MEASURE.passed_QC2p10p5"
        if c in tab.column_names:
            has_pp |= pd.to_numeric(pd.Series(tab.column(c).to_pylist()), errors="coerce").isin([1, 15]).values
    # a no-test IV code (0 / 2) is non-null and graded as an IV failure: null IW IV records that are not real tests
    # so that B grades a missing IW IV as missing data
    iw_code = f"MODULE.{IW}.IV_MEASURE.passed_QC2p10p5"
    iw_real = pd.to_numeric(pd.Series(tab.column(iw_code).to_pylist()), errors="coerce").isin([1, 15]).values \
        if iw_code in tab.column_names else np.zeros(tab.num_rows, bool)
    alt_cols = {c: iw_real for c in tab.column_names if c.startswith(f"MODULE.{IW}.IV_MEASURE.")}
    fw_cols = [c for c in tab.column_names if c.startswith(f"MODULE.{FW}.")]
    # proposed cold-leakage cut: FC IV with raw leakage per area > FC_COLD_LEAK_CUT -> pass code 15 (fail)
    fc_code_col = f"MODULE.{FC}.IV_MEASURE.passed_QC2p10p5"
    fc_lpa = pd.to_numeric(pq.read_table(RAW, columns=[f"MODULE.{FC}.IV_MEASURE.QC2p10p5.LEAK_PER_AREA"])
                           .column(0).to_pandas(), errors="coerce").values
    fc_code = pd.to_numeric(pd.Series(tab.column(fc_code_col).to_pylist()), errors="coerce").values
    cold_fail = (fc_code == 1) & (fc_lpa > FC_COLD_LEAK_CUT)
    out = {}
    for key in ["proposal"]:
        t = tab
        for c in fw_cols:                                                    # every FW column, the IV included
            col = t.column(c)
            t = t.set_column(t.column_names.index(c), c, pa.nulls(len(col), col.type))
        col = t.column(fc_code_col)
        t = t.set_column(t.column_names.index(fc_code_col), fc_code_col,
                         pc.if_else(pa.array(cold_fail), pa.scalar(15, col.type), col))
        if True:
            for c, ok in alt_cols.items():
                col = t.column(c)
                t = t.set_column(t.column_names.index(c), c, pc.if_else(pa.array(ok), col, pa.nulls(len(col), col.type)))
        p = WORK / f"input_{key}.parquet"
        pq.write_table(t.replace_schema_metadata(tab.schema.metadata), p)
        out[key] = p
    sn = pq.read_table(RAW, columns=["MODULE.serialNumber"]).column(0).to_pylist()      # same row order as tab
    json.dump(sorted({sn[i] for i in np.flatnonzero(cold_fail)}), open(WORK / "cold_cut_serials.json", "w"))
    return out, int(has_pp.sum()), tab.num_rows, len(fw_cols), int(cold_fail.sum())


def run_grading(force: bool):
    WORK.mkdir(parents=True, exist_ok=True)
    trees, changes = {}, []
    for s in SCEN:
        trees[s], ch = build_tree(s)
        changes += ch
    pd.DataFrame(changes, columns=["Scenario", "Criteria file", "Test", "Before", "After"]).to_csv(
        OUTPUT / "whatif_criteria_changes.csv", index=False)
    inputs, n_pp, n_rows, n_fw, n_cold = build_inputs(trees.values())
    json.dump({"modules_with_pp_iv": n_pp, "rows": n_rows, "fw_columns_nulled": n_fw, "fc_cold_cut_failed": n_cold,
               "fc_cold_leak_cut": FC_COLD_LEAK_CUT},
              open(WORK / "inputs.json", "w"))
    for s in SCEN:
        out = WORK / f"graded_{s}.parquet"
        inp = inputs["proposal"]
        if out.exists() and not force and out.stat().st_mtime > max(inp.stat().st_mtime, RAW.stat().st_mtime):
            continue
        subprocess.run([sys.executable, str(ROOT / "monitoring" / "grade.py"), "--module-grading", str(trees[s]),
                        "--input", str(inp), "-o", str(out)], check=True, env={**os.environ, "PYTHONPATH": str(ROOT / "src")})


# ── comparison ────────────────────────────────────────────────────────────────
ABBR = {"MODULE/FINAL_WARM": "FW", "MODULE/INITIAL_WARM": "IW", "MODULE/FINAL_COLD": "FC",
        "MODULE/THERMAL_CYCLES": "TC", "MODULE/POST_PARYLENE_WARM": "PPW", "MODULE/PARYLENE_UNMASKING": "UNM"}

def stage_of(blob, loadable):
    """Stages with an out-of-range or missing-data failure on the loosest electrical path."""
    if not isinstance(blob, str) or len(blob) < 3:
        return set()
    return {f"{d.get('stage', '?').replace('MODULE/', '')}:{'missing' if d.get('reason') == 'data_unavailable' else 'cut'}"
            for d in json.loads(blob).values()}


def families(blob, stage=None):
    """Failing test families at `stage` (None: every stage, prefixed with the stage). With a stage, a criterion of that
    stage that the grading evaluated on another stage's values (fallback when the stage has no data, e.g. FW config
    tests not run at HR) counts too, marked '(at IW)' etc."""
    if not isinstance(blob, str) or len(blob) < 3:
        return set()
    out = set()
    for k, d in json.loads(blob).items():
        fallback = ""
        if stage is not None and d.get("stage") != stage:
            if not k.startswith(stage + "."):
                continue
            fallback = f" (at {ABBR.get(d.get('stage'), str(d.get('stage')))})"
        pre = "" if stage is not None else ABBR.get(d.get("stage"), str(d.get("stage")).replace("MODULE/", "")) + ":"
        if "IV_MEASURE" in k:
            out.add(pre + "IV" + (" (missing)" if d.get("reason") == "data_unavailable" else "") + fallback)
        else:
            fam = k.split(".E_SUMMARY.")[-1].split(".")[0]
            out.add(pre + fam + (" (missing)" if d.get("reason") == "data_unavailable" else "") + fallback)
    return out


def load(parquet):
    d, _ = load_quads(str(parquet))
    d = d.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    d = d[d.index.str.startswith("20UPGM2")]          # outer-system quads only; thin L1 quads (20UPIM1) left out
    b = pd.read_parquet(parquet, columns=["MODULE.serialNumber", BLOB]).drop_duplicates("MODULE.serialNumber")
    return d.join(b.set_index("MODULE.serialNumber")[BLOB], rsuffix="_b")


CHIPS = [1, 2, 3, 4]


def es(st, f):
    return f"MODULE.{st}.E_SUMMARY.{f}"


def config_ok(idx):
    """Per module: (6.25 A on every chip at IW, and at FW / FC where measured; current IREF trim on every chip at the
    same stages). FC is not required, so modules never cold-tested (mostly failures) stay in the sample."""
    cols = ["MODULE.serialNumber"] + [f"FE_CHIP_{c - 1}.TARGET_IREF_TRIM{v}" for c in CHIPS for v in ("", "_VERSION")]
    cols += [es(st, f"{f}_{c}") for st in (IW, FW, FC) for f in ("SLDO_NOM_INPUT_CURRENT", "AR_IREF_TRIM") for c in CHIPS]
    x = pq.read_table(RAW, columns=cols).to_pandas().drop_duplicates("MODULE.serialNumber").set_index(
        "MODULE.serialNumber").reindex(idx)
    num = lambda c: pd.to_numeric(x[c], errors="coerce")
    iin, trim = pd.Series(True, index=idx), pd.Series(True, index=idx)
    for c in CHIPS:
        tgt = num(f"FE_CHIP_{c - 1}.TARGET_IREF_TRIM")
        latest = x[f"FE_CHIP_{c - 1}.TARGET_IREF_TRIM_VERSION"].astype(str) == IREF_VERSION
        for st, need in ((IW, True), (FC, False), (FW, False)):
            i, t = num(es(st, f"SLDO_NOM_INPUT_CURRENT_{c}")), num(es(st, f"AR_IREF_TRIM_{c}"))
            iin &= ((i - NOM_IIN).abs() < 0.005) | (i.isna() & (not need))
            trim &= latest & ((t == tgt) | (t.isna() & (not need)))
    return iin, trim


COLD_CAUSE = f"FC cold leakage > {FC_COLD_LEAK_CUT} (new cold cut)"
IW_IV_CAUSE = "IW IV failed (graded in place of the FW IV)"
CAUSE_ORDER = [COLD_CAUSE, IW_IV_CAUSE, "LP mode fails at IW (graded there instead of FW)",
               "IW run broken: chip not responding (> 20k failing pixels)",
               "IW run broken: data link 2-to-1 failing",
               "IW run broken: chip unpowered (most config tests off)",
               "IW tuned to another ToT target",
               "IW value just outside a narrow cut",
               "FW-only failure, FC passes"]
BIG = ("PIXEL_FAILURE", "BAD_ANALOG", "FAILED_FITS", "BAD_PIXEL", "DISABLED_COLUMNS")


def _iw_fails(blob):
    """(parameter, chip, value, range) of each out-of-range IW cut in a failure blob."""
    out = []
    for k, d in (json.loads(blob).items() if isinstance(blob, str) and len(blob) > 2 else []):
        if d.get("stage") != IW or d.get("reason") == "data_unavailable" or "IV_MEASURE" in k:
            continue
        par, rg, vals = k.split(".")[-1], d.get("range") or d.get("sel"), d.get("values")
        items = vals.items() if isinstance(vals, dict) else [(None, d.get("value"))]
        for ch, v in items:
            try:
                bad = rg is None or not (rg[0] <= float(v) <= rg[1])
            except (TypeError, ValueError):
                bad = True
            if bad:
                out.append((par, ch, v, rg))
    return out


def cause(r, blob):
    if r.Change == "gained":
        return "FW-only failure, FC passes"
    new = str(r[8])                                    # itertuples: index, Scenario, ..., "What-if failures"
    if "FC:IV" in new and r.Serial in COLD_SERIALS:
        return COLD_CAUSE
    if "IW:IV" in new:
        return IW_IV_CAUSE
    f = _iw_fails(blob)
    pars = {p for p, *_ in f}
    if pars and all(p.startswith("LP_") for p in pars) and r.Scenario == "A":
        return "LP mode fails at IW (graded there instead of FW)"
    def num(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return np.nan
    if any(p.startswith(BIG) and num(v) > 20000 for p, _, v, _ in f):
        return "IW run broken: chip not responding (> 20k failing pixels)"
    if "2_TO_1" in pars:
        return "IW run broken: data link 2-to-1 failing"
    if len(pars) > 8:
        return "IW run broken: chip unpowered (most config tests off)"
    if pars and pars <= {"TUNING_TUNED_TOT_MEAN"}:
        return "IW tuned to another ToT target"
    if pars:
        return "IW value just outside a narrow cut"
    return "other"


def check_later(tr, S):
    """For lost modules with IW cut failures: are the same chip values in range at FW and FC (raw export)?"""
    need, items = set(), {}
    for r in tr.itertuples():
        if r.Change != "lost":
            continue
        f = _iw_fails(S[r.Scenario].at[r.Serial, BLOB])
        items[(r.Scenario, r.Serial)] = f
        for p, ch, _, _ in f:
            for st in (FW, FC):
                for q in (p, p.replace("_INDEPENDENT", ""), "GRADING." + p):
                    need.add(es(st, q) + (f"_{str(ch).split('_')[-1]}" if ch else ""))
    sch = set(pq.read_schema(RAW).names)
    raw = pq.read_table(RAW, columns=["MODULE.serialNumber"] + sorted(need & sch),
                        filters=[("MODULE.serialNumber", "in", list(tr.Serial))]).to_pandas().drop_duplicates(
        "MODULE.serialNumber").set_index("MODULE.serialNumber")
    out = []
    for r in tr.itertuples():
        f = items.get((r.Scenario, r.Serial))
        if not f:
            out.append("")
            continue
        ok = True
        for p, ch, _, rg in f:
            for st in (FW, FC):
                v = np.nan
                for q in (p, p.replace("_INDEPENDENT", ""), "GRADING." + p):
                    c = es(st, q) + (f"_{str(ch).split('_')[-1]}" if ch else "")
                    if c in raw and pd.notna(pd.to_numeric(raw.at[r.Serial, c], errors="coerce")):
                        v = float(pd.to_numeric(raw.at[r.Serial, c]))
                        break
                if rg is None or not (np.isfinite(v) and rg[0] <= v <= rg[1]):
                    # not measured: FW may be reduced, and FC has no LP mode test
                    ok = ok if (np.isnan(v) and (st == FW or p.startswith("LP_"))) else False
        out.append("yes" if ok else "no")
    return out


def iw_missing(blob):
    return isinstance(blob, str) and len(blob) > 2 and any(
        d.get("stage") == IW and d.get("reason") == "data_unavailable" for d in json.loads(blob).values())


def yields(base, S, m):
    rows = []
    for s, d in S.items():
        for tier, col in TIERS.items():
            b, n = base.loc[m, col].astype(bool), d.loc[m, col].astype(bool)
            rows.append({"Scenario": s, "Tier": tier, "Baseline": b.mean() * 100, "What-if": n.mean() * 100,
                         "Δ (pp)": (n.mean() - b.mean()) * 100, "Gained": int((n & ~b).sum()), "Lost": int((b & ~n).sum())})
    return pd.DataFrame(rows)


COLD_SERIALS: set = set()


def compare():
    global COLD_SERIALS
    f = WORK / "cold_cut_serials.json"
    COLD_SERIALS = set(json.load(open(f))) if f.exists() else set()
    base = load(BASELINE)
    fwrec = pd.read_parquet(RAW, columns=["MODULE.serialNumber", f"MODULE.{FW}.E_SUMMARY.date",
                                          f"MODULE.{FW}.IV_MEASURE.passed_QC2p10p5"]).drop_duplicates(
        "MODULE.serialNumber").set_index("MODULE.serialNumber")
    has_fw = fwrec.iloc[:, 0].notna() | pd.to_numeric(fwrec.iloc[:, 1], errors="coerce").isin([1, 15])
    idx = base.index
    S = {s: load(WORK / f"graded_{s}.parquet").reindex(idx) for s in SCEN}
    for s, d in S.items():
        assert d[LOADABLE_COL].notna().all(), f"scenario {s}: modules missing"
    iin, trim = config_ok(idx)
    iw_site = pd.read_parquet(RAW, columns=["MODULE.serialNumber", es(IW, "institution_code")]).drop_duplicates(
        "MODULE.serialNumber").set_index("MODULE.serialNumber").iloc[:, 0]
    complete = ~S["B"][BLOB].apply(iw_missing)
    steps = [("Yield denominator (outer-system quads)", pd.Series(True, index=idx)),
             (f"+ {NOM_IIN} A nominal input current on every chip (IW; FW, FC where measured)", iin),
             ("+ current IREF trim on every chip (IW; FW, FC where measured)", trim),
             ("+ complete IW data (nothing graded as missing at IW)", complete)]
    m = pd.Series(True, index=idx)
    sel_rows = []
    for lab, c in steps:
        m = m & c
        r = {"Selection": lab, "Modules": int(m.sum()), "Baseline": base.loc[m, LOADABLE_COL].astype(bool).mean() * 100}
        for s, d in S.items():
            b, n = base.loc[m, LOADABLE_COL].astype(bool), d.loc[m, LOADABLE_COL].astype(bool)
            r[s] = n.mean() * 100
            r[f"{s} net"] = int((n & ~b).sum() - (b & ~n).sum())
        sel_rows.append(r)
    sel = pd.DataFrame(sel_rows)
    sel.round(2).to_csv(OUTPUT / "whatif_selection.csv", index=False)
    t = yields(base, S, m)
    t.round(2).to_csv(OUTPUT / "whatif_yield.csv", index=False)
    lines, trans = [], []
    ctrl = ~has_fw.reindex(idx).fillna(False) & ~idx.isin(COLD_SERIALS)   # no FW record, not hit by the cold cut
    for s, d in S.items():
        b, n = base[LOADABLE_COL].astype(bool), d[LOADABLE_COL].astype(bool)
        lines.append((s, int(ctrl.sum()), int((b != n)[ctrl].sum())))
        for sn in idx[m & (b != n)]:
            fb, fn = base.at[sn, BLOB], d.at[sn, BLOB]
            trans.append({"Scenario": s, "Serial": sn, "Change": "gained" if n[sn] else "lost",
                          "Cluster": str(base.at[sn, "MODULE.cluster_code"]).replace("PIXEL_MODULE_", ""),
                          "IW site": iw_site.get(sn, ""),
                          "Now": str(base.at[sn, "MODULE.currentStage_code"]).replace("MODULE/", ""),
                          "Baseline FW failures": ", ".join(sorted(families(fb, FW))),
                          "What-if failures": ", ".join(sorted(families(fn) - families(fb)))})
    tr = pd.DataFrame(trans)
    if len(tr):
        tr["Cause"] = [cause(r, S[r.Scenario].at[r.Serial, BLOB]) for r in tr.itertuples()]
        tr["IW value normal at FW and FC"] = check_later(tr, S)
        causes = tr.groupby(["Change", "Cause", "Scenario"]).size().unstack("Scenario", fill_value=0)
        causes = causes.reindex(columns=list(SCEN), fill_value=0)
        causes["order"] = [CAUSE_ORDER.index(c) if c in CAUSE_ORDER else 99 for c in causes.index.get_level_values(1)]
        causes = causes.sort_values(["Change", "order"], ascending=[False, True]).drop(columns="order")
        causes.to_csv(OUTPUT / "whatif_causes.csv")
    tr.to_csv(OUTPUT / "whatif_changed_modules.csv", index=False)
    cl = base["MODULE.cluster_code"].str.replace("PIXEL_MODULE_", "")[m]
    pc_rows = {"Baseline": base.loc[m, LOADABLE_COL].astype(bool).groupby(cl).mean() * 100}
    for s, d in S.items():
        pc_rows[s] = d.loc[m, LOADABLE_COL].astype(bool).groupby(cl).mean() * 100
    pcl = pd.DataFrame(pc_rows)
    pcl.insert(0, "Modules", cl.value_counts())
    pcl.round(1).to_csv(OUTPUT / "whatif_loadable_by_cluster.csv")
    plot(pcl)
    write_note(sel, t, tr, pcl, lines)


def plot(pcl):
    cols = ["Baseline"] + list(SCEN)
    colors = ["#a0a0a0", "#3a6abf", "#3f9a68"]
    d = pcl[pcl.Modules >= 20].sort_values("Baseline")
    fig, ax = plt.subplots(figsize=(10, 0.5 * len(d) + 1.8))
    y = np.arange(len(d))
    h = 0.8 / len(cols)
    for i, (c, col) in enumerate(zip(cols, colors)):
        ax.barh(y + (len(cols) / 2 - i - 0.5) * h, d[c], height=h, color=col,
                label=f"{c}: {SCEN.get(c, 'current grading (data/graded.parquet)')}")
    ax.set_yticks(y)
    ax.set_yticklabels([f"{i} ({n})" for i, n in zip(d.index, d.Modules)])
    ax.set_xlabel("Loadable yield (% of the selected modules)")
    ax.set_xlim(0, 100)
    ax.grid(axis="y", visible=False)
    ax.legend(fontsize=8.5, loc="upper left", bbox_to_anchor=(0, -0.07 - 0.25 / len(d)), frameon=False)
    ax.set_title(f"What-if regrade without Final Warm: loadable yield by cluster\n(modules at {NOM_IIN} A, current IREF "
                 "trim, complete IW data)", loc="left")
    fig.savefig(OUTPUT / "whatif_loadable_by_cluster.png", dpi=200, bbox_inches="tight")
    plt.close(fig)


def md(df, index=False):
    d = df.reset_index() if index else df
    f = lambda v: f"{v:,.1f}" if isinstance(v, float) else (f"{v:,}" if isinstance(v, (int, np.integer)) else str(v))
    return "\n".join(["| " + " | ".join(map(str, d.columns)) + " |", "|" + "---|" * len(d.columns)]
                     + ["| " + " | ".join(f(v) for v in r) + " |" for r in d.itertuples(index=False)])


# Comments for change_table, per test family (written 2026-12-11 from whatif_changed_modules.csv; check them after a
# new export, the module counts and sites can change).
CHANGE_COMMENTS = {
    "FW: SLDO": "Mostly SLDO_ISHUNTD / ISHUNTA just outside the cut at FW (Genoa ×3, Milano, CERN ×2), SLDO_VDDD at "
                "HR and ANL; in range at FC on the same chip.",
    "FW: SLDO (at IW)": "HR runs no FW SLDO, so today the IW value (ISHUNTA just out) is graded.",
    "FW: IV": "4 have no FW IV test (export code 0; HR ×3, LIV), graded as an IV failure today. The one real FW IV "
              "failure is 20UPGM24810853 (LPNHE, breakdown at 125 V; FC sweep at the noise floor).",
    "FW: PIXEL_FAILURE_ANALYSIS": "Too many failing pixels in one FW run (IRFU, ANL, with min-health failing too; HR ×2), "
                                  "not seen at FC.",
    "FW: LP_MODE": "LP-mode voltages / currents out at FW (ANL ×2, CERN). LP mode has no FC criterion, so A grades it at "
                   "IW, where these pass.",
    "FW: ADC_CALIBRATION": "Whole-chip readback failure in one FW run (ADC slope + AR_* together, CERN and ANL); GL: ADC "
                           "linearity only.",
    "FW: ANALOG_READBACK": "Same whole-chip readback failures (CERN, ANL); LPNHE: AR_IREF only.",
    "FW: _data_available (missing)": "FW test not uploaded (HR); graded as a failure today.",
    "FW: MIN_HEALTH_TEST": "Failed threshold fits / bad analog pixels in one FW run (IRFU, ANL ×2), clean at FC.",
    "FW: MIN_HEALTH_TEST (at IW)": "HR runs no FW min-health test, so today the IW run is graded.",
    "FW: VCAL_CALIBRATION": "Part of the whole-chip readback failures above (CERN, ANL).",
    "FW: TUNING_TUNED": "FW tuning off target in the same bad FW runs.",
    "FW: DATA_TRANSMISSION (at IW)": "HR runs no FW data-transmission test, so today the IW 2-to-1 link failure is "
                                     "graded; the FC readout works.",
    "FW: INJECTION_CAPACITANCE": "Part of the CERN whole-chip readback failure.",
    "FW: GRADING": "IRFU: disabled columns in one bad FW run, not at FC.",
    "FW: MODULE_BAD_PIXEL_NUMBER": "Same IRFU module.",
    "FC: IV": "New 0.2 cold cut: 24210498 (RAL), 24243446 (LPNHE), 24240138 (ANL), 25830476 and 24220954 (Milano). All "
              "also draw high current warm.",
    "IW: LP_MODE": "LP mode has no FC criterion, so it is graded at IW. The 3 IW runs (HR, LPNHE, ANL) are broken runs "
                   "(chip unpowered / not responding, per B); LP mode at FC would decide these.",
    "IW: SLDO": "Mostly SLDO_ISHUNTD / ISHUNTA / VDDA just outside a narrow cut at IW (Genoa ×5, HR ×3, Milano, Siegen), "
                "in range at FW and FC; the rest are unpowered-chip runs.",
    "IW: PIXEL_FAILURE_ANALYSIS": "Chip not responding at IW (> 20k failing pixels; Milano, IJCLAB, ANL), and failing "
                                  "pixels just over the cut (LPNHE ×2, IJCLAB); fine at FW and FC.",
    "IW: MIN_HEALTH_TEST": "Same chip-not-responding IW runs; GL: just outside the cut.",
    "IW: MODULE_BAD_PIXEL_NUMBER": "Same chip-not-responding IW runs.",
    "IW: TUNING_TUNED": "IW tuned to another ToT target (GL, MPP ×2), plus the chip-not-responding runs.",
    "IW: DATA_TRANSMISSION": "IW 2-to-1 data link failing (HR ×3, LPNHE ×2), fixed before FW.",
    "IW: GRADING": "Disabled columns in the chip-not-responding IW runs.",
    "IW: INJECTION_CAPACITANCE": "Bonn: just outside the cut; the others are unpowered-chip runs.",
    "IW: ADC_CALIBRATION": "Chip unpowered at IW (most config tests off; HR, LPNHE, ANL).",
    "IW: ANALOG_READBACK": "Same unpowered-chip IW runs.",
    "IW: VCAL_CALIBRATION": "Same unpowered-chip IW runs.",
    "IW: IV": "20UPGM24210272 (Siegen): failed the IV at IW and after parylene, passed at FW and FC (FC raw 0.07), "
              "failed again at BUW reception, a real problem only the IW IV catches. 24220954 (Milano) also fails the "
              "cold cut.",
}


def change_table(tr) -> str:
    """Markdown table: modules gained / lost per scenario, by test family. Gained = by the FW criterion that no longer
    fails; lost = by the new failure (stage-prefixed). A module with several failing families counts once in each."""
    if tr.empty:
        return "No module changes its loadable verdict."
    split = lambda v: [x.strip() for x in str(v).split(",") if x.strip() and str(v) != "nan"]
    cols = [(s, chg) for s in SCEN for chg in ("gained", "lost")]
    cnt = {}
    for _, r in tr.iterrows():
        fams = split(r["Baseline FW failures"] if r.Change == "gained" else r["What-if failures"]) or ["(none)"]
        for f in fams:
            key = ("FW: " + f) if r.Change == "gained" else f.replace(":", ": ", 1)
            cnt.setdefault((r.Change, key), Counter())[(r.Scenario, r.Change)] += 1
    rows = []
    for (chg, key), c in sorted(cnt.items(), key=lambda kv: (kv[0][0] != "gained", -sum(kv[1].values()), kv[0][1])):
        rows.append({"Change": f"{'+' if chg == 'gained' else '−'} {chg}", "Test family": key,
                     **{f"{s} {g}": (c[(s, g)] or "") for s, g in cols}, "Comment": CHANGE_COMMENTS.get(key, "")})
    tot = {f"{s} {g}": int(((tr.Scenario == s) & (tr.Change == g)).sum()) for s, g in cols}
    rows.append({"Change": "**modules**", "Test family": "", **{k: f"**{v}**" for k, v in tot.items()},
                 "Comment": "B's gains are a subset of A's: the other A gains fail at IW in B."})
    net = " · ".join(f"{s}: net **{tot[f'{s} gained'] - tot[f'{s} lost']:+d}**" for s in SCEN)
    return (" · ".join(f"**{s}**: {v}" for s, v in SCEN.items()) + "\n\n" + md(pd.DataFrame(rows))
            + f"\n\n{net}. Gained: the FW failure no longer graded ('(at IW)' = FW criterion that fell back to the IW "
            "value because FW has no data); lost: the new failure. A module with several failing families counts in "
            "each row, so columns can add up to more than the module total.")


def write_note(sel, t, tr, pcl, ctrl):
    info = json.load(open(WORK / "inputs.json"))
    L = ["# What-if regrade without Final Warm\n",
         f"Generated by `studies/final_warm/whatif_regrade.py` on {pd.Timestamp.now():%Y-%m-%d}. Baseline = "
         "`data/graded.parquet` (same export, same module-grading tree). Production outer-system quads in the yield "
         "denominator (stuck counted as failed).\n", "## Scenarios\n"]
    L += [f"- **{k}**: {v}" for k, v in SCEN.items()]
    L += ["", f"- FW test columns nulled: {info['fw_columns_nulled']:,}, the FW IV included. A grades no warm IV; B grades "
          f"the IW IV. ({info['modules_with_pp_iv']:,} export modules have a real post-parylene warm IV; it is not used.)",
          f"- Proposed cold-leakage cut in both scenarios: an FC IV with raw leakage per area > "
          f"{info.get('fc_cold_leak_cut', FC_COLD_LEAK_CUT)} uA/cm2 is graded as an IV failure "
          f"({info.get('fc_cold_cut_failed', 0):,} export modules whose FC IV passed today).",
          "- Criteria edits per scenario: `whatif_criteria_changes.csv`.\n",
          "## Selection\n",
          f"Only modules tested with the same powering and trims: every chip at {NOM_IIN} A nominal input current "
          f"(`SLDO_NOM_INPUT_CURRENT`) and on the current IREF trim (`TARGET_IREF_TRIM_VERSION` {IREF_VERSION}, "
          "`AR_IREF_TRIM` = target) at IW, and at FW / FC where measured (FC is not required, so modules never cold-tested stay in); and complete IW data, so that scenario B "
          "grades real IW values. Loadable yield (%) and net change in loadable modules after each cut:\n",
          md(sel.round(1)), "",
          "## Yield (selected modules)\n", md(t.round(2)), "",
          "Control (whole denominator, modules never tested at FW and not hit by the cold cut must not change): " + "; ".join(
              f"{s}: {c:,} modules, {n} changed" for s, c, n in ctrl) + ".\n",
          "![Loadable by cluster](whatif_loadable_by_cluster.png)\n", md(pcl.round(1), index=True) + "\n",
          "## Modules whose loadable verdict changes (selected modules)\n",
          change_table(tr), ""]
    L.append("Full list: `whatif_changed_modules.csv`.\n")
    (OUTPUT / "whatif_regrade.md").write_text("\n".join(L))
    print(f"Note: {OUTPUT / 'whatif_regrade.md'}")


def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--compare", action="store_true", help="only compare existing what-if grades")
    ap.add_argument("--force", action="store_true", help="regrade even if outputs are up to date")
    args = ap.parse_args()
    os.makedirs(OUTPUT, exist_ok=True)
    if not args.compare:
        run_grading(args.force)
    compare()


if __name__ == "__main__":
    main()
