"""Compare Initial Warm (IW), Final Warm (FW) and Final Cold (FC) E_SUMMARY results
for quad modules, to test whether IW/FW can be reduced and FC made the main QC.

  1. IW vs FW: per-chip parameters and configs (trims) -- same unless mechanical damage?
  2. FW vs FC: pass/fail agreement; do modules that pass FC also pass FW?
  3. Bad / disconnected pixel counts across the three stages.

Stage-specific pass/fail is read from the per-stage failure blobs
(GRADING.FAILURE.electrical.<tier>), each failure carries the stage it was
evaluated at, so the official criteria are used unchanged.

Output (output/stage_comparison/):
  iw_vs_fw_parameters.png, fw_vs_fc_passfail.png, bad_pixels_three_stages.png
  fw_fc_discrepancies.csv, iw_fw_outliers.csv
"""

from __future__ import annotations

import json
import os

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import PARQUET, add_source_note
from itkprod.paths import MODULE_GRADING, study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

CRIT = MODULE_GRADING / "examples/criteria/el_green_criteria.json"
OUT = str(OUTPUT)
STAGES = ("INITIAL_WARM", "FINAL_WARM", "FINAL_COLD")
SHORT_ST = {"INITIAL_WARM": "IW", "FINAL_WARM": "FW", "FINAL_COLD": "FC"}
SERIAL = "MODULE.serialNumber"
TYPE = "GRADING.MODULE.module_type"
STAGE_COL = "MODULE.currentStage_code"
# Per-path failure blobs list every cut a module fails under that path's
# criteria, regardless of the (exclusive) GRADE. green_electrical: <=5% bad
# pixels/chip, no CC; modules_with_cc: same but up to 2 CC/chip.
TIERS = {
    "green_electrical": "GRADING.FAILURE.electrical.green_electrical",
    "modules_with_cc": "GRADING.FAILURE.electrical.modules_with_cc",
}

# (label, E_SUMMARY name stem, per-chip suffix _1.._4, is_config)
PARAMS = [
    ("AR_VDDA_TRIM (config)", "AR_VDDA_TRIM", True),
    ("AR_VDDD_TRIM (config)", "AR_VDDD_TRIM", True),
    ("AR_IREF_TRIM (config)", "AR_IREF_TRIM", True),
    ("AR_IREF", "AR_IREF", False),
    ("ADC slope", "ADC_CALIBRATION_SLOPE", False),
    ("ADC ANAGND30", "ADC_ANAGND30_MEAN", False),
    ("SLDO VDDA", "SLDO_VDDA", False),
    ("SLDO VDDD", "SLDO_VDDD", False),
    ("VCAL med slope", "VCAL_MED_SLOPE", False),
    ("Inj. capacitance", "INJ_CAPACITANCE", False),
    ("Tuned threshold mean", "TUNING_TUNED_THRESHOLD_MEAN", False),
    ("Tuned threshold sigma", "TUNING_TUNED_THRESHOLD_SIGMA", False),
    ("Tuned noise mean", "TUNING_TUNED_NOISE_MEAN", False),
    ("Tuned ToT mean", "TUNING_TUNED_TOT_MEAN", False),
    ("Tuned TDAC mean (config)", "TUNING_TUNED_TDAC_MEAN", True),
    ("Min-health thr. mean", "MIN_HEALTH_THRESHOLD_MEAN", False),
]
PIXEL_SUMS = {  # module-level quantities summed over chips 1..4
    "Disconnected pixels": "PIXEL_FAILURE_DISCONNECTED_PIXELS",
    "Failing pixels": "PIXEL_FAILURE_FAILING_PIXELS",
    "Electrically failed": "PIXEL_FAILURE_ELECTRICALLY_FAILED",
}


def es(stage: str, name: str) -> str:
    return f"MODULE.MODULE/{stage}.E_SUMMARY.{name}"


def robust_sigma(x: np.ndarray) -> float:
    x = x[np.isfinite(x)]
    return float(1.4826 * np.median(np.abs(x - np.median(x)))) if len(x) else np.nan


def needed_columns(all_cols: set[str]) -> list[str]:
    cols = [SERIAL, TYPE, STAGE_COL, "MODULE.flags", *TIERS.values()]
    for s in STAGES:
        cols.append(es(s, "MODULE_BAD_PIXEL_NUMBER"))
        cols.append(es(s, "MODULE_DISABLED_COLUMNS_NUMBER"))
        for _, stem, _ in PARAMS:
            cols += [es(s, f"{stem}_{c}") for c in range(1, 5)]
        for stem in PIXEL_SUMS.values():
            cols += [es(s, f"{stem}_{c}") for c in range(1, 5)]
    return [c for c in dict.fromkeys(cols) if c in all_cols]


def chip_matrix(df: pd.DataFrame, stage: str, stem: str) -> np.ndarray | None:
    cs = [es(stage, f"{stem}_{c}") for c in range(1, 5)]
    if not all(c in df.columns for c in cs):
        return None
    return df[cs].apply(pd.to_numeric, errors="coerce").to_numpy()


def stage_failures(blob, stage: str) -> list[str]:
    """Failure keys evaluated at `stage` (excluding data-unavailable)."""
    if not isinstance(blob, str) or len(blob) < 3:
        return []
    out = []
    for key, d in json.loads(blob).items():
        if d.get("stage") == f"MODULE/{stage}" and d.get("reason") != "data_unavailable":
            out.append(key)
    return out


def bounds_for(crit: dict, stem: str, layer: str):
    for test, v in crit.items():
        if isinstance(v, dict) and stem in v:
            p = v[stem]
            if layer in p:
                p = p[layer]
            return p.get("sel")
    return None


# ---------------------------------------------------------------------------
# 1. IW vs FW
# ---------------------------------------------------------------------------
def part1(q: pd.DataFrame, crit: dict) -> None:
    both = q[q[es("INITIAL_WARM", "MODULE_BAD_PIXEL_NUMBER")].notna()
             & q[es("FINAL_WARM", "MODULE_BAD_PIXEL_NUMBER")].notna()].copy()
    print(f"\n{'='*78}\n1. Initial Warm vs Final Warm — {len(both)} quads with both\n{'='*78}")
    layer = both[TYPE].map({"L1_quad": "LOne", "L2_quad": "LTwo"}).to_numpy()

    sns.set_theme(style="whitegrid", context="notebook")
    fig, axes = plt.subplots(4, 4, figsize=(20, 18), constrained_layout=True)
    rows = []
    for ax, (label, stem, is_cfg) in zip(axes.ravel(), PARAMS):
        a = chip_matrix(both, "INITIAL_WARM", stem)
        b = chip_matrix(both, "FINAL_WARM", stem)
        if a is None or b is None:
            ax.set_visible(False)
            continue
        m = np.isfinite(a) & np.isfinite(b)
        x, y = a[m], b[m]
        d = y - x
        cl = lambda v: np.clip(v, *np.percentile(v, [0.2, 99.8]))
        r = np.corrcoef(cl(x), cl(y))[0, 1] if len(x) > 2 else np.nan   # outlier-clipped
        ni = ~np.isclose(x, y, rtol=1e-6, atol=0)
        sig_ni = robust_sigma(d[ni]) if ni.sum() > 10 else np.nan
        same = float(np.mean(np.isclose(x, y, rtol=1e-6, atol=0)))
        # pass/fail agreement vs official window (per chip)
        agree = np.nan
        lay = np.repeat(layer[:, None], 4, axis=1)[m]
        lo_hi = [bounds_for(crit, stem, L) for L in ("LOne", "LTwo")]
        if all(lh is not None for lh in lo_hi):
            lo = np.where(lay == "LOne", lo_hi[0][0], lo_hi[1][0])
            hi = np.where(lay == "LOne", lo_hi[0][1], lo_hi[1][1])
            pa, pb = (x >= lo) & (x <= hi), (y >= lo) & (y <= hi)
            agree = float(np.mean(pa == pb))
        rows.append(dict(param=label, n=int(m.sum()), r=r, median_diff=float(np.median(d)),
                         sigma_diff=robust_sigma(d), sigma_nonident=sig_ni, frac_identical=same, passfail_agree=agree))
        lo_, hi_ = np.percentile(np.r_[x, y], [0.2, 99.8])
        pad = 0.05 * (hi_ - lo_) if hi_ > lo_ else 1.0
        lim = [lo_ - pad, hi_ + pad]
        inside = (x >= lim[0]) & (x <= lim[1]) & (y >= lim[0]) & (y <= lim[1])
        if len(np.unique(np.r_[x, y])) <= 40:   # discrete (trims): bubble plot of counts
            pts, cnt = np.unique(np.c_[x[inside], y[inside]], axis=0, return_counts=True)
            ax.scatter(pts[:, 0], pts[:, 1], s=20 + 600 * np.sqrt(cnt / cnt.max()), c=cnt,
                       cmap="viridis", norm=matplotlib.colors.LogNorm(), alpha=0.8)
        else:
            ax.hexbin(x[inside], y[inside], gridsize=40, bins="log", cmap="viridis", mincnt=1,
                      extent=(lim[0], lim[1], lim[0], lim[1]))
        ax.plot(lim, lim, "r--", lw=1)
        ax.set_xlim(lim); ax.set_ylim(lim)
        ax.set_xlabel("Initial Warm"); ax.set_ylabel("Final Warm")
        txt = f"r={r:.3f}\nmedian Δ={np.median(d):.3g}\nσΔ={robust_sigma(d):.3g}"
        if is_cfg:
            txt += f"\nidentical: {100*same:.0f}%"
        if np.isfinite(agree):
            txt += f"\nsame pass/fail: {100*agree:.1f}%"
        ax.text(0.03, 0.97, txt, transform=ax.transAxes, va="top", fontsize=10,
                bbox=dict(boxstyle="round", fc="white", alpha=0.85))
        ax.set_title(label)
    fig.suptitle(f"Initial Warm vs Final Warm, per chip ({len(both)} quads)", fontsize=18)
    add_source_note(fig)
    fig.savefig(f"{OUT}/iw_vs_fw_parameters.png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    tbl = pd.DataFrame(rows)
    print(tbl.to_string(index=False, float_format=lambda v: f"{v:.4g}"))

    # Outliers: bad-pixel jump between IW and FW -- mechanical damage?
    bp_i = pd.to_numeric(both[es("INITIAL_WARM", "MODULE_BAD_PIXEL_NUMBER")], errors="coerce")
    bp_f = pd.to_numeric(both[es("FINAL_WARM", "MODULE_BAD_PIXEL_NUMBER")], errors="coerce")
    both["_dbp"] = bp_f - bp_i
    sig = robust_sigma(both["_dbp"].to_numpy())
    thr = max(5 * sig, 50)
    both["_outlier"] = both["_dbp"].abs() > thr
    dd = (pd.to_numeric(both[es("FINAL_WARM", "MODULE_DISABLED_COLUMNS_NUMBER")], errors="coerce")
          - pd.to_numeric(both[es("INITIAL_WARM", "MODULE_DISABLED_COLUMNS_NUMBER")], errors="coerce"))
    both["_ddis"] = dd
    expl = both["_outlier"] & (dd.abs() >= 0.8 * both["_dbp"].abs())
    print(f"  of {int(both['_outlier'].sum())} bad-pixel outliers, {int(expl.sum())} "
          f"({100*expl.sum()/max(int(both['_outlier'].sum()),1):.0f}%) are explained by a change in disabled columns "
          f"(|Δdisabled px| >= 0.8|Δbad px|); increases {int((both['_outlier'] & (both['_dbp']>0)).sum())}, "
          f"decreases {int((both['_outlier'] & (both['_dbp']<0)).sum())}")
    flags = both["MODULE.flags"].apply(lambda f: [x for x in list(f) if "BAD" in x] if f is not None and not isinstance(f, float) else [])
    both["_bad_flags"] = flags.apply(lambda l: ",".join(l))
    both["_has_bad_flag"] = both["_bad_flags"] != ""
    both["_ug"] = both[STAGE_COL].isin(["MODULE/UNHAPPY", "MODULE/GRAVEYARD"])
    print(f"\nBad-pixel change IW→FW: median {both['_dbp'].median():.1f}, robust σ {sig:.1f}; "
          f"|Δ| > {thr:.0f} pixels flags {int(both['_outlier'].sum())} modules "
          f"({100*both['_outlier'].mean():.1f}%)")
    print(pd.crosstab(both["_outlier"].map({True: "outlier", False: "normal"}),
                      [both["_has_bad_flag"].map({True: "has BAD_* flag", False: "no BAD flag"})]).to_string())
    print(pd.crosstab(both["_outlier"].map({True: "outlier", False: "normal"}),
                      both["_ug"].map({True: "Unhappy/Graveyard", False: "other"})).to_string())
    both[both["_outlier"]][[SERIAL, TYPE, STAGE_COL, "_dbp", "_bad_flags"]].to_csv(
        f"{OUT}/iw_fw_outliers.csv", index=False)


# ---------------------------------------------------------------------------
# 2. FW vs FC
# ---------------------------------------------------------------------------
def part2(q: pd.DataFrame) -> None:
    both = q[q[es("FINAL_WARM", "MODULE_BAD_PIXEL_NUMBER")].notna()
             & q[es("FINAL_COLD", "MODULE_BAD_PIXEL_NUMBER")].notna()].copy()
    print(f"\n{'='*78}\n2. Final Warm vs Final Cold — {len(both)} quads with both\n{'='*78}")
    sns.set_theme(style="whitegrid", context="notebook")
    fig, axes = plt.subplots(2, 3, figsize=(20, 11), constrained_layout=True,
                             gridspec_kw=dict(width_ratios=[1, 1, 1.6]))
    disc_rows = []
    for row, (tier, col) in enumerate(TIERS.items()):
        fw_f = both[col].apply(lambda b: stage_failures(b, "FINAL_WARM"))
        fc_f = both[col].apply(lambda b: stage_failures(b, "FINAL_COLD"))
        both[f"_fw_pass_{tier}"] = fw_f.apply(len) == 0
        both[f"_fc_pass_{tier}"] = fc_f.apply(len) == 0
        fw_p, fc_p = both[f"_fw_pass_{tier}"], both[f"_fc_pass_{tier}"]
        n_fc = int(fc_p.sum())
        both_p = int((fw_p & fc_p).sum())
        fc_only = int((~fw_p & fc_p).sum())     # pass FC, fail FW
        fw_only = int((fw_p & ~fc_p).sum())     # pass FW, fail FC
        none_ = int((~fw_p & ~fc_p).sum())
        print(f"\n[{tier}]  stage-specific electrical pass/fail (official criteria)")
        print(f"  pass FC: {n_fc}  → of those pass FW: {both_p} ({100*both_p/max(n_fc,1):.1f}%), "
              f"FAIL FW: {fc_only} ({100*fc_only/max(n_fc,1):.1f}%)")
        print(f"  pass FW: {int(fw_p.sum())}  → of those pass FC: {both_p} ({100*both_p/max(int(fw_p.sum()),1):.1f}%), "
              f"FAIL FC: {fw_only} ({100*fw_only/max(int(fw_p.sum()),1):.1f}%)")
        print(f"  both pass {both_p} | pass FC only {fc_only} | pass FW only {fw_only} | both fail {none_}")
        cm = np.array([[both_p, fw_only], [fc_only, none_]])
        ax = axes[row, 0]
        sns.heatmap(cm, annot=True, fmt="d", cmap="Blues", cbar=False, ax=ax, annot_kws=dict(size=18),
                    xticklabels=["pass FC", "fail FC"], yticklabels=["pass FW", "fail FW"])
        ax.set_title(f"{tier}\n(FW × FC, {len(both)} quads)")
        ax.grid(False)

        # why do FC-pass modules fail FW / FW-pass modules fail FC
        def tally(mask, fails):
            c = {}
            for fl in fails[mask]:
                for k in fl:
                    k2 = k.split(".E_SUMMARY.")[-1] if ".E_SUMMARY." in k else k.split("/")[-1]
                    c[k2] = c.get(k2, 0) + 1
            return pd.Series(c).sort_values(ascending=False)
        t_fw = tally(~fw_p & fc_p, fw_f)
        t_fc = tally(fw_p & ~fc_p, fc_f)
        print("  FW failures among FC-passing modules:", dict(t_fw.head(8)))
        print("  FC failures among FW-passing modules:", dict(t_fc.head(8)))
        ax = axes[row, 1]
        ax.axis("off")
        lines = [f"Pass FC: {n_fc}", f"  also pass FW: {both_p} ({100*both_p/max(n_fc,1):.1f}%)",
                 f"  fail FW:      {fc_only} ({100*fc_only/max(n_fc,1):.1f}%)", "",
                 f"Pass FW: {int(fw_p.sum())}", f"  also pass FC: {both_p} ({100*both_p/max(int(fw_p.sum()),1):.1f}%)",
                 f"  fail FC:      {fw_only} ({100*fw_only/max(int(fw_p.sum()),1):.1f}%)"]
        ax.text(0.0, 0.95, "\n".join(lines), va="top", family="monospace", fontsize=15)
        ax = axes[row, 2]
        top = pd.concat([t_fw.head(7).rename(lambda k: f"FW: {k}"),
                         t_fc.head(7).rename(lambda k: f"FC: {k}")])
        if len(top):
            top.iloc[::-1].plot.barh(ax=ax, color=["#4C72B0" if k.startswith("FC") else "#DD8452" for k in top.index[::-1]])
        ax.set_title("What fails in the 'disagreeing' modules\n(FW: FC-passing modules failing FW; FC: FW-passing modules failing FC)")
        ax.set_xlabel("Number of modules")
        ax.grid(axis="y", visible=False)
        for kind, mask, fails in (("pass FC / fail FW", ~fw_p & fc_p, fw_f), ("pass FW / fail FC", fw_p & ~fc_p, fc_f)):
            sub = both[mask]
            for sn, st, fl in zip(sub[SERIAL], sub[STAGE_COL], fails[mask]):
                disc_rows.append(dict(tier=tier, kind=kind, serial=sn, stage=st, failures="; ".join(fl)))
    fig.suptitle("Final Warm vs Final Cold: electrical pass/fail agreement", fontsize=18)
    add_source_note(fig)
    fig.savefig(f"{OUT}/fw_vs_fc_passfail.png", dpi=130, bbox_inches="tight")
    plt.close(fig)
    pd.DataFrame(disc_rows).to_csv(f"{OUT}/fw_fc_discrepancies.csv", index=False)


# ---------------------------------------------------------------------------
# 3. Bad pixels at the three stages
# ---------------------------------------------------------------------------
def module_quantity(df: pd.DataFrame, stage: str, label: str) -> pd.Series:
    if label == "Bad pixels":
        return pd.to_numeric(df[es(stage, "MODULE_BAD_PIXEL_NUMBER")], errors="coerce")
    m = chip_matrix(df, stage, PIXEL_SUMS[label])
    if m is None:
        return pd.Series(np.nan, index=df.index)
    return pd.Series(np.nansum(m, axis=1), index=df.index).where(np.isfinite(m).any(axis=1))


def part3(q: pd.DataFrame) -> None:
    three = q[q[[es(s, "MODULE_BAD_PIXEL_NUMBER") for s in STAGES]].notna().all(axis=1)].copy()
    print(f"\n{'='*78}\n3. Pixel counts across IW / FW / FC — {len(three)} quads with all three\n{'='*78}")
    labels = ["Bad pixels", "Disconnected pixels", "Failing pixels"]
    sns.set_theme(style="whitegrid", context="notebook")
    fig, axes = plt.subplots(len(labels), 4, figsize=(22, 5.2 * len(labels)), constrained_layout=True)
    colors = {"INITIAL_WARM": "#4C72B0", "FINAL_WARM": "#DD8452", "FINAL_COLD": "#55A868"}
    for row, label in enumerate(labels):
        vals = {s: module_quantity(three, s, label) for s in STAGES}
        ok = pd.concat(vals.values(), axis=1).notna().all(axis=1)
        v = {s: vals[s][ok].to_numpy() for s in STAGES}
        print(f"\n{label} (n={int(ok.sum())})")
        for s in STAGES:
            print(f"  {SHORT_ST[s]}: mean {v[s].mean():8.1f}  median {np.median(v[s]):7.1f}  "
                  f"p90 {np.percentile(v[s], 90):8.1f}  p99 {np.percentile(v[s], 99):9.1f}")
        for a, b in (("INITIAL_WARM", "FINAL_WARM"), ("FINAL_WARM", "FINAL_COLD"), ("INITIAL_WARM", "FINAL_COLD")):
            d = v[b] - v[a]
            print(f"  {SHORT_ST[b]}−{SHORT_ST[a]}: median {np.median(d):6.1f}, mean {d.mean():7.1f}, "
                  f"|Δ|≤10: {100*np.mean(np.abs(d) <= 10):.1f}%, Δ>100: {int((d > 100).sum())}, Δ<−100: {int((d < -100).sum())}, "
                  f"r={np.corrcoef(v[a], v[b])[0, 1]:.3f}")
        if label == "Bad pixels":
            for thr, nm in ((7373, "old green limit 7373 (1.2%)"), (30720, "module 5% limit 30720 (new green cap)")):
                pa = {st: v[st] <= thr for st in STAGES}
                print(f"  pass @ {nm}: IW {pa['INITIAL_WARM'].mean()*100:.1f}%  FW {pa['FINAL_WARM'].mean()*100:.1f}%  "
                      f"FC {pa['FINAL_COLD'].mean()*100:.1f}%")
                for a, b in (("INITIAL_WARM", "FINAL_WARM"), ("FINAL_WARM", "FINAL_COLD"), ("INITIAL_WARM", "FINAL_COLD")):
                    agree = np.mean(pa[a] == pa[b])
                    print(f"    {SHORT_ST[a]} vs {SHORT_ST[b]}: same pass/fail {agree*100:.1f}%  "
                          f"(pass {SHORT_ST[b]} & fail {SHORT_ST[a]}: {int((pa[b] & ~pa[a]).sum())}, "
                          f"pass {SHORT_ST[a]} & fail {SHORT_ST[b]}: {int((pa[a] & ~pa[b]).sum())})")
        # scatter panels
        for ax, (a, b) in zip(axes[row, :3], (("INITIAL_WARM", "FINAL_WARM"), ("FINAL_WARM", "FINAL_COLD"), ("INITIAL_WARM", "FINAL_COLD"))):
            ax.scatter(v[a] + 1, v[b] + 1, s=10, alpha=0.3, color="#333333")
            mx = max(v[a].max(), v[b].max()) + 1
            ax.plot([1, mx], [1, mx], "r--", lw=1)
            if label == "Bad pixels":
                for thr in (7373, 30720):
                    ax.axvline(thr + 1, color="gray", ls=":", lw=1); ax.axhline(thr + 1, color="gray", ls=":", lw=1)
            ax.set_xscale("log"); ax.set_yscale("log")
            ax.set_xlabel(f"{label} at {SHORT_ST[a]} (+1)"); ax.set_ylabel(f"{label} at {SHORT_ST[b]} (+1)")
            r = np.corrcoef(v[a], v[b])[0, 1]
            ax.set_title(f"{SHORT_ST[a]} vs {SHORT_ST[b]}  (r={r:.3f})")
        ax = axes[row, 3]
        for s in STAGES:
            xs = np.sort(v[s])
            ax.step(xs + 1, np.arange(1, len(xs) + 1) / len(xs), where="post", color=colors[s], label=SHORT_ST[s], lw=2)
        ax.set_xscale("log"); ax.set_xlabel(f"{label} (+1)"); ax.set_ylabel("Cumulative fraction of modules")
        ax.set_title(f"{label}: cumulative distribution"); ax.legend()
    fig.suptitle(f"Pixel counts at Initial Warm / Final Warm / Final Cold ({len(three)} quads with all three stages)", fontsize=18)
    add_source_note(fig)
    fig.savefig(f"{OUT}/bad_pixels_three_stages.png", dpi=130, bbox_inches="tight")
    plt.close(fig)


def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    import pyarrow.parquet as pq
    all_cols = set(pq.read_schema(PARQUET).names)
    df = pd.read_parquet(PARQUET, columns=needed_columns(all_cols))
    q = df[df[TYPE].isin(["L1_quad", "L2_quad"])].copy()
    print(f"Quads: {len(q)}  (parquet: {PARQUET})")
    with open(CRIT) as f:
        crit = json.load(f)
    part1(q, crit)
    part2(q)
    part3(q)


if __name__ == "__main__":
    main()
