"""Can a Final Cold IV cut (absolute, or relative to the last earlier warm IV) replace the Final Warm IV?

Population: S0 production quads (fw_data.load) with a real IV (code 1 / 15) at both FW and FC.
Reference ("truth"): the FW IV result (mqat 2.10.5). Every candidate procedure flags modules using only
information available without FW: the FC IV and the earlier warm IVs (IW, post-parylene warm, unmasking,
thermal cycles; latest one before FC = "baseline").

Leakage is recomputed from the sweeps, because the exported LEAK_PER_AREA / LEAK_CURRENT are rounded to 0.001
(a typical cold quad draws 0.001-0.06 uA in total): |I| interpolated at Vop = Vdepl + 50 V (Vdepl from
SENSOR_TILE_0.V_FULLDEPL, default 50 V as in mqat), divided by the mqat sensor area (L2 15.92, L1 15.76 cm2).
Warm stages are normalised to 20 C point by point (mqat normalise_current); FC is kept raw ("FC raw") and also
scaled to 20 C ("FC20"). The recomputation is checked against the exported values (printed + in the note).
Breakdown voltages are mqat's (QC2p10p5.BREAKDOWN_VOLTAGE).

Each procedure is read two ways:
- as a cut (flagged = fail): cost = FW-pass modules flagged that are loadable now;
- as a trigger for a warm IV retest: cost = number of retests; nothing lost.

Outputs (output/final_warm/iv_procedure/): procedures.csv / procedures.md (scan table + recommendation inputs),
missed.csv (FW IV failures each procedure misses), module_iv_metrics.csv (per-module numbers),
fc_cut_0p2_modules.csv / .md (every quad failing the FC IV at a 0.2 uA/cm2 raw leakage cut, with warm IVs, status, flags,
source scans), fc_cut_0p2_new_modules.csv (the ones that pass the FC IV today, grouped),
scan.png (caught vs extra flagged per procedure family), fc_vs_baseline.png.

Run: PYTHONPATH=src python3 studies/final_warm/fw_iv_procedure.py
"""
from __future__ import annotations

import sys
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

sys.path.insert(0, str(Path(__file__).parent))
import fw_data as F  # noqa: E402
import fw_iv_modules as M  # noqa: E402
from fw_iv_modules import normalise_factor  # noqa: E402
from itkprod.grading import TIER_COLS, add_source_note, classify_module, load_quads, short_batch_label  # noqa: E402
from itkprod.paths import study_output  # noqa: E402

OUTPUT = study_output(__file__) / "iv_procedure"
OUTPUT.mkdir(parents=True, exist_ok=True)
AREA = {"L1_QUAD_MODULE": 15.76, "OUTER_SYSTEM_QUAD_MODULE": 15.92}
WARM = [F.IW, F.PPW, F.UNM, F.TC]
SHORT = {F.IW: "IW", F.PPW: "PPW", F.UNM: "UNM", F.TC: "TC", F.FW: "FW", F.FC: "FC"}
CUT = 1.5
NOISE = 0.003   # uA/cm2 raw: below this an FC sweep is at the noise floor (bias likely not applied / tiny current)


def arr(v):
    try:
        a = np.asarray(v, dtype=float)
    except (TypeError, ValueError):
        return None
    return a if a.ndim == 1 and a.size > 1 else None


def leak_at_vop(V, I, T, Tm, vop, area, warm) -> tuple[float, float]:
    """(leakage per area at Vop, mean T); NaN if the sweep does not reach Vop. Warm: normalised to 20 C."""
    if V is None or I is None:
        return np.nan, np.nan
    n = min(len(V), len(I))
    V, I = np.abs(V[:n]), np.abs(I[:n])
    if T is not None and len(T) >= n and np.isfinite(T[:n]).all():
        T = T[:n]
    else:
        T = np.full(n, Tm if Tm == Tm else 20.0)
    if np.nanmax(V) < vop - 1:
        return np.nan, float(np.nanmean(T))
    if warm:
        I = I * normalise_factor(T)
    k = int(np.argmax(V >= vop - 1e-6)) if (V >= vop - 1e-6).any() else n - 1
    lo = max(k - 1, 0)
    i = np.interp(vop, V[lo:k + 1], I[lo:k + 1]) if V[k] != V[lo] else I[k]
    return float(i / area), float(np.nanmean(T))


def load() -> pd.DataFrame:
    D = F.load()
    q = D["q"]
    sch = set(pq.read_schema(F.RAW).names)
    cols = ["MODULE.serialNumber", "MODULE.type_code", "SENSOR_TILE_0.V_FULLDEPL", "MODULE.flags"]
    cols += [F.es(st, f"PIXEL_FAILURE_{f}_{c}") for st in (F.FW, F.FC) for c in F.CHIPS
             for f in ("SOURCE_SCAN_DONE", "DISCONNECTED_BUMPS_SOURCE_SCAN", "DISCONNECTED_BUMPS_XTALK_SCAN")]
    cols += [F.es(st, "PIXEL_FAILURE_ANALYSIS_MEASUREMENT_DATE_1") for st in (F.FW, F.FC)]
    for st in WARM + [F.FW, F.FC]:
        cols += [F.ivc(st, f"IV_ARRAY_{a}") for a in ("voltage", "current", "temperature")]
        cols += [F.ivc(st, f) for f in ("passed_QC2p10p5", "QC2p10p5.LEAK_PER_AREA", "QC2p10p5.BREAKDOWN_VOLTAGE",
                                        "TEMP", "MEASUREMENT_DATE", "institution_code")]
    raw = pq.read_table(F.RAW, columns=[c for c in cols if c in sch],
                        filters=[("MODULE.serialNumber", "in", list(q.index))]).to_pandas()
    raw = raw.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    allq = load_quads()[1].drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    rows = []
    for sn, r in raw.iterrows():
        vd = abs(pd.to_numeric(r.get("SENSOR_TILE_0.V_FULLDEPL"), errors="coerce"))
        vd = vd if 0 < vd < 200 else 50.0
        area = AREA.get(r["MODULE.type_code"], 15.92)
        o = {"sn": sn, "type": r["MODULE.type_code"], "vop": vd + 50, "vbd_cut": vd + 70}
        for st in WARM + [F.FW, F.FC]:
            s = SHORT[st]
            g = lambda f: r.get(F.ivc(st, f))  # noqa: E731
            code = pd.to_numeric(g("passed_QC2p10p5"), errors="coerce")
            o[f"{s}_code"] = code
            if code not in (1, 15):
                continue
            Tm = pd.to_numeric(g("TEMP"), errors="coerce")
            lpa, T = leak_at_vop(arr(g("IV_ARRAY_voltage")), arr(g("IV_ARRAY_current")),
                                 arr(g("IV_ARRAY_temperature")), Tm, vd + 50, area, warm=(st != F.FC))
            o[f"{s}_lpa"] = lpa
            o[f"{s}_T"] = T if T == T else Tm
            o[f"{s}_exp"] = pd.to_numeric(g("QC2p10p5.LEAK_PER_AREA"), errors="coerce")
            o[f"{s}_vbd"] = pd.to_numeric(g("QC2p10p5.BREAKDOWN_VOLTAGE"), errors="coerce")
            o[f"{s}_t"] = pd.to_datetime(g("MEASUREMENT_DATE"), utc=True, errors="coerce", format="ISO8601")
            o[f"{s}_site"] = g("institution_code")
        rows.append(o)
    d = pd.DataFrame(rows).set_index("sn")
    d["FC20"] = d["FC_lpa"] * normalise_factor(d["FC_T"])
    # baseline: latest real warm IV (IW / PPW / UNM / TC) before the FC IV
    best_t = pd.Series(pd.NaT, index=d.index, dtype="datetime64[ns, UTC]")
    for k in ("lpa", "vbd", "code", "stage", "exp"):
        d[f"base_{k}"] = np.nan if k != "stage" else None
    for st in WARM:
        s = SHORT[st]
        if f"{s}_t" not in d:
            continue
        ok = d[f"{s}_code"].isin([1, 15]) & d[f"{s}_t"].notna() & (d[f"{s}_t"] < d["FC_t"]) & \
            (best_t.isna() | (d[f"{s}_t"] > best_t))
        best_t = best_t.where(~ok, d[f"{s}_t"])
        for k in ("lpa", "vbd", "code", "exp"):
            d.loc[ok, f"base_{k}"] = d.loc[ok, f"{s}_{k}"]
        d.loc[ok, "base_stage"] = s
    d["any_earlier_warm_fail"] = False
    for st in WARM:
        s = SHORT[st]
        d["any_earlier_warm_fail"] |= (d[f"{s}_code"] == 15) & (d[f"{s}_t"] < d["FC_t"]).fillna(False)
    d["fc_after_fw"] = d["FC_t"] > d["FW_t"]
    d["now"] = allq["MODULE.currentStage_code"].reindex(d.index)
    for cat in ("loadable", "electrical_loadable_nonel_no_requirements"):
        d[cat] = allq[TIER_COLS[cat]].reindex(d.index) == 1
    d["stuck"] = allq[F.STUCK_COL].reindex(d.index).fillna(False).astype(bool)
    # module info for the tables
    d["site"] = q["MODULE.institution_code"].reindex(d.index)
    d["batch"] = q["batch"].reindex(d.index).map(lambda b: short_batch_label(b) if isinstance(b, str) else "")
    d["mod_flags"] = raw["MODULE.flags"].reindex(d.index).map(M.flags)
    d["blob"] = q[F.BLOB].reindex(d.index)
    for st, s in ((F.FW, "FW"), (F.FC, "FC")):
        done = sum((raw.get(F.es(st, f"PIXEL_FAILURE_SOURCE_SCAN_DONE_{c}")) == True).astype(int)  # noqa: E712
                   for c in F.CHIPS)
        d[f"{s}_src_chips"] = done.reindex(d.index)
        for k, f in (("src", "SOURCE_SCAN"), ("xt", "XTALK_SCAN")):
            v = pd.concat([pd.to_numeric(raw.get(F.es(st, f"PIXEL_FAILURE_DISCONNECTED_BUMPS_{f}_{c}")),
                                         errors="coerce").where(lambda z: z >= 0) for c in F.CHIPS], axis=1) \
                .sum(axis=1, min_count=1)    # over the chips that have the scan
            d[f"{s}_disc_{k}"] = v.reindex(d.index)
        d[f"{s}_pfa_date"] = raw.get(F.es(st, "PIXEL_FAILURE_ANALYSIS_MEASUREMENT_DATE_1")).reindex(d.index) \
            .astype(str).str[:10].replace({"None": "", "nan": ""})
    g = allq.reindex(d.index)[list(TIER_COLS.values())].assign(in_denom=D["denom"].reindex(d.index).values,
                                                                stuck=d["stuck"])
    d["grade"] = g.apply(M.tier, axis=1)
    return d


def procedures(d: pd.DataFrame) -> list[tuple[str, str, pd.Series]]:
    """(family, label, flag) for every candidate procedure."""
    fc_fail = d.FC_code == 15
    base = d.base_lpa
    ratio = d.FC20 / base.clip(lower=1e-3)        # FC scaled to 20 C over the baseline warm leakage
    earlier = d.any_earlier_warm_fail
    bd_new = (d.FC_vbd > 0) & ~(d.base_vbd > 0)     # breakdown at FC, none at the baseline
    P = [("Reference", "A: FC IV as now (raw leak <= 1.5, Vbd >= Vdepl+70)", fc_fail),
         ("Reference", "E: A or any earlier warm IV failed", fc_fail | earlier)]
    for x in (0.02, 0.05, 0.1, 0.2, 0.3, 0.5, 1.0):
        P.append(("B: FC raw > x", f"B: A or FC raw > {x}", fc_fail | (d.FC_lpa > x)))
    for y in (1.5, 3, 5, 10, 20):
        P.append(("C: FC at 20 C > y", f"C: A or FC20 > {y}", fc_fail | (d.FC20 > y)))
    for k in (3, 10, 30, 100):
        for m in (0.02, 0.05):
            P.append(("D: FC20 / baseline > k", f"D: A or (FC20/baseline > {k} and FC raw > {m})",
                      fc_fail | ((ratio > k) & (d.FC_lpa > m))))
    P.append(("Reference", "H: A or new breakdown at FC (none at baseline)", fc_fail | bd_new))
    for x in (0.05, 0.1, 0.2):
        P.append(("F: combined", f"F: A or earlier warm fail or FC raw > {x}", fc_fail | earlier | (d.FC_lpa > x)))
    for x in (0.05, 0.1):
        P.append(("F: combined", f"F: A or earlier warm fail or (FC20/baseline > 10 and FC raw > {x})",
                  fc_fail | earlier | ((ratio > 10) & (d.FC_lpa > x))))
    sanity = (d.FC_lpa < NOISE) & (d.base_lpa > 0.1)     # FC sweep at the noise floor, baseline clearly above
    P.append(("Reference", f"S: FC sanity only (FC raw < {NOISE} while baseline > 0.1): repeat FC IV", sanity))
    for y in (5, 10):
        P.append(("G: + FC sanity check", f"G: A or FC20 > {y} or FC sanity", fc_fail | (d.FC20 > y) | sanity))
    P.append(("G: + FC sanity check", "G: A or FC raw > 0.2 or FC sanity", fc_fail | (d.FC_lpa > 0.2) | sanity))
    return P


def evaluate(d: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    truth = d.FW_code == 15
    nT = int(truth.sum())
    rows, missed = [], []
    for fam, lab, f in procedures(d):
        f = f.fillna(False).astype(bool)
        extra = f & ~truth
        rows.append({"Family": fam, "Procedure": lab, "Flagged": int(f.sum()),
                     "FW IV fails caught": int((f & truth).sum()), "of": nT,
                     "FW-pass flagged": int(extra.sum()),
                     "of which already FC IV fail": int((extra & (d.FC_code == 15)).sum()),
                     "of which loadable now": int((extra & d.loadable).sum()),
                     "of which loadable no non-el.": int((extra & d.electrical_loadable_nonel_no_requirements).sum()),
                     "Retest rate (%)": 100 * f.sum() / len(d)})
        for sn in d.index[truth & ~f]:
            missed.append({"Procedure": lab, "Serial": sn})
    return pd.DataFrame(rows), pd.DataFrame(missed)


FC_TIGHT = 0.2   # uA/cm2 raw: tightened FC leakage cut studied in fc_cut_0p2_modules


def fc_tight_table(d: pd.DataFrame) -> pd.DataFrame:
    """Every quad with a real FC IV that fails it at a cut of FC raw leakage <= FC_TIGHT (or fails it now)."""
    x = d[d.FC_code.isin([1, 15])]
    x = x[(x.FC_lpa > FC_TIGHT) | (x.FC_code == 15)].copy()

    def lk(v, exp):
        return "no Vop" if (v != v and exp == -999) else ("" if v != v else f"{v:.3g}")

    def bd(v):
        return "" if v != v else ("none" if v == -999 else f"{v:.0f}")
    t = pd.DataFrame({
        "Serial": x.index, "Site": x.site.values, "Batch": x.batch.values,
        "FC IV now": x.FC_code.map({1: "pass", 15: "FAIL"}).values,
        "New at 0.2": ((x.FC_code == 1) & (x.FC_lpa > FC_TIGHT)).map({True: "yes", False: ""}).values,
        "FC raw leak": [lk(a, b) for a, b in zip(x.FC_lpa, x.FC_exp)],
        "FC T": x.FC_T.round(0).values, "FC bd": x.FC_vbd.map(bd).values, "FC site": x.FC_site.values,
        "FW IV": x.FW_code.map({1: "pass", 15: "FAIL"}).fillna("none").values,
        "FW leak": [lk(a, b) for a, b in zip(x.FW_lpa, x.FW_exp)], "FW bd": x.FW_vbd.map(bd).values,
        "Earlier warm": [("" if s is None or s != s else f"{s} {'FAIL' if c == 15 else 'pass'} "
                          f"{lk(l, e)}" + (f", bd {v:.0f}" if v == v and v > 0 else ""))
                         for s, c, l, e, v in zip(x.base_stage, x.base_code, x.base_lpa, x.base_exp, x.base_vbd)],
        "Now": x.now.str.replace("MODULE/", "").values, "Grade": x.grade.values,
        "Category": [(classify_module(b) or "") if g in ("Not loadable", "Stuck (counted failed)") else ""
                     for b, g in zip(x.blob, x.grade)],
        "Other FW failures": [", ".join(f for f in M.cut_families(b, F.FW).split(", ") if f != "IV")
                              for b in x.blob],
        "Other FC failures": [", ".join(f for f in M.cut_families(b, F.FC).split(", ") if f != "IV")
                              for b in x.blob],
        "Flags": x["mod_flags"].values,
        "FC source scan (chips)": x.FC_src_chips.values, "FC disconnected, source scan": x.FC_disc_src.values,
        "FC disconnected, crosstalk": x.FC_disc_xt.values, "FC pixel failure analysis date": x.FC_pfa_date.values,
        "FC IV date": x.FC_t.dt.strftime("%Y-%m-%d").values,
        "FW source scan (chips)": x.FW_src_chips.values, "FW disconnected, source scan": x.FW_disc_src.values,
        "FW disconnected, crosstalk": x.FW_disc_xt.values, "FW IV date": x.FW_t.dt.strftime("%Y-%m-%d").values,
        "BM batch": x.batch.values})
    t["Group"] = np.where(t["FW IV"] == "FAIL", "FW IV fail",
                          np.where(t.Grade.isin(["Green", "Loadable", "Loadable, no non-el. req.",
                                                 "Open (not through QC)"]),
                                   "FW IV pass, loadable or open", "FW IV pass, not loadable (other reasons)"))
    for c in ("Other FW failures", "Other FC failures"):
        t[c] = t[c].replace("pass", "")
    order = {"yes": 0, "": 1}
    return t.sort_values(["New at 0.2", "FW IV", "Serial"], key=lambda s: s.map(order) if s.name == "New at 0.2"
                         else s).reset_index(drop=True)


def plots(d: pd.DataFrame, t: pd.DataFrame) -> None:
    truth = d.FW_code == 15
    fig, ax = plt.subplots(figsize=(9.5, 6.5), layout="constrained")
    t = t[~t.Procedure.str.startswith("S:")]          # catches none; in the table only
    col = {"B: FC raw > x": "#257de0", "C: FC at 20 C > y": "#f47230", "D: FC20 / baseline > k": "#00b894",
           "F: combined": "#6a4ce2", "G: + FC sanity check": "#ec4647", "Reference": "#3a3a3a"}
    for fam, g in t.groupby("Family", sort=False):
        g = g.sort_values("FW-pass flagged")
        ls = "-" if fam.startswith(("B", "C")) else "none"
        ax.plot(g["FW-pass flagged"], g["FW IV fails caught"], marker="o", ls=ls, color=col[fam], label=fam, ms=7)
        if fam.startswith(("B", "C")):
            for _, r in g.iterrows():
                ax.annotate(r.Procedure.split(">")[-1].strip(), (r["FW-pass flagged"], r["FW IV fails caught"]),
                            textcoords="offset points", xytext=(4, -10), fontsize=7.5, color=col[fam])
    for _, r in t[t.Family == "Reference"].iterrows():
        ax.annotate(r.Procedure.split(":")[0], (r["FW-pass flagged"], r["FW IV fails caught"]),
                    textcoords="offset points", xytext=(5, 4), fontsize=9)
    ax.axhline(truth.sum(), color="#9c9c9c", ls="--", lw=1)
    ax.text(2.2, truth.sum() + 0.15, f"all {truth.sum()} FW IV failures with an FC IV", fontsize=8.5, color="#555")
    ax.set_ylim(17, truth.sum() + 1)
    ax.set_xscale("symlog", linthresh=10)
    ax.set(xlabel=f"FW-pass modules flagged (of {(~truth).sum():,})", ylabel="FW IV failures caught")
    ax.set_title(f"FC-based procedures vs the FW IV ({len(d):,} quads with a real FW and FC IV)", loc="left",
                 fontsize=11)
    ax.legend(fontsize=9, loc="lower right")
    ax.grid(alpha=0.25)
    add_source_note(fig)
    fig.savefig(OUTPUT / "scan.png", dpi=150)
    plt.close(fig)

    fig, axes = plt.subplots(1, 2, figsize=(14, 6.4), layout="constrained")
    ok = d.FC_lpa.notna()
    for ax, x, xl in [(axes[0], d.base_lpa, "Baseline warm leakage at 20 °C (latest of IW / PPW / UNM / TC)"),
                      (axes[1], d.FW_lpa, "FW leakage at 20 °C")]:
        y = d.FC_lpa.clip(lower=1e-5)
        xx = x.clip(lower=1e-5)
        m0 = ok & ~truth
        ax.scatter(xx[m0], y[m0], s=6, color="#c4c4c4", lw=0, label=f"FW IV pass ({m0.sum():,})")
        for res, mk in [(1, "o"), (15, "X")]:
            m = ok & truth & (d.FC_code == res)
            ax.scatter(xx[m], y[m], s=55, marker=mk, color="#f47230", edgecolor="white", lw=0.5,
                       label=f"FW IV fail, FC IV {'pass' if res == 1 else 'fail'} ({m.sum()})", zorder=3)
        ax.set(xscale="log", yscale="log", xlabel=xl, ylabel="FC raw leakage (uA/cm²), from the sweep",
               xlim=(5e-6, 100), ylim=(5e-6, 100))
        ax.axhline(CUT, color="#555", lw=1)
        ax.axhline(0.1, color="#555", lw=0.8, ls=":")
        ax.axvline(CUT, color="#555", lw=1)
        ax.grid(alpha=0.25)
    xs = np.logspace(-5, 2, 10)
    f25 = 1 / normalise_factor(-15)
    for k, ls in [(1, "--"), (10, ":")]:
        axes[0].plot(xs, xs * f25 * k, color="#9c9c9c", ls=ls, lw=1)
        axes[0].text(3e1, 3e1 * f25 * k * 1.6, f"FC20 = {k}× baseline\n(at −15 °C)", fontsize=8, color="#7a7a7a",
                     ha="right")
    axes[0].set_title("FC raw vs the last warm IV before FC (what is known without FW)", loc="left", fontsize=11)
    axes[1].set_title("FC raw vs FW (all recomputed from the sweeps)", loc="left", fontsize=11)
    axes[1].legend(fontsize=9, loc="lower right", title="FC sweeps reaching Vop", title_fontsize=9)
    add_source_note(fig)
    fig.savefig(OUTPUT / "fc_vs_baseline.png", dpi=150)
    plt.close(fig)


def main() -> None:
    d = load()
    # check of the sweep recomputation against the exported (rounded) values where they are meaningful
    chk = []
    for s in ("IW", "FW", "FC"):
        m = (d[f"{s}_exp"] > 0.05) & d[f"{s}_lpa"].notna()
        r = d.loc[m, f"{s}_lpa"] / d.loc[m, f"{s}_exp"]
        chk.append(f"{s}: n={m.sum()}, recomputed/exported median {r.median():.3f}, "
                   f"within 10% {100 * r.between(0.9, 1.1).mean():.0f}%")
    print("\n".join(chk))
    P = d[d.FW_code.isin([1, 15]) & d.FC_code.isin([1, 15])].copy()
    t, missed = evaluate(P)
    noise = P[(P.FC_lpa < NOISE) & (P.FW_lpa > 0.1)]
    no_fc = d[(d.FW_code == 15) & ~d.FC_code.isin([1, 15])]
    t.round(2).to_csv(OUTPUT / "procedures.csv", index=False)
    cols = ["FW_lpa", "FW_vbd", "FW_site", "FC_lpa", "FC20", "FC_vbd", "FC_T", "FC_site", "base_stage", "base_lpa",
            "base_vbd", "any_earlier_warm_fail", "fc_after_fw", "now"]
    miss = missed.merge(P[cols], left_on="Serial", right_index=True)
    miss.to_csv(OUTPUT / "missed.csv", index=False)
    d.drop(columns=[c for c in d if c.endswith("_t")] + ["blob"]).to_csv(OUTPUT / "module_iv_metrics.csv")
    ft = fc_tight_table(d)
    ft.to_csv(OUTPUT / "fc_cut_0p2_modules.csv", index=False)
    new = ft[ft["New at 0.2"] == "yes"]
    gord = {"FW IV fail": 0, "FW IV pass, not loadable (other reasons)": 1, "FW IV pass, loadable or open": 2}
    new.sort_values(["Group", "Serial"], key=lambda s: s.map(gord) if s.name == "Group" else s) \
        .drop(columns=["New at 0.2", "FC IV now"]).pipe(lambda z: z[["Group"] + [c for c in z if c != "Group"]]) \
        .to_csv(OUTPUT / "fc_cut_0p2_new_modules.csv", index=False)
    md_cols = [c for c in ft.columns if not c.startswith(("FC source", "FC disconnected", "FC pixel", "FC IV date",
                                                           "FW source", "FW disconnected", "FW IV date", "BM batch",
                                                           "Group"))]
    new, ft = new[md_cols], ft[md_cols]
    (OUTPUT / "fc_cut_0p2_modules.md").write_text(
        f"# Quads failing the FC IV with the leakage cut at {FC_TIGHT} uA/cm2 raw ({len(ft)}; {len(new)} new)\n\n"
        "Leakage in uA/cm2 at Vop recomputed from the sweeps (FC raw cold; FW and earlier warm at 20 C); "
        "bd = mqat breakdown (V), 'none' = no breakdown; 'no Vop' = broke down before Vop. Earlier warm = latest "
        "IW / PPW / UNM / TC IV before FC. Other failures = failing test families at that stage (yellow electrical "
        "path), 'missing data' = not measured.\n\n"
        f"## New failures at {FC_TIGHT} (pass the FC IV today): {len(new)}\n\n"
        + new.drop(columns="New at 0.2").to_markdown(index=False)
        + f"\n\n## Already failing the FC IV today: {len(ft) - len(new)}\n\n"
        + ft[ft["New at 0.2"] != "yes"].drop(columns="New at 0.2").to_markdown(index=False) + "\n")
    plots(P, t)
    truth = P.FW_code == 15
    md = [f"# Final Cold based IV procedures vs the Final Warm IV\n",
          f"{len(P):,} production quads with a real FW and FC IV; {int(truth.sum())} fail the FW IV. "
          f"{len(no_fc)} more FW IV failures have no FC IV and cannot be scored. Leakage recomputed from the sweeps "
          f"at Vop (FW / baseline normalised to 20 C; FC raw, FC20 = scaled to 20 C). Baseline = latest real warm IV "
          f"(IW / PPW / UNM / TC) before FC: {P.base_stage.value_counts().to_dict()}.\n",
          "Recomputation check vs exported mqat values (> 0.05): " + "; ".join(chk) + "\n",
          f"FC sweeps at the noise floor (FC raw < {NOISE}) although FW > 0.1: {len(noise)} "
          f"({noise.FC_site.value_counts().to_dict()}).\n",
          "## Scan\n", t.drop(columns="Family").round(1).to_markdown(index=False), "\n",
          "## FW IV failures missed by A (FC IV as now)\n",
          miss[miss.Procedure.str.startswith("A:")].drop(columns="Procedure").round(3).to_markdown(index=False), "\n"]
    (OUTPUT / "procedures.md").write_text("\n".join(md))
    pd.set_option("display.width", 250)
    print(t.drop(columns="Family").round(1).to_string(index=False))
    print("\nMissed by A:\n", miss[miss.Procedure.str.startswith("A:")].round(3).to_string(index=False))
    print(f"\nnoise-floor FC: {len(noise)}; FW fail no FC IV: {len(no_fc)}")
    print(f"Saved to {OUTPUT}")


if __name__ == "__main__":
    main()
