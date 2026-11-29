"""How often quad modules are electrically tested more than once at Initial Warm,
Final Warm and Final Cold.

The export keeps only the latest E_SUMMARY per stage, so repeats are counted
from the stage history: a *visit* is a sign-off of the stage reached from a
different stage (consecutive duplicate sign-offs are not counted twice). A
module with >= 2 visits was signed off at that stage again after leaving it.
"Confirmed re-test": the stored (latest) E_SUMMARY is dated more than a day
after the first sign-off, i.e. a new electrical test was uploaded.

Population: the yield denominator (itkprod.grading.load_quads), modules that reached
the stage at least once.

Output: output/yield/retests_by_stage.png
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import (
    LEGEND_FONTSIZE,
    PARQUET,
    SHORT,
    data_date_str,
    load_quads,
)
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/yield/<this folder>/

STAGES = [("INITIAL_WARM", "Initial Warm"), ("FINAL_WARM", "Final Warm"), ("FINAL_COLD", "Final Cold")]
CLUSTER_MERGE = {"PIXEL_MODULE_CERN_JAPAN": "PIXEL_MODULE_JAPAN"}
MIN_CLUSTER_N = 30


def per_module(denom: pd.DataFrame) -> pd.DataFrame:
    dates = pd.read_parquet(PARQUET, columns=["MODULE.serialNumber"]
                            + [f"MODULE.MODULE/{s}.E_SUMMARY.date" for s, _ in STAGES])
    dates = dates.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")
    rows = []
    for sn, st, cl in zip(denom["MODULE.serialNumber"], denom["MODULE.stages"], denom["MODULE.cluster_code"]):
        try:
            h = [(e["code"], pd.to_datetime(e["dateTime"], utc=True)) for e in st]
        except TypeError:
            continue
        row = {"cluster": CLUSTER_MERGE.get(cl, cl)}
        for s, _ in STAGES:
            code = f"MODULE/{s}"
            visits = [t for i, (c, t) in enumerate(h) if c == code and (i == 0 or h[i - 1][0] != code)]
            es = pd.to_datetime(dates.at[sn, f"MODULE.MODULE/{s}.E_SUMMARY.date"], utc=True, errors="coerce") \
                if sn in dates.index else pd.NaT
            row[f"{s}_visits"] = len(visits)
            row[f"{s}_confirmed"] = (len(visits) > 1 and pd.notna(es)
                                     and es > visits[0] + pd.Timedelta(days=1))
        rows.append(row)
    return pd.DataFrame(rows)


def main() -> None:
    denom, _ = load_quads()
    df = per_module(denom)

    sns.set_theme(style="whitegrid", context="talk")
    fig, (ax, axc) = plt.subplots(1, 2, figsize=(18, 8), constrained_layout=True,
                                  gridspec_kw={"width_ratios": [1, 1.6]})
    fig.suptitle("All Clusters - Quads: modules signed off more than once at a test stage", fontsize=24)

    # --- left: overall, split into confirmed re-test vs re-signed-off only, and 3+ visits
    x = np.arange(len(STAGES))
    conf, other, three, ns = [], [], [], []
    for s, _ in STAGES:
        reached = df[df[f"{s}_visits"] > 0]
        multi = reached[f"{s}_visits"] > 1
        ns.append(len(reached))
        conf.append(100 * reached[f"{s}_confirmed"].mean())
        other.append(100 * (multi & ~reached[f"{s}_confirmed"]).mean())
        three.append(100 * (reached[f"{s}_visits"] >= 3).mean())
        print(f"{s}: reached {len(reached)}, >=2 visits {int(multi.sum())} ({100*multi.mean():.1f}%), "
              f"confirmed new test {int(reached[f'{s}_confirmed'].sum())}, >=3 visits {int((reached[f'{s}_visits'] >= 3).sum())}")
    ax.bar(x, conf, width=0.6, color="#3f7fb5", label="Re-tested (newer test uploaded)")
    ax.bar(x, other, width=0.6, bottom=conf, color="#a5c8e1", label="Re-signed-off only")
    for xi, c, o, t in zip(x, conf, other, three):
        ax.text(xi, c + o + 0.6, f"{c + o:.0f}%", ha="center", va="bottom", fontsize=17, fontweight="bold")
        ax.text(xi, c + o + 3.2, f"(3+ times: {t:.0f}%)", ha="center", va="bottom", fontsize=12, color="#555555")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{lbl}\n(n={n})" for (_, lbl), n in zip(STAGES, ns)], fontsize=16)
    ax.set_ylabel("Modules reaching the stage (%)")
    ax.set_ylim(0, max(np.add(conf, other)) * 1.35)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.xaxis.grid(False)
    ax.legend(loc="upper left", fontsize=LEGEND_FONTSIZE - 4, framealpha=0.9)
    ax.set_title("All clusters", fontsize=18)

    # --- right: share signed off >= 2 times, by cluster and stage
    counts = df.cluster.value_counts()
    clusters = [c for c in counts.index if counts[c] >= MIN_CLUSTER_N]
    rates = pd.DataFrame({lbl: [100 * (df.loc[(df.cluster == c) & (df[f"{s}_visits"] > 0), f"{s}_visits"] > 1).mean()
                                for c in clusters] for s, lbl in STAGES}, index=clusters)
    rates = rates.loc[rates.mean(axis=1).sort_values(ascending=False).index]
    xc = np.arange(len(rates))
    w = 0.26
    colors = ["#90a4ae", "#3f7fb5", "#283593"]
    for j, ((_, lbl), col) in enumerate(zip(STAGES, colors)):
        bars = axc.bar(xc + (j - 1) * w, rates[lbl], width=w, color=col, label=lbl)
        for b, v in zip(bars, rates[lbl]):
            if np.isfinite(v):
                axc.text(b.get_x() + b.get_width() / 2, v + 0.5, f"{v:.0f}", ha="center", va="bottom", fontsize=11)
    axc.set_xticks(xc)
    axc.set_xticklabels([SHORT.get(c, c).replace("_", " ") for c in rates.index], fontsize=15, rotation=20, ha="right")
    axc.set_ylabel("Signed off 2+ times (%)")
    axc.set_ylim(0, np.nanmax(rates.to_numpy()) * 1.18)
    axc.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    axc.xaxis.grid(False)
    axc.legend(loc="upper right", fontsize=LEGEND_FONTSIZE - 4, framealpha=0.9)
    axc.set_title("By cluster", fontsize=18)
    axc.text(0.01, 0.97, f"Data: {data_date_str()}", transform=axc.transAxes, ha="left", va="top",
             fontsize=11, color="gray")

    fig.text(0.01, -0.02,
             "Counted from stage sign-offs (the export keeps only the latest test per stage): a module is counted when it was "
             "signed off at the stage again after leaving it.\n'Re-tested': the stored test is dated > 1 day after the first "
             "sign-off; 're-signed-off only': no newer test stored (DB stage reset, or the newer test isn't the one kept). "
             "Yield denominator quads.",
             ha="left", va="top", fontsize=11, color="#444444", linespacing=1.4)
    out = f"{OUTPUT}/retests_by_stage.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")
    print(rates.round(1).rename(index=lambda c: SHORT.get(c, c)).to_string())


if __name__ == "__main__":
    main()
