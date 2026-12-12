"""Quad modules currently in Graveyard with a given BAD flag: month moved to Graveyard (x) by production cluster (y).
Five heatmaps on the same month axis: BAD_DURING_MASKING_UNMASKING, SENSOR_CLEAVAGE, both, SENSOR_CLEAVAGE without
the masking flag, and the masking flag without SENSOR_CLEAVAGE.
Date = last MODULE/GRAVEYARD entry in the stage history (as plot_graveyard_monthly_heatmap.py).

Outputs: output/yield/graveyard_flag_{masking_unmasking,sensor_cleavage,both,cleavage_no_masking,masking_no_cleavage}_heatmap.png
(+ .csv)
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
from collections import Counter
import pandas as pd

from itkprod.grading import SHORT, add_source_note, load_quads
from itkprod.paths import study_output
from plot_graveyard_monthly_heatmap import _graveyard_date

OUTPUT = study_output(__file__)
MASK, CLEAVE = "BAD_DURING_MASKING_UNMASKING", "SENSOR_CLEAVAGE"
PLOTS = [("masking_unmasking", f"flag {MASK}", lambda f: MASK in f),
         ("sensor_cleavage", f"flag {CLEAVE}", lambda f: CLEAVE in f),
         ("both", f"both {MASK} and {CLEAVE}", lambda f: MASK in f and CLEAVE in f),
         ("cleavage_no_masking", f"{CLEAVE} but not {MASK}", lambda f: CLEAVE in f and MASK not in f),
         ("masking_no_cleavage", f"{MASK} but not {CLEAVE}", lambda f: MASK in f and CLEAVE not in f)]


def _flags(v) -> set[str]:
    try:
        return {str(x) for x in v}
    except TypeError:
        return set()


def heatmap(tbl: pd.DataFrame, clusters, months, title: str, path: str) -> None:
    fig, ax = plt.subplots(figsize=(15, 0.6 * len(clusters) + 2.2), constrained_layout=True)
    mat = tbl.to_numpy()
    im = ax.imshow(np.ma.masked_equal(mat, 0), aspect="auto", cmap="YlOrRd", vmin=0.5, vmax=max(mat.max(), 1))
    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            if mat[i, j]:
                ax.text(j, i, mat[i, j], ha="center", va="center", fontsize=10,
                        color="white" if mat[i, j] > mat.max() * 0.6 else "black")
    ax.set_xticks(range(len(months)))
    ax.set_xticklabels([m.strftime("%b %y") for m in months], rotation=45, ha="right", fontsize=10)
    ax.set_yticks(range(len(clusters)))
    ax.set_yticklabels([f"{SHORT[c].replace('_', ' ')}  (n={int(tbl.loc[c].sum())})" for c in clusters], fontsize=11)
    ax.set_xticks(np.arange(-0.5, len(months)), minor=True)
    ax.set_yticks(np.arange(-0.5, len(clusters)), minor=True)
    ax.grid(which="minor", color="#e6e6e6", lw=0.8)
    ax.tick_params(which="minor", length=0)
    fig.colorbar(im, ax=ax, label="Modules", pad=0.01)
    ax.set_xlabel("Month moved to Graveyard")
    ax.set_title(title, loc="left", fontsize=13)
    add_source_note(fig)
    fig.savefig(path, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {path}")


def main() -> None:
    _, q = load_quads()
    gv = q[q["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"].copy()
    gv["_date"] = gv["MODULE.stages"].apply(_graveyard_date).dt.tz_localize(None)
    gv["_flags"] = gv["MODULE.flags"].apply(_flags)
    print(f"Quad modules in Graveyard: {len(gv)} ({gv['_date'].isna().sum()} without a date, left out)")
    gv = gv.dropna(subset=["_date"])
    gv["_month"] = gv["_date"].dt.to_period("M")
    clusters = [c for c in SHORT if c in set(q["MODULE.cluster_code"])]
    sel = {k: gv[gv["_flags"].apply(f)] for k, _, f in PLOTS}
    flagged = pd.concat(sel.values())
    months = pd.period_range(flagged["_month"].min(), flagged["_month"].max(), freq="M")   # shared x axis
    for key, label, _ in PLOTS:
        g = sel[key]
        tbl = pd.crosstab(g["MODULE.cluster_code"], g["_month"]).reindex(index=clusters, columns=months, fill_value=0)
        tbl.rename(index=SHORT).to_csv(f"{OUTPUT}/graveyard_flag_{key}_heatmap.csv")
        print(f"\n{label}: {len(g)} modules")
        print(tbl.assign(Total=tbl.sum(axis=1)).rename(index=SHORT).loc[lambda t: t.Total > 0].to_string())
        other = Counter(x for fl in g["_flags"] for x in fl if x not in (MASK, CLEAVE))
        print("  other flags on these modules:", other.most_common(8))
        heatmap(tbl, clusters, months, f"Graveyard quad modules with {label}: {len(g)} modules ({len(g) / len(gv):.0%} "
                f"of {len(gv)} in Graveyard)", f"{OUTPUT}/graveyard_flag_{key}_heatmap.png")


if __name__ == "__main__":
    main()
