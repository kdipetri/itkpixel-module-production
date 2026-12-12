"""IV sweeps, results and grading of the production quads with a suspicious Final Warm or Final Cold IV.

Selection: S0 production quads (fw_data.load, i.e. itkprod.grading.load_quads()[1]) whose Final Warm IV
  1. fails (IV_MEASURE.passed_QC2p10p5 == 15), or
  2. has leakage per area > 0.1 uA/cm2 (QC2p10p5.LEAK_PER_AREA, normalised to 20 C by mqat), or whose
  3. Final Cold IV has raw (cold, not normalised) leakage per area > 0.1 uA/cm2.

Outputs (output/final_warm/iv_modules/):
- iv_sweeps.parquet / .csv: every IV sweep of these modules at every stage in the export (module site and
  loading site), one row per point: serial, stage, point, voltage, current, sigma, temperature, humidity, time.
  Voltages and currents as uploaded (sign kept); current in uA.
- iv_results.csv: one row per (module, stage with an IV record): result code, site-uploaded and mqat 2.10.5
  leakage / breakdown, temperature, humidity, site, date, Vdepl, and the leakage normalised to 20 C.
- modules.csv / modules.md: one row per module: serials, batch, sensor, sites, current stage and location,
  flags, final grade and failure category, failing tests at FW / FC, FW and FC IV results, earlier warm IVs.
- fw_vs_fc_leakage_raw.png, fw_vs_fc_leakage_20C.png, fw_vs_fc_breakdown.png: warm vs cold comparisons;
  fw_vs_fc_leakage_raw_flags.png: the raw plot for all quads, coloured by sensor flag (cleavage / soft breakdown,
  anomalous IV), marker = FW / FC IV result, with all other
  S0 quads that have a real IV at both stages in grey.
- iv_curves.pdf (+ iv_curves_fw_fail.png): the sweeps of every selected module, one panel each.

Leakage conventions (mqat 2.10.5): warm currents are normalised to 20 C; at Final Cold mqat does *not*
normalise, so "FC raw" is the cold current. "FC at 20 C" = FC raw x the mqat bulk scaling factor
(normalise_current, O'Donnell-Chen band gap) from the IV temperature, reimplemented here in numpy.
Leakage -999 = the sweep never reached the operating voltage (breakdown first). Breakdown -999 = none observed.

Run: PYTHONPATH=src python3 studies/final_warm/fw_iv_modules.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from matplotlib.backends.backend_pdf import PdfPages

sys.path.insert(0, str(Path(__file__).parent))
import fw_data as F  # noqa: E402
from itkprod.grading import TIER_COLS, add_source_note, classify_module, short_batch_label  # noqa: E402
from itkprod.paths import study_output  # noqa: E402

OUTPUT = study_output(__file__) / "iv_modules"
OUTPUT.mkdir(parents=True, exist_ok=True)

LEAK_SEL = 0.1          # uA/cm2, FW selection (20 C) and FC selection (raw cold)
G_FAIL, G_FW, G_FC = "FW IV fail", f"FW IV pass, FW leak > {LEAK_SEL}", f"FW leak <= {LEAK_SEL}, FC raw > {LEAK_SEL}"
LEAK_CUT = 1.5          # uA/cm2, mqat cut (L1 / L2)
# stages in pipeline order, with short labels; loading-site stages last
STAGES = [("MODULE/WIREBONDING", "WB"), ("MODULE/WIREBOND_PROTECTION", "WBP"), ("MODULE/INITIAL_WARM", "IW"),
          ("MODULE/INITIAL_COLD", "IC"), ("MODULE/PARYLENE_MASKING", "PM"), ("MODULE/PARYLENE_UNMASKING", "UNM"),
          ("MODULE/POST_PARYLENE_WARM", "PPW"), ("MODULE/POST_PARYLENE_COLD", "PPC"),
          ("MODULE/THERMAL_CYCLES", "TC"), ("MODULE/FINAL_WARM", "FW"), ("MODULE/FINAL_COLD", "FC"),
          ("MODULE/LONG_TERM_STABILITY_TEST", "LTS"), ("MODULE/QC_CROSSCHECK", "QCX"),
          ("MODULE/RECEPTION", "REC"), ("OB_LOADED_MODULE_CELL/RECEPTION", "Load REC"),
          ("OB_LOADED_MODULE_CELL/FINAL_WARM", "Load FW"), ("OB_LOADED_MODULE_CELL/FINAL_COLD", "Load FC")]
SHORTST = dict(STAGES)
WARM_EARLIER = ["IW", "PPW", "UNM", "TC"]
ARRAYS = ["voltage", "current", "sigma_current", "temperature", "humidity", "time"]
SCALARS = ["passed", "passed_QC2p10p5", "LEAK_PER_AREA", "LEAK_CURRENT", "BREAKDOWN_VOLTAGE",
           "NO_BREAKDOWN_VOLTAGE_OBSERVED", "MAXIMUM_VOLTAGE", "QC2p10p5.LEAK_PER_AREA", "QC2p10p5.LEAK_CURRENT",
           "QC2p10p5.BREAKDOWN_VOLTAGE", "QC2p10p5.NO_BREAKDOWN_VOLTAGE_OBSERVED", "QC2p10p5.MAXIMUM_VOLTAGE",
           "LEAK_PER_AREA_passed_QC2p10p5", "BREAKDOWN_VOLTAGE_passed_QC2p10p5", "TEMP", "HUM",
           "MEASUREMENT_DATE", "institution_code", "ANALYSIS_VERSION", "runNumber"]
INFO = ["MODULE.type_code", "MODULE.currentLocation_code", "MODULE.flags", "SENSOR_TILE_0.V_FULLDEPL",
        "SENSOR_TILE_0.sensor_manufacturer", "MODULE.alternativeIdentifier"]
# categorical slots (fixed per entity): stage colours for the IV curves, group colours for the scatters
STAGE_COLOR = {"FW": "#f47230", "FC": "#257de0", "IW": "#00b894", "PPW": "#f2a600", "UNM": "#ee7fac",
               "TC": "#6a4ce2", "Load FW": "#ec4647", "Load FC": "#0e3d7e", "Load REC": "#008a17"}
GROUP_COLOR = {G_FAIL: "#f47230", G_FW: "#6a4ce2", G_FC: "#00b894"}
GREY = "#c4c4c4"


# ── helpers ───────────────────────────────────────────────────────────────────
def normalise_factor(t_c) -> np.ndarray:
    """mqat normalise_current factor I(20 C) / I(T) for bulk current measured at t_c (deg C)."""
    t1, t2 = np.asarray(t_c, float) + 273.15, 293.15
    k, eph = 8.617333262e-05, 25.5e-3
    eg = 1.17 - 1.49 * eph * (1 / np.tanh(eph / (2 * k * t1)) - 1)
    return (t2 / t1) ** 2 * np.exp(-(eg / (2 * k)) * (1 / t2 - 1 / t1))


def arr(v) -> np.ndarray | None:
    try:
        a = np.asarray(v, dtype=float)
    except (TypeError, ValueError):
        return None
    return a if a.ndim == 1 and a.size else None


def num(v) -> float:
    x = pd.to_numeric(v, errors="coerce")
    return np.nan if x is None else float(x)


def nz(x: float) -> float:
    """-999 / NaN -> NaN."""
    return np.nan if (x != x or x == -999) else x


def fmt(x, d=3) -> str:
    return "" if x != x else f"{x:.{d}g}"


def flags(v) -> str:
    try:
        return "; ".join(str(f) for f in v)
    except TypeError:
        return ""


def tier(r) -> str:
    if not r["in_denom"]:
        return "Open (not through QC)"
    if r.get("stuck"):
        return "Stuck (counted failed)"
    for cat, lab in [("green", "Green"), ("loadable", "Loadable"),
                     ("electrical_loadable_nonel_no_requirements", "Loadable, no non-el. req.")]:
        if r.get(TIER_COLS[cat]) == 1:
            return lab
    return "Not loadable"


def cut_families(blob, stage: str) -> str:
    c = F.stage_cuts(blob, stage)
    if not c:
        return "missing data" if F.missing_at(blob, stage) else "pass"
    return ", ".join(sorted({F.family(k) for k in c}))


# ── load ──────────────────────────────────────────────────────────────────────
def load() -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """(selected module info, all S0 FW/FC scalars for the background, sweeps-capable raw frame)."""
    D = F.load()
    q, denom = D["q"], D["denom"]
    sch = set(pq.read_schema(F.RAW).names)
    fw = lambda f: F.ivc(F.FW, f)  # noqa: E731
    probe = [fw("passed_QC2p10p5"), fw("QC2p10p5.LEAK_PER_AREA"), F.ivc(F.FC, "QC2p10p5.LEAK_PER_AREA")]
    sel = (pd.to_numeric(q[fw("passed_QC2p10p5")], errors="coerce") == 15)
    p = pq.read_table(F.RAW, columns=["MODULE.serialNumber"] + [c for c in probe if c in sch],
                      filters=[("MODULE.serialNumber", "in", list(q.index))]).to_pandas()
    p = p.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber").reindex(q.index)
    sel |= pd.to_numeric(p[fw("QC2p10p5.LEAK_PER_AREA")], errors="coerce") > LEAK_SEL
    sel |= pd.to_numeric(p[F.ivc(F.FC, "QC2p10p5.LEAK_PER_AREA")], errors="coerce") > LEAK_SEL
    sns = list(q.index[sel])
    cols = ["MODULE.serialNumber"] + INFO
    cols += [F.ivc(s, f"IV_ARRAY_{a}") for s, _ in STAGES for a in ARRAYS]
    cols += [F.ivc(s, f) for s, _ in STAGES for f in SCALARS]
    raw = pq.read_table(F.RAW, columns=[c for c in dict.fromkeys(cols) if c in sch],
                        filters=[("MODULE.serialNumber", "in", sns)]).to_pandas()
    raw = raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    # background: all S0 with a real IV at FW and FC
    bcols = ["MODULE.serialNumber", "SENSOR_TILE_0.V_FULLDEPL", "MODULE.flags"] + [
        F.ivc(s, f) for s in (F.FW, F.FC) for f in ["passed_QC2p10p5", "QC2p10p5.LEAK_PER_AREA",
                                                   "QC2p10p5.BREAKDOWN_VOLTAGE", "TEMP"]]
    bg = pq.read_table(F.RAW, columns=[c for c in bcols if c in sch],
                       filters=[("MODULE.serialNumber", "in", list(q.index))]).to_pandas()
    bg = bg.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    gcols = list(TIER_COLS.values()) + ["GRADING.FAILURE.electrical", "MODULE.cluster_code"]
    allq = F.load_quads()[1].drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    info = q.loc[sns].join(allq[[c for c in gcols if c in allq]])
    info["in_denom"] = denom.loc[sns]
    info["stuck"] = info[F.STUCK_COL].fillna(False).astype(bool)
    return info, bg, raw


# ── tables ────────────────────────────────────────────────────────────────────
def sweeps(raw: pd.DataFrame) -> pd.DataFrame:
    parts = []
    for sn, r in raw.iterrows():
        for st, lab in STAGES:
            v = arr(r.get(F.ivc(st, "IV_ARRAY_voltage")))
            i = arr(r.get(F.ivc(st, "IV_ARRAY_current")))
            if v is None or i is None:
                continue
            n = min(len(v), len(i))
            d = {"serialNumber": sn, "stage": st, "stage_short": lab, "point": np.arange(n),
                 "voltage_V": v[:n], "current_uA": i[:n]}
            for a, name in [("sigma_current", "sigma_current_uA"), ("temperature", "temperature_C"),
                            ("humidity", "humidity_pct"), ("time", "time_s")]:
                x = arr(r.get(F.ivc(st, f"IV_ARRAY_{a}")))
                d[name] = x[:n] if x is not None and len(x) >= n else np.full(n, np.nan)
            parts.append(pd.DataFrame(d))
    return pd.concat(parts, ignore_index=True)


def results(raw: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for sn, r in raw.iterrows():
        vd = abs(num(r.get("SENSOR_TILE_0.V_FULLDEPL")))
        vd = vd if 0 < vd < 200 else 50.0
        for st, lab in STAGES:
            g = lambda f: r.get(F.ivc(st, f))  # noqa: E731
            has_arr = arr(g("IV_ARRAY_current")) is not None
            code = num(g("passed_QC2p10p5"))
            if not has_arr and code != code:
                continue
            T = num(g("TEMP"))
            lpa = num(g("QC2p10p5.LEAK_PER_AREA"))
            cold = st.endswith("FINAL_COLD") or st.endswith("_COLD")
            rows.append({
                "serialNumber": sn, "stage": st, "stage_short": lab, "site": g("institution_code"),
                "date": str(g("MEASUREMENT_DATE"))[:19], "has_sweep": has_arr,
                "code_QC2p10p5": code, "result": {1: "pass", 15: "fail"}.get(code, "no test"),
                "leak_per_area_QC2p10p5": lpa, "breakdown_V_QC2p10p5": num(g("QC2p10p5.BREAKDOWN_VOLTAGE")),
                "no_breakdown_QC2p10p5": g("QC2p10p5.NO_BREAKDOWN_VOLTAGE_OBSERVED"),
                "leak_current_uA_QC2p10p5": num(g("QC2p10p5.LEAK_CURRENT")),
                "max_voltage_V": num(g("QC2p10p5.MAXIMUM_VOLTAGE")),
                "leak_fail": num(g("LEAK_PER_AREA_passed_QC2p10p5")) == 15,
                "breakdown_fail": num(g("BREAKDOWN_VOLTAGE_passed_QC2p10p5")) == 15,
                "leak_per_area_site": num(g("LEAK_PER_AREA")), "breakdown_V_site": num(g("BREAKDOWN_VOLTAGE")),
                "passed_site": g("passed"), "analysis_version_site": g("ANALYSIS_VERSION"),
                "temperature_C": T, "humidity_pct": num(g("HUM")),
                "leak_per_area_at_20C": (lpa * normalise_factor(T) if cold and lpa > 0 and T == T else
                                         (lpa if lpa != -999 else np.nan)),
                "normalised_by_mqat": not cold, "Vdepl_V": vd, "Vop_V": vd + 50, "breakdown_cut_V": vd + 70})
    return pd.DataFrame(rows)


def modules(info: pd.DataFrame, raw: pd.DataFrame, res: pd.DataFrame) -> pd.DataFrame:
    R = res.set_index(["serialNumber", "stage_short"])
    out = []
    for sn, r in info.iterrows():
        x = raw.loc[sn]

        def iv(lab, k):
            return R.at[(sn, lab), k] if (sn, lab) in R.index else np.nan

        fwc, fcc = iv("FW", "result"), iv("FC", "result")
        fwc = fwc if isinstance(fwc, str) else "no test"
        fcc = fcc if fcc in ("pass", "fail") else "no FC IV"
        fwl = iv("FW", "leak_per_area_QC2p10p5")
        grp = G_FAIL if fwc == "fail" else (G_FW if (fwl == fwl and fwl > LEAK_SEL) else G_FC)
        earlier = []
        for lab in WARM_EARLIER:
            if (sn, lab) in R.index and R.at[(sn, lab), "result"] in ("pass", "fail"):
                bd = nz(iv(lab, "breakdown_V_QC2p10p5"))
                lk = iv(lab, "leak_per_area_QC2p10p5")
                earlier.append(f"{lab} {iv(lab, 'result')} (leak {'no Vop' if lk == -999 else fmt(lk)}"
                               + (f", bd {bd:.0f} V" if bd == bd else "") + ")")
        why = []
        if fwc == "fail":
            if iv("FW", "leak_fail"):
                why.append("leakage")
            if iv("FW", "breakdown_fail"):
                why.append("breakdown")
        blob = r.get(F.BLOB)
        t = tier(r)
        out.append({
            "Group": grp, "FC raw > 0.1": bool(iv("FC", "leak_per_area_QC2p10p5") > LEAK_SEL), "Serial": sn, "Local name": x.get("MODULE.alternativeIdentifier"),
            "Type": str(x.get("MODULE.type_code")).replace("_MODULE", ""),
            "Cluster": str(r.get("MODULE.cluster_code")).replace("PIXEL_MODULE_", ""),
            "Assembly site": r.get("MODULE.institution_code"),
            "BM batch": short_batch_label(r["batch"]) if isinstance(r["batch"], str) else "",
            "Sensor": x.get("SENSOR_TILE_0.sensor_manufacturer"), "Vdepl (V)": iv("FW", "Vdepl_V"),
            "Now": str(r["stage_now"]).replace("MODULE/", ""), "Location": x.get("MODULE.currentLocation_code"),
            "Final grade": t,
            "Failure category": ((classify_module(blob) or "")
                                 if t in ("Not loadable", "Stuck (counted failed)") else ""),
            "FW failing tests": cut_families(blob, F.FW), "FC failing tests": cut_families(blob, F.FC),
            "Flags": flags(x.get("MODULE.flags")),
            "FW IV": fwc, "FW IV fails on": ", ".join(why), "FW site": iv("FW", "site"),
            "FW date": str(iv("FW", "date"))[:10],
            "FW leak (uA/cm2, 20 C)": iv("FW", "leak_per_area_QC2p10p5"),
            "FW breakdown (V)": iv("FW", "breakdown_V_QC2p10p5"), "FW T (C)": iv("FW", "temperature_C"),
            "FW RH (%)": iv("FW", "humidity_pct"),
            "FC IV": fcc, "FC site": iv("FC", "site"), "FC date": str(iv("FC", "date"))[:10],
            "FC leak raw (uA/cm2)": iv("FC", "leak_per_area_QC2p10p5"),
            "FC leak at 20 C (uA/cm2)": iv("FC", "leak_per_area_at_20C"),
            "FC breakdown (V)": iv("FC", "breakdown_V_QC2p10p5"), "FC T (C)": iv("FC", "temperature_C"),
            "Earlier warm IVs": "; ".join(earlier),
            "Stages with a sweep": " ".join(l for _, l in STAGES if (sn, l) in R.index and iv(l, "has_sweep")),
        })
    m = pd.DataFrame(out)
    order = {G_FAIL: 0, G_FW: 1, G_FC: 2}
    fcord = {"pass": 0, "fail": 1, "no test": 2, "no FC IV": 3}
    return m.sort_values(["Group", "FC IV", "FW leak (uA/cm2, 20 C)"],
                         key=lambda s: s.map(order).fillna(1) if s.name == "Group" else
                         (s.map(fcord) if s.name == "FC IV" else -s.replace(-999, 1e9))).reset_index(drop=True)


def write_md(m: pd.DataFrame, n_all: int) -> None:
    def leak(v):
        return "no Vop" if v == -999 else fmt(v)

    def bd(v):
        return "none" if v == -999 else ("" if v != v else f"{v:.0f}")
    t = pd.DataFrame({
        "Serial": m["Serial"], "Site": m["Assembly site"], "Batch": m["BM batch"], "Now": m["Now"],
        "Grade": m["Final grade"], "FW fails": m["FW failing tests"], "FC fails": m["FC failing tests"],
        "FW leak": m["FW leak (uA/cm2, 20 C)"].map(leak), "FW bd": m["FW breakdown (V)"].map(bd),
        "FC IV": m["FC IV"], "FC leak raw": m["FC leak raw (uA/cm2)"].map(leak),
        "FC leak 20 C": m["FC leak at 20 C (uA/cm2)"].map(fmt), "FC bd": m["FC breakdown (V)"].map(bd),
        "FC T": m["FC T (C)"].map(lambda v: fmt(v, 2)), "Earlier warm IVs": m["Earlier warm IVs"],
        "Flags": m["Flags"]})
    ct = pd.crosstab(m["Group"], m["FC IV"], margins=True, margins_name="Total")
    ft = pd.crosstab(m["Group"], m["Final grade"], margins=True, margins_name="Total")
    md = [f"# Production quads with a failing or high-leakage Final Warm IV ({len(m)} of {n_all} S0 quads)\n",
          f"Selected: FW IV fails (mqat 2.10.5), or FW leakage > {LEAK_SEL} uA/cm2 at 20 C, or FC raw cold "
          f"leakage > {LEAK_SEL} uA/cm2. "
          "Leak in uA/cm2 at Vop = Vdepl + 50 V; FW normalised to 20 C by mqat; FC raw = cold current "
          "(mqat does not normalise FC), FC 20 C = raw x mqat bulk scaling from the IV temperature. "
          "'no Vop' = broke down before Vop; bd 'none' = no breakdown in the sweep. Cut: leak <= 1.5, "
          "breakdown >= Vdepl + 70 V. Full columns (sites, dates, humidity, location, cluster) in modules.csv; "
          "sweeps in iv_sweeps.parquet / .csv, per-stage results in iv_results.csv.\n",
          "## FC IV outcome\n", ct.to_markdown(), "\n## Final grade\n", ft.to_markdown(), "\n"]
    for g, gg in t.groupby(m["Group"], sort=False):
        md += [f"## {g} ({len(gg)})\n", gg.to_markdown(index=False), "\n"]
    (OUTPUT / "modules.md").write_text("\n".join(md))


# ── plots ─────────────────────────────────────────────────────────────────────
def _bg(bg: pd.DataFrame) -> pd.DataFrame:
    c = lambda s, f: pd.to_numeric(bg[F.ivc(s, f)], errors="coerce")  # noqa: E731
    b = pd.DataFrame({"fw_code": c(F.FW, "passed_QC2p10p5"), "fc_code": c(F.FC, "passed_QC2p10p5"),
                      "fw": c(F.FW, "QC2p10p5.LEAK_PER_AREA"), "fc": c(F.FC, "QC2p10p5.LEAK_PER_AREA"),
                      "fw_bd": c(F.FW, "QC2p10p5.BREAKDOWN_VOLTAGE"), "fc_bd": c(F.FC, "QC2p10p5.BREAKDOWN_VOLTAGE"),
                      "fc_T": c(F.FC, "TEMP")})
    b["mflags"] = bg["MODULE.flags"].map(lambda v: set(flags(v).split("; ")) - {""})
    b = b[b.fw_code.isin([1, 15]) & b.fc_code.isin([1, 15])].copy()
    b["fc20"] = b.fc * normalise_factor(b.fc_T)
    return b


LO, HI_BAND = 3e-4, 60.0     # log-axis floor for 0 leakage, and the band for 'no Vop'


def _clip_leak(v: pd.Series) -> pd.Series:
    return v.where(v != -999, HI_BAND).clip(lower=LO)


def _marker_kw(fc_res: str, color: str) -> dict:
    if fc_res == "fail":
        return dict(marker="X", s=70, color=color, edgecolor="white", linewidth=0.6)
    if fc_res == "pass":
        return dict(marker="o", s=46, color=color, edgecolor="white", linewidth=0.6)
    return dict(marker="o", s=46, facecolor="none", edgecolor=color, linewidth=1.4)


def plot_leakage(m: pd.DataFrame, b: pd.DataFrame) -> None:
    """Two figures: FW vs FC raw cold leakage, and FW vs FC scaled to 20 C. Highlighted: FW IV failures and
    FW IV passes with FC raw leakage > LEAK_SEL; every other quad with a real FW and FC IV in grey."""
    have = m[m["FC IV"].isin(["pass", "fail"])].copy()
    have["hl"] = np.where(have["FW IV"] == "fail", "FW IV fail",
                          np.where((have["FC leak raw (uA/cm2)"] > LEAK_SEL) | (have["FC leak raw (uA/cm2)"] == -999),
                                   f"FW IV pass, FC raw > {LEAK_SEL}", ""))    # -999: broke down before Vop
    hl = have[have.hl != ""]
    color = {"FW IV fail": GROUP_COLOR[G_FAIL], f"FW IV pass, FC raw > {LEAK_SEL}": GROUP_COLOR[G_FW]}
    n_no = ((m["FC IV"] == "no FC IV") & (m["FW IV"] == "fail")).sum()
    bb = b[~b.index.isin(hl["Serial"])]
    for key, col, bcol, lab, title in [
            ("raw", "FC leak raw (uA/cm2)", "fc", "FC leakage, raw cold (uA/cm²)",
             "FW vs FC leakage, FC as measured (mqat does not normalise cold)"),
            ("20C", "FC leak at 20 C (uA/cm2)", "fc20", "FC leakage scaled to 20 °C (uA/cm²)",
             "FW vs FC leakage, FC scaled to 20 °C (bulk-current formula)")]:
        fig, ax = plt.subplots(figsize=(8.5, 8.6), layout="constrained")
        ax.scatter(_clip_leak(bb.fw), _clip_leak(bb[bcol]), s=9, color=GREY, lw=0,
                   label=f"Other quads with FW and FC IV ({len(bb):,})", zorder=1)
        for g in color:
            for res in ("fail", "pass"):
                rr = hl[(hl.hl == g) & (hl["FC IV"] == res)]
                if len(rr):
                    ax.scatter(_clip_leak(rr["FW leak (uA/cm2, 20 C)"]), _clip_leak(rr[col].fillna(-999)),
                               **_marker_kw(res, color[g]), zorder=3, label=f"{g}, FC IV {res} ({len(rr)})")
        ax.set(xscale="log", yscale="log", xlim=(LO / 1.5, HI_BAND * 2), ylim=(LO / 1.5, HI_BAND * 2),
               xlabel="FW leakage at 20 °C (uA/cm²)", ylabel=lab)
        ax.plot([LO, HI_BAND], [LO, HI_BAND], color="#9c9c9c", lw=1, ls="--", zorder=0)
        ax.text(2e-2, 2.6e-2, "FC = FW", color="#7a7a7a", rotation=45, fontsize=9)
        ax.axvline(LEAK_CUT, color="#555", lw=1, zorder=0)
        ax.axhline(LEAK_CUT, color="#555", lw=1, zorder=0)
        if bcol == "fc":
            ax.axhline(LEAK_SEL, color="#555", lw=0.8, ls=":", zorder=0)
            ax.text(LO * 1.1, LEAK_SEL * 1.12, f"FC raw {LEAK_SEL}", fontsize=8, color="#555")
        ax.axvspan(HI_BAND / 1.6, HI_BAND * 2, color="#f2f2f2", zorder=0)
        ax.axhspan(HI_BAND / 1.6, HI_BAND * 2, color="#f2f2f2", zorder=0)
        ax.text(HI_BAND * 1.1, LO * 1.4, "broke down before Vop", rotation=90, fontsize=8, color="#555", ha="center")
        ax.text(LO * 1.1, HI_BAND * 1.15, "broke down before Vop", fontsize=8, color="#555")
        ax.text(LEAK_CUT * 1.08, LO * 1.4, "cut 1.5", fontsize=8, color="#555")
        ax.grid(alpha=0.25, which="major")
        ax.set_title(f"{title}\nHighlighted: FW IV fail, or FW IV pass with FC raw > {LEAK_SEL} ({len(hl)} quads); "
                     f"{n_no} more FW IV failures have no FC IV.\nValues below {LO:g} drawn at {LO:g}.",
                     loc="left", fontsize=10)
        fig.legend(*ax.get_legend_handles_labels(), fontsize=8.5, loc="outside lower center", ncol=2, frameon=False)
        add_source_note(fig)
        fig.savefig(OUTPUT / f"fw_vs_fc_leakage_{key}.png", dpi=150)
        plt.close(fig)


FLAG_CLEAVE, FLAG_SOFT = {"SENSOR_CLEAVAGE"}, {"SENSOR_SOFT_BREAKDOWN", "ANOMALOUS_IV"}


def plot_leakage_flags(b: pd.DataFrame) -> None:
    """FW vs FC raw leakage for all quads with a real FW and FC IV. Colour = sensor flag (cleavage / soft breakdown or
    anomalous IV / both / none), marker = IV outcome (fail both / FW only / FC only / pass both). Grey = pass both IVs
    and none of these flags."""
    b = b.copy()
    cl = b["mflags"].map(lambda f: bool(f & FLAG_CLEAVE))
    sb = b["mflags"].map(lambda f: bool(f & FLAG_SOFT))
    b["fl"] = np.select([cl & sb, cl, sb], ["Cleavage + soft breakdown / anomalous IV", "SENSOR_CLEAVAGE",
                                            "SOFT_BREAKDOWN or ANOMALOUS_IV"], "No such flag")
    fwf, fcf = b.fw_code == 15, b.fc_code == 15
    b["iv"] = np.select([fwf & fcf, fwf, fcf], ["fail FW and FC", "fail FW only", "fail FC only"], "pass both")
    color = {"SENSOR_CLEAVAGE": "#ec4647", "SOFT_BREAKDOWN or ANOMALOUS_IV": "#257de0",
             "Cleavage + soft breakdown / anomalous IV": "#6a4ce2", "No such flag": "#3a3a3a"}
    marker = {"fail FW and FC": ("X", 80), "fail FW only": ("^", 60), "fail FC only": ("v", 60), "pass both": ("o", 40)}
    grey = (b.fl == "No such flag") & (b.iv == "pass both")
    fig, ax = plt.subplots(figsize=(8.5, 9.4), layout="constrained")
    g = b[grey]
    ax.scatter(_clip_leak(g.fw), _clip_leak(g.fc), s=9, color=GREY, lw=0,
               label=f"Pass both IVs, none of these flags ({len(g):,})", zorder=1)
    for fl, cc in color.items():
        for iv, (mk, sz) in marker.items():
            r = b[~grey & (b.fl == fl) & (b.iv == iv)]
            if len(r):
                ax.scatter(_clip_leak(r.fw), _clip_leak(r.fc), marker=mk, s=sz, color=cc, edgecolor="white",
                           linewidth=0.6, zorder=3 if iv != "pass both" else 2, label=f"{fl}, {iv} ({len(r)})")
    ax.set(xscale="log", yscale="log", xlim=(LO / 1.5, HI_BAND * 2), ylim=(LO / 1.5, HI_BAND * 2),
           xlabel="FW leakage at 20 °C (uA/cm²)", ylabel="FC leakage, raw cold (uA/cm²)")
    ax.plot([LO, HI_BAND], [LO, HI_BAND], color="#9c9c9c", lw=1, ls="--", zorder=0)
    ax.text(2e-2, 2.6e-2, "FC = FW", color="#7a7a7a", rotation=45, fontsize=9)
    ax.axvline(LEAK_CUT, color="#555", lw=1, zorder=0)
    ax.axhline(LEAK_CUT, color="#555", lw=1, zorder=0)
    ax.axhline(LEAK_SEL, color="#555", lw=0.8, ls=":", zorder=0)
    ax.text(LO * 1.1, LEAK_SEL * 1.12, f"FC raw {LEAK_SEL}", fontsize=8, color="#555")
    ax.axvspan(HI_BAND / 1.6, HI_BAND * 2, color="#f2f2f2", zorder=0)
    ax.axhspan(HI_BAND / 1.6, HI_BAND * 2, color="#f2f2f2", zorder=0)
    ax.text(HI_BAND * 1.1, LO * 1.4, "broke down before Vop", rotation=90, fontsize=8, color="#555", ha="center")
    ax.text(LO * 1.1, HI_BAND * 1.15, "broke down before Vop", fontsize=8, color="#555")
    ax.text(LEAK_CUT * 1.08, LO * 1.4, "cut 1.5", fontsize=8, color="#555")
    ax.grid(alpha=0.25, which="major")
    ax.set_title("FW vs FC leakage (FC raw cold), all quads with a real FW and FC IV\n"
                 "Colour = sensor flag, marker = IV result; grey = pass both IVs and none of these flags.\n"
                 f"Breakdown failures with leakage below the cut are inside the plot. Values below {LO:g} drawn at {LO:g}.",
                 loc="left", fontsize=10)
    fig.legend(*ax.get_legend_handles_labels(), fontsize=8, loc="outside lower center", ncol=2, frameon=False)
    add_source_note(fig)
    fig.savefig(OUTPUT / "fw_vs_fc_leakage_raw_flags.png", dpi=150)
    plt.close(fig)
    print(pd.crosstab(b.fl, b.iv, margins=True).to_string())


def plot_breakdown(m: pd.DataFrame, b: pd.DataFrame) -> None:
    NONE = 330      # where 'no breakdown observed' is drawn
    fig, ax = plt.subplots(figsize=(8, 8.2), layout="constrained")
    pos = lambda v: v.where(v != -999, NONE)  # noqa: E731
    bb = b[~b.index.isin(m["Serial"])]
    bk = bb[(bb.fw_bd != -999) | (bb.fc_bd != -999)]
    jit = np.random.default_rng(1).uniform(-6, 6, (2, len(bk)))
    ax.scatter(pos(bk.fw_bd) + jit[0], pos(bk.fc_bd) + jit[1], s=12, color=GREY, lw=0,
               label=f"Other quads with breakdown at FW or FC ({len(bk)})")
    have = m[m["FC IV"].isin(["pass", "fail"])]
    have = have[(have["FW breakdown (V)"] != -999) | (have["FC breakdown (V)"] != -999)]
    rng = np.random.default_rng(2)
    for g, gg in have.groupby("Group"):
        for res, rr in gg.groupby("FC IV"):
            j = rng.uniform(-6, 6, (2, len(rr)))
            ax.scatter(pos(rr["FW breakdown (V)"]) + j[0], pos(rr["FC breakdown (V)"]) + j[1],
                       **_marker_kw(res, GROUP_COLOR[g]), zorder=3, label=f"{g}, FC IV {res} ({len(rr)})")
    ax.plot([0, 300], [0, 300], color="#9c9c9c", lw=1, ls="--")
    ax.axvspan(NONE - 15, NONE + 15, color="#f2f2f2", zorder=0)
    ax.axhspan(NONE - 15, NONE + 15, color="#f2f2f2", zorder=0)
    ax.axvline(120, color="#555", lw=1, ls=":")
    ax.axhline(120, color="#555", lw=1, ls=":")
    ax.text(122, 4, "cut Vdepl + 70\n(120 V at Vdepl 50)", fontsize=8, color="#555")
    ticks = list(range(0, 301, 50))
    ax.set_xticks(ticks + [NONE], [str(t) for t in ticks] + ["none"])
    ax.set_yticks(ticks + [NONE], [str(t) for t in ticks] + ["none"])
    ax.set(xlim=(-10, NONE + 15), ylim=(-10, NONE + 15), xlabel="FW breakdown voltage (V)",
           ylabel="FC breakdown voltage (V)")
    ax.set_title(f"FW vs FC breakdown (modules with breakdown at one stage at least; ±6 V jitter)",
                 loc="left", fontsize=10.5)
    fig.legend(*ax.get_legend_handles_labels(), fontsize=8.5, loc="outside lower center", ncol=2, frameon=False)
    ax.grid(alpha=0.25)
    add_source_note(fig)
    fig.savefig(OUTPUT / "fw_vs_fc_breakdown.png", dpi=150)
    plt.close(fig)


def _panel(ax, sw: pd.DataFrame, row) -> None:
    for lab, d in sw.groupby("stage_short", sort=False):
        c = STAGE_COLOR.get(lab, "#9c9c9c")
        v, i = d.voltage_V.abs().values, d.current_uA.abs().values
        ax.plot(v, i, color=c, lw=1.6 if lab in ("FW", "FC") else 1.0, label=lab,
                ls="-" if lab != "FC" else "-", zorder=3 if lab in ("FW", "FC") else 2)
        if lab == "FC":
            T = np.nanmean(d.temperature_C.values) if d.temperature_C.notna().any() else np.nan
            if T == T:
                ax.plot(v, i * normalise_factor(T), color=c, lw=1, ls="--", label="FC at 20 °C")
    ax.set_yscale("log")
    ax.set_ylim(bottom=1e-3)
    ax.grid(alpha=0.25, which="major")
    fw_l, fc_l = row["FW leak (uA/cm2, 20 C)"], row["FC leak raw (uA/cm2)"]
    ax.set_title(f"{row['Serial']}  {row['Assembly site']}  {row['BM batch']}\n"
                 f"FW {row['FW IV']} ({'no Vop' if fw_l == -999 else fmt(fw_l, 2)}), "
                 f"FC {row['FC IV'].replace('no FC IV', 'none')}"
                 + (f" ({'no Vop' if fc_l == -999 else fmt(fc_l, 2)})" if fc_l == fc_l else "")
                 + f" | {row['Final grade']}", fontsize=7.5, loc="left")
    ax.tick_params(labelsize=7)


def plot_curves(m: pd.DataFrame, sw: pd.DataFrame) -> None:
    sw = sw[sw.stage_short.isin(list(STAGE_COLOR))]
    order = {lab: k for k, (_, lab) in enumerate(STAGES)}
    sw = sw.assign(_o=sw.stage_short.map(order)).sort_values(["serialNumber", "_o", "point"])
    G = {sn: d for sn, d in sw.groupby("serialNumber")}
    per = 12

    def page(rows, title):
        fig, axes = plt.subplots(3, 4, figsize=(17, 11), constrained_layout=True)
        for ax in axes.flat[len(rows):]:
            ax.axis("off")
        for ax, (_, r) in zip(axes.flat, rows.iterrows()):
            if r["Serial"] in G:
                _panel(ax, G[r["Serial"]], r)
        for ax in axes[-1]:
            ax.set_xlabel("|Bias| (V)", fontsize=8)
        for ax in axes[:, 0]:
            ax.set_ylabel("|Current| (uA)", fontsize=8)
        hs = {}
        for ax in axes.flat:
            for h, lab in zip(*ax.get_legend_handles_labels()):
                hs.setdefault(lab, h)
        keys = [k for k in list(STAGE_COLOR) + ["FC at 20 °C"] if k in hs]
        fig.legend([hs[k] for k in keys], keys, loc="lower center", ncol=len(keys), fontsize=9,
                   bbox_to_anchor=(0.5, -0.02))
        fig.suptitle(title, x=0.01, ha="left", fontsize=12)
        return fig

    with PdfPages(OUTPUT / "iv_curves.pdf") as pdf:
        for g, gg in m.groupby("Group", sort=False):
            for k in range(0, len(gg), per):
                fig = page(gg.iloc[k:k + per], f"{g}: modules {k + 1}–{min(k + per, len(gg))} of {len(gg)}. "
                           "Warm currents as measured (not normalised); FC solid = cold, dashed = scaled to 20 °C")
                pdf.savefig(fig, bbox_inches="tight")
                plt.close(fig)
    # PNG overview: FW IV failures that pass or have no FC IV (the ones that matter for dropping FW)
    sub = m[(m.Group == G_FAIL) & m["FC IV"].isin(["pass", "no FC IV"])].head(per)
    fig = page(sub, "FW IV failures that pass FC or have no FC IV (first 12; all in iv_curves.pdf)")
    fig.savefig(OUTPUT / "iv_curves_fw_fail.png", dpi=130, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    info, bg, raw = load()
    sw = sweeps(raw)
    res = results(raw)
    m = modules(info, raw, res)
    sw.to_parquet(OUTPUT / "iv_sweeps.parquet", index=False)
    sw.to_csv(OUTPUT / "iv_sweeps.csv", index=False)
    res.to_csv(OUTPUT / "iv_results.csv", index=False)
    m.to_csv(OUTPUT / "modules.csv", index=False)
    write_md(m, len(bg))
    b = _bg(bg)
    plot_leakage(m, b)
    plot_leakage_flags(b)
    plot_breakdown(m, b)
    plot_curves(m, sw)
    print(f"{len(m)} modules, {sw.groupby(['serialNumber', 'stage']).ngroups} sweeps, {len(sw):,} points")
    print(pd.crosstab(m["Group"], m["FC IV"], margins=True))
    print(pd.crosstab(m["Group"], m["Final grade"], margins=True))
    print(f"Saved to {OUTPUT}")


if __name__ == "__main__":
    main()
