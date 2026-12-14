"""Anomaly scores for OS-quad IV sweeps and modules, checked against the sensor flags (step 2 of the IV study).

Input: output/iv/iv_sweeps.parquet, iv_modules.parquet, iv_points.parquet (iv_data.py). Sweeps with a
data-quality flag (dq: few points, stops before Vop at low current, not biased, mostly zeros) are left out of the
scores and listed separately. Noisy warm sweeps (iv_data `noisy`, a setup effect) only get the mag and stop scores.

Sweep-level components (each turned into an upper-tail score s = -log10(fraction of sweeps at least as extreme),
so components are comparable; s = 2 means 1 sweep in 100):
- mag:    log10 I(Vop) (last-point current for a compliance stop) relative to the median of the same site and stage (robust z, MAD). Site-relative because
          sites differ by up to ~15x at Final Cold (cold-box temperature; most sites record a nominal -15 C).
- shape:  warm sweeps only (cold currents are near the instrument floor, shape is noise). log10 I on the 10-200 V
          grid minus its 50-100 V mean, minus the site/stage median shape; score = PCA reconstruction error
          beyond the first 3 components plus the robust distance along them.
- ohmic:  linear rise of I above depletion relative to I(Vop) (warm).
- jump:   largest current jump between neighbouring points above depletion (warm).
- mag_abs: warm only, log10 I(Vop) at 20 C relative to all sweeps of the stage (not site-relative): catches
          modules that are high everywhere at a site that flags high currents.
- stop:   how far below 200 V the sweep ends (compliance / breakdown), if it ends before 195 V.
Module-level change components:
- grow:   largest later warm I(Vop) (UNM, PPW, TC, FW, REC, Load FW, 20 C) relative to Initial Warm.
- cold:   Final Cold I(Vop) relative to the latest earlier warm I(Vop), relative to the site median ratio.
Module score = largest component score over its sweeps; `driver` names it. `anomalous` = top 3% of module scores.
`pattern` (from the per-stage sweep scores): degrades after IW (a later sweep stops / current grows), IW only and
normal after parylene, high at >= 2 warm stages, cold only, one stage.

Validation: the sensor flags (SENSOR_CLEAVAGE, SENSOR_SOFT_BREAKDOWN, ANOMALOUS_IV) are noisy labels: flag rates
differ ~10x between sites. Reported: AUC per score, fraction flagged among the top-k, flag vs anomaly rate per site.

Outputs (output/iv/): module_scores.csv (all modules, components, flags, grade), anomaly_summary.md,
anomaly_enrichment.png, anomaly_sites.png, anomaly_top_unflagged.png / _top_flagged.png / _flagged_low.png / _unflagged_low.png
(IV curves of the top-30 unflagged / flagged modules and the 30 flagged / unflagged modules with the lowest scores),
anomaly_persistent_loadable.png (anomalous at >= 2 warm stages and loadable now: mostly the knee class),
anomaly_degrades_unflagged.png, anomaly_knee.png (knee at every full warm sweep, >= 2 of them; 30 spread
over the knee strength). All IV grids share the axes XLIM / YLIM.

Run: PYTHONPATH=src python3 studies/iv/iv_anomaly.py
"""
from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from itkprod.paths import study_output

OUTPUT = study_output(__file__)
WARM = ["IW", "UNM", "PPW", "TC", "FW", "REC", "Load FW"]
COLD = ["FC", "Load FC"]
LATER_WARM = ["UNM", "PPW", "TC", "FW", "REC", "Load FW"]
GRID_COLS = [f"g{v:03d}" for v in range(10, 201, 10)]
NORM_COLS = ["g050", "g060", "g070", "g080", "g090", "g100"]
MIN_GROUP = 30          # sweeps per (site, stage) for a site-relative reference; else the stage
N_PC = 3
FLAGS = ["SENSOR_CLEAVAGE", "SENSOR_SOFT_BREAKDOWN", "ANOMALOUS_IV"]
SWEEP_COMPONENTS = ["mag", "mag_abs", "shape", "ohmic", "jump", "stop"]
COMPONENTS = SWEEP_COMPONENTS + ["grow", "cold"]
ANOM_Q = 0.97           # "anomalous" = module score in the top 3%
HIGH, NORMAL = 2.0, 1.3  # per-sweep score: high = 1 in 100, normal = below 1 in 20
STAGE_COLOR = {"IW": "#00b894", "UNM": "#ee7fac", "PPW": "#f2a600", "TC": "#6a4ce2", "FW": "#f47230",
               "FC": "#257de0", "REC": "#008a17", "Load FW": "#ec4647", "Load FC": "#0e3d7e"}
XLIM, YLIM = (0, 205), (1e-6, 20)   # same axes on every IV plot (uA/cm2; compliance ~6-10 uA/cm2)
KNEE = 1.0              # log10 I(200 V) / I(Vdepl) above this = knee (typical 0.1)
INK, MUTED, GRID_INK = "#222222", "#6b6b6b", "#e6e6e6"


def robust_z(x: pd.Series, groups: pd.Series) -> pd.Series:
    """(x - median) / (1.4826 MAD) within each group of >= MIN_GROUP values, else within all values."""
    x = x.astype(float)
    big = groups.map(groups.value_counts()) >= MIN_GROUP
    key = groups.where(big, "__all__")
    med = x.groupby(key).transform("median")
    mad = (x - med).abs().groupby(key).transform("median") * 1.4826
    mad = mad.where(mad > 0, (x - x.median()).abs().median() * 1.4826)
    return (x - med) / mad


def tail_score(x: pd.Series) -> pd.Series:
    """-log10 of the fraction of finite values >= x (upper tail); NaN stays NaN."""
    v = x.astype(float)
    ok = v.notna()
    r = v[ok].rank(method="max", ascending=False)        # 1 = largest
    out = pd.Series(np.nan, index=x.index)
    out[ok] = -np.log10(r / ok.sum())
    return out


def shape_scores(w: pd.DataFrame) -> pd.Series:
    """PCA anomaly score of warm sweep shapes (site/stage-median subtracted)."""
    g = w[GRID_COLS].astype(float)
    g = g.ffill(axis=1)                                   # early stop: hold the last value (stop scores it)
    shape = g.sub(g[NORM_COLS].mean(axis=1), axis=0)
    ok = shape.notna().all(axis=1)
    shape = shape[ok]
    key = (w.loc[ok, "site"] + "|" + w.loc[ok, "stage"])
    big = key.map(key.value_counts()) >= MIN_GROUP
    key = key.where(big, w.loc[ok, "stage"])
    resid = shape - shape.groupby(key).transform("median")
    X = resid.values
    mu = np.median(X, axis=0)
    U, S, Vt = np.linalg.svd(X - mu, full_matrices=False)
    P = (X - mu) @ Vt[:N_PC].T
    recon = ((X - mu) - P @ Vt[:N_PC]) ** 2
    mad = np.median(np.abs(P - np.median(P, axis=0)), axis=0) * 1.4826
    d2 = ((P / mad) ** 2).sum(axis=1)
    re = recon.sum(axis=1)
    score = re / np.median(re) + d2 / np.median(d2)
    expl = S[:N_PC] ** 2 / (S ** 2).sum()
    print(f"shape PCA: {len(X)} warm sweeps, first {N_PC} PCs explain {expl.round(3)}")
    return pd.Series(score, index=shape.index)


def patterns(s: pd.DataFrame, comp: pd.DataFrame) -> pd.Series:
    """Rough pattern per module from its per-stage sweep scores (high >= 1 in 100, normal < 1 in 20)."""
    out = {}
    for sn, d in s.groupby("sn"):
        sc = dict(zip(d["stage"], d["sweep_score"]))
        stop = dict(zip(d["stage"], d["stop"] > 0))
        high = [st for st, v in sc.items() if v >= HIGH]
        later = [st for st in sc if st in LATER_WARM]
        c = comp.loc[sn]
        if any(stop.get(st) for st in later + COLD) or (c["grow"] >= HIGH):
            out[sn] = "degrades after IW (later compliance / current growth)"
        elif high == ["IW"] and later and all(sc[st] < NORMAL for st in later):
            out[sn] = "IW only, normal after parylene"
        elif len([st for st in high if st not in COLD]) >= 2:
            out[sn] = "at >= 2 warm stages"
        elif high and all(st in COLD for st in high) or c["cold"] >= HIGH:
            out[sn] = "cold only"
        elif high:
            out[sn] = f"one stage ({high[0]}), no later warm test" if not later or high[0] != "IW" else \
                f"one stage ({high[0]})"
        else:
            out[sn] = "no high sweep"
    return pd.Series(out)


def auc(score, y) -> float:
    s = pd.Series(score, dtype=float)
    y = pd.Series(y, dtype=bool, index=s.index)
    s = s.fillna(s.min() - 1 if s.notna().any() else 0)
    r = s.rank()
    n1, n0 = y.sum(), (~y).sum()
    return float((r[y].sum() - n1 * (n1 + 1) / 2) / (n1 * n0)) if n1 and n0 else np.nan


def main() -> None:
    s = pd.read_parquet(OUTPUT / "iv_sweeps.parquet")
    m = pd.read_parquet(OUTPUT / "iv_modules.parquet")
    s["site"] = s["site"].fillna("?")
    dq = s[s["dq"]]
    s = s[~s["dq"]].copy()
    s["warm"] = s["stage"].isin(WARM)
    grp = s["site"] + "|" + s["stage"]
    big = grp.map(grp.value_counts()) >= MIN_GROUP
    grp = grp.where(big, s["stage"])

    # sweep components
    s["z_mag"] = robust_z(np.log10(s["i_ref"].clip(lower=1e-7)), grp)
    clean = s["warm"] & ~s["noisy"]
    s["z_ohmic"] = robust_z(s["ohmic_rel"], grp).where(clean)
    s["z_jump"] = robust_z(np.log10(s["max_jump10"].clip(lower=1)), grp).where(clean)
    s["shape_raw"] = shape_scores(s[clean])
    s["stop_depth"] = (200 - s["vmax"]).where(s["vmax"] < 195, 0.0)
    s["mag"] = tail_score(s["z_mag"])
    # warm currents are at 20 C, so their absolute level is comparable across sites (per stage)
    s["mag_abs"] = s[s["warm"]].groupby("stage")["i20_ref"].transform(lambda x: tail_score(np.log10(x.clip(lower=1e-7))))
    s["ohmic"] = tail_score(s["z_ohmic"])
    s["jump"] = tail_score(s["z_jump"])
    s["shape"] = tail_score(s["shape_raw"])
    s["stop"] = tail_score(s["stop_depth"])

    # module change components
    piv = s.pivot_table(index="sn", columns="stage", values="i20_ref", aggfunc="first")
    pdate = s.pivot_table(index="sn", columns="stage", values="date", aggfunc="first")
    later = piv[[c for c in LATER_WARM if c in piv]].max(axis=1)
    ch = pd.DataFrame(index=piv.index)
    ch["log_grow"] = np.log10(later / piv["IW"])
    # cold vs latest earlier warm (by date)
    warm_cols = [c for c in ["IW", "UNM", "PPW", "TC", "FW"] if c in piv]
    last_warm = pd.Series(np.nan, index=piv.index)
    best = pd.Series(pd.NaT, index=piv.index, dtype="datetime64[ns, UTC]")
    for c in warm_cols:
        newer = pdate[c].notna() & (pdate[c] <= pdate["FC"]) & (best.isna() | (pdate[c] > best))
        last_warm[newer], best[newer] = piv.loc[newer, c], pdate.loc[newer, c]
    fc = s[s["stage"] == "FC"].set_index("sn")
    ch["log_cold"] = np.log10(fc["i_ref"].reindex(piv.index) / last_warm)
    fc_site = fc["site"].reindex(piv.index).fillna("?")
    ch["z_cold"] = robust_z(ch["log_cold"], fc_site)
    ch["grow"] = tail_score(ch["log_grow"])
    ch["cold"] = tail_score(ch["z_cold"])

    # module score
    comp = s.groupby("sn")[SWEEP_COMPONENTS].max()
    comp = comp.join(ch[["grow", "cold", "log_grow", "log_cold"]], how="outer")
    arg_stage = {}
    for c in SWEEP_COMPONENTS:
        t = s[s[c].notna()].sort_values(c, ascending=False).drop_duplicates("sn")
        arg_stage[c] = t.set_index("sn")["stage"]
    comp["score"] = comp[COMPONENTS].max(axis=1)
    comp["driver"] = comp[COMPONENTS].fillna(-1).idxmax(axis=1)
    comp["driver_stage"] = [arg_stage[d].get(sn, "") if d in arg_stage else ("IW→later" if d == "grow" else "FC/warm")
                            for sn, d in zip(comp.index, comp["driver"])]
    comp["stages"] = s.groupby("sn")["stage"].apply(lambda x: " ".join(x))
    wk = s[s["warm"] & ~s["noisy"] & (s["vmax"] >= 195)]
    comp["knee"] = wk.groupby("sn")["rise_vdepl_200"].median()
    comp["knee_stages"] = wk.groupby("sn")["rise_vdepl_200"].apply(lambda x: int((x > KNEE).sum()))
    comp["knee_frac"] = wk.groupby("sn")["rise_vdepl_200"].apply(lambda x: (x > KNEE).mean())
    s["sweep_score"] = s[SWEEP_COMPONENTS].max(axis=1)
    comp["pattern"] = patterns(s, comp)
    out = m.join(comp, how="inner").sort_values("score", ascending=False)
    out["rank"] = np.arange(1, len(out) + 1)
    out["tier"] = np.select([~out["in_denom"], out["stuck"], out["loadable"], out["loadable_nonel"]],
                            ["open", "stuck", "loadable", "loadable no non-el"], "not loadable")
    dq_list = dq.groupby("sn")["stage"].apply(lambda x: " ".join(x))
    out["dq_stages"] = dq_list.reindex(out.index).fillna("")
    out["anomalous"] = out["score"] >= out["score"].quantile(ANOM_Q)
    keep = ["rank", "score", "anomalous", "pattern", "driver", "driver_stage", *COMPONENTS, "log_grow", "log_cold", "cluster", "site",
            "knee", "knee_stages", "knee_frac", "batch", "flags", *FLAGS, "any_sensor_flag", "stage_now", "tier", "graveyard", "stages", "dq_stages"]
    out[keep].round(3).to_csv(OUTPUT / "module_scores.csv", index_label="serial")

    summary(out, s, dq)
    plot_enrichment(out)
    plot_sites(out)
    pts = pd.read_parquet(OUTPUT / "iv_points.parquet")
    un = out[~out["any_sensor_flag"]].head(30)
    fl = out[out["any_sensor_flag"]].head(30)
    low = out[out["any_sensor_flag"]].sort_values("score").head(30)
    plot_curves(un, pts, "Highest-scoring modules without a sensor flag", "anomaly_top_unflagged.png")
    plot_curves(fl, pts, "Highest-scoring flagged modules", "anomaly_top_flagged.png")
    plot_curves(low, pts, "Flagged modules with the lowest anomaly scores", "anomaly_flagged_low.png")
    # reference: what a normal module looks like (unflagged, IW + FW + FC sweeps, no data-quality issue)
    ok = out[~out["any_sensor_flag"] & out["dq_stages"].fillna("").eq("") & out["score"].notna()
             & out["stages"].fillna("").str.contains(r"\bIW\b") & out["stages"].fillna("").str.contains(r"\bFW\b")
             & out["stages"].fillna("").str.contains(r"\bFC\b")]
    # the lowest scores overall are all HR (most modules, very uniform): take the lowest 2 per site, sites by size
    ok = ok.sort_values("score")
    sites = ok["site"].value_counts().index[:15]
    ref = pd.concat([ok[ok["site"] == st].head(2) for st in sites])
    plot_curves(ref, pts, f"Unflagged modules with the lowest anomaly scores, 2 per site (15 largest sites; IW + FW + "
                f"FC, no data-quality issue)", "anomaly_unflagged_low.png")
    kn = out[(out["knee_stages"] >= 2) & (out["knee_frac"] == 1)].sort_values("knee")
    print(f"knee (log10 I(200)/I(Vdepl) > {KNEE} at every full warm sweep, >= 2 sweeps): {len(kn)} modules, "
          f"{int(kn['any_sensor_flag'].sum())} flagged, {int(kn['tier'].str.startswith('loadable').sum())} loadable")
    pick = kn.iloc[np.unique(np.linspace(0, len(kn) - 1, min(30, len(kn))).round().astype(int))] if len(kn) else kn
    plot_curves(pick, pts, f"Knee: current rises > 10x from Vdepl to 200 V at every warm stage ({len(kn)} modules; "
                "30 shown, spread from the mildest to the strongest knee)", "anomaly_knee.png")
    an = out[out["anomalous"]]
    plot_curves(an[(an["pattern"] == "at >= 2 warm stages") & an["tier"].str.startswith("loadable")].head(30), pts,
                "Anomalous at >= 2 warm stages, loadable now", "anomaly_persistent_loadable.png")
    plot_curves(an[an["pattern"].str.startswith("degrades") & ~an["any_sensor_flag"]].head(30), pts,
                "Degrades after IW, no sensor flag", "anomaly_degrades_unflagged.png")


def summary(out: pd.DataFrame, s: pd.DataFrame, dq: pd.DataFrame) -> None:
    n, nf = len(out), int(out["any_sensor_flag"].sum())
    lines = [f"# IV anomaly scores, OS production quads\n",
             f"{n} modules with at least one usable IV sweep ({len(s)} sweeps; {len(dq)} sweeps with a data-quality "
             f"flag left out). {nf} modules ({nf / n:.1%}) carry a sensor flag.\n",
             "## AUC against the flags (0.5 = random)\n",
             "| Score | any flag | " + " | ".join(FLAGS) + " | Graveyard |", "|---" * (len(FLAGS) + 3) + "|"]
    for c in ["score"] + COMPONENTS:
        a = [auc(out[c], out["any_sensor_flag"])] + [auc(out[c], out[f]) for f in FLAGS] + \
            [auc(out[c], out["graveyard"])]
        lines.append(f"| {c} | " + " | ".join(f"{x:.2f}" for x in a) + " |")
    lines += ["\n## Flagged fraction among the top-k modules\n", "| top k | flagged | Graveyard | loadable now |",
              "|---|---|---|---|"]
    for k in (25, 50, 100, 200, 500):
        t = out.head(k)
        lines.append(f"| {k} | {t['any_sensor_flag'].mean():.0%} | {t['graveyard'].mean():.0%} | "
                     f"{t['tier'].str.startswith('loadable').mean():.0%} |")
    lines.append(f"| all {n} | {out['any_sensor_flag'].mean():.1%} | {out['graveyard'].mean():.1%} | "
                 f"{out['tier'].str.startswith('loadable').mean():.0%} |")
    top = out.head(200)
    lines += ["\n## Top 200: what drives the score\n", top.groupby(["driver", "any_sensor_flag"]).size()
              .unstack(fill_value=0).rename(columns={False: "unflagged", True: "flagged"}).to_markdown(),
              "\n## Top 200, unflagged, by current status\n",
              top[~top["any_sensor_flag"]]["tier"].value_counts().to_frame("modules").to_markdown(),
              f"\n## Anomalous modules (top {1 - ANOM_Q:.0%}, score >= {out['score'].quantile(ANOM_Q):.2f}) by pattern\n",
              anomalous_table(out),
              "\n## Flagged modules with a low score (below the median)\n",
              f"{int((out['any_sensor_flag'] & (out['rank'] > n / 2)).sum())} of {nf} flagged modules score below "
              "the median; by flag:",
              out[out["any_sensor_flag"] & (out["rank"] > n / 2)][FLAGS].sum().to_frame("modules").to_markdown()]
    md = "\n".join(lines) + "\n"
    (OUTPUT / "anomaly_summary.md").write_text(md)
    print(md)


def anomalous_table(out: pd.DataFrame) -> str:
    a = out[out["anomalous"]]
    t = a.groupby("pattern").agg(modules=("score", "size"), flagged=("any_sensor_flag", "sum"),
                                 graveyard=("graveyard", "sum"),
                                 loadable_now=("tier", lambda x: x.str.startswith("loadable").sum()),
                                 open=("tier", lambda x: (x == "open").sum()))
    t.loc["all"] = t.sum()
    return t.sort_values("modules", ascending=False).to_markdown()


def _style(ax) -> None:
    ax.grid(color=GRID_INK, lw=0.6)
    ax.set_axisbelow(True)
    for sp in ("top", "right"):
        ax.spines[sp].set_visible(False)
    for sp in ("left", "bottom"):
        ax.spines[sp].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelcolor=INK)


def plot_enrichment(out: pd.DataFrame) -> None:
    fig, ax = plt.subplots(figsize=(8, 5))
    ks = np.arange(10, 1001, 10)
    base = out["any_sensor_flag"].mean()
    colors = {"score": "#222222", "mag": "#257de0", "mag_abs": "#f2a600", "shape": "#6a4ce2", "ohmic": "#f47230", "stop": "#00b894",
              "grow": "#ee7fac", "cold": "#0e3d7e"}
    for c, col in colors.items():
        o = out.sort_values(c, ascending=False)["any_sensor_flag"].values
        ax.plot(ks, [o[:k].mean() * 100 for k in ks], color=col, lw=2.5 if c == "score" else 1.6,
                label="module score (max)" if c == "score" else c)
    ax.axhline(base * 100, color=MUTED, ls="--", lw=1.2, label=f"random ({base:.1%})")
    ax.set_xlabel("top-k modules by score")
    ax.set_ylabel("% with a sensor flag")
    ax.set_title("Sensor-flagged modules among the highest IV anomaly scores", color=INK, loc="left")
    ax.set_ylim(0, None)
    _style(ax)
    ax.legend(frameon=False, ncol=2)
    fig.savefig(OUTPUT / "anomaly_enrichment.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_sites(out: pd.DataFrame) -> None:
    thr = out["score"].quantile(0.97)
    g = out.groupby("site").agg(n=("score", "size"), flag=("any_sensor_flag", "mean"),
                                anom=("score", lambda x: (x >= thr).mean()))
    g = g[g["n"] >= 50].sort_values("flag", ascending=False)
    fig, ax = plt.subplots(figsize=(10, 4.5))
    x = np.arange(len(g))
    ax.bar(x - 0.2, g["flag"] * 100, 0.38, color="#f47230", label="sensor flag", edgecolor="white", lw=1)
    ax.bar(x + 0.2, g["anom"] * 100, 0.38, color="#257de0", label="top 3% anomaly score", edgecolor="white", lw=1)
    ax.set_xticks(x, [f"{s}\n(n={n})" for s, n in zip(g.index, g["n"])], rotation=60, ha="right", fontsize=8)
    ax.set_ylabel("% of the site's modules")
    ax.set_title("Sensor-flag rate vs anomaly rate by assembly site (sites with >= 50 modules)", color=INK,
                 loc="left")
    _style(ax)
    ax.legend(frameon=False)
    fig.savefig(OUTPUT / "anomaly_sites.png", dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_curves(sel: pd.DataFrame, pts: pd.DataFrame, title: str, name: str) -> None:
    p = pts[pts["sn"].isin(sel.index)]
    nc = 6
    nr = int(np.ceil(len(sel) / nc))
    fig, axes = plt.subplots(nr, nc, figsize=(3.0 * nc, 2.4 * nr), sharex=True, sharey=True, squeeze=False)
    axes = np.atleast_1d(axes).ravel()
    for ax, (sn, r) in zip(axes, sel.iterrows()):
        for st, d in p[p["sn"] == sn].groupby("stage"):
            ax.plot(d["V"], d["I_per_area"].clip(lower=YLIM[0]), color=STAGE_COLOR.get(st, MUTED), lw=1.4, label=st)
        ax.set_yscale("log")
        ax.set_xlim(*XLIM)
        ax.set_ylim(*YLIM)
        fl = "/".join(f.replace("SENSOR_", "").replace("_", " ").lower() for f in FLAGS if r[f]) or "no flag"
        extra = f" · knee {r['knee']:.1f}" if "knee" in r and r["knee"] == r["knee"] else ""
        ax.set_title(f"#{r['rank']} {sn[-8:]} {r['site']}\n{r['driver']} ({r['driver_stage']}) · {fl} · {r['tier']}{extra}",
                     fontsize=7, color=INK, loc="left")
        ax.tick_params(labelsize=7, colors=MUTED, labelcolor=INK)
        ax.grid(color=GRID_INK, lw=0.5)
        ax.legend(fontsize=5.5, frameon=False, loc="lower right", ncol=2)
    for ax in axes[len(sel):]:
        ax.axis("off")
    fig.supxlabel("bias voltage |V| (V)")
    fig.supylabel("|I| per area as measured (µA/cm²)")
    fig.suptitle(title, x=0.01, ha="left", color=INK)
    fig.tight_layout()
    fig.savefig(OUTPUT / name, dpi=130, bbox_inches="tight")
    plt.close(fig)


if __name__ == "__main__":
    main()
