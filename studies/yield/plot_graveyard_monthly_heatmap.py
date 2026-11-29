"""2D histogram of quad modules currently in Graveyard: month moved to
Graveyard (x) by cluster (y). Date = last MODULE/GRAVEYARD entry in the stage
history.

Output: output/yield/graveyard_monthly_heatmap.png
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import SHORT, add_source_note, load_quads
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/yield/<this folder>/


def _graveyard_date(stages) -> pd.Timestamp:
    last = None
    try:
        for e in stages:
            if e.get("code") == "MODULE/GRAVEYARD":
                last = e["dateTime"]
    except TypeError:
        pass
    return pd.to_datetime(last, utc=True) if last else pd.NaT


def main() -> None:
    _, all_quads = load_quads()
    gv = all_quads[all_quads["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"].copy()
    gv["_date"] = gv["MODULE.stages"].apply(_graveyard_date).dt.tz_localize(None)
    print(f"Quad modules in Graveyard: {len(gv)} ({gv['_date'].isna().sum()} without a date)")
    gv = gv.dropna(subset=["_date"])
    gv["_month"] = gv["_date"].dt.to_period("M")

    clusters = [c for c in SHORT if c in set(all_quads["MODULE.cluster_code"])]
    months = pd.period_range(gv["_month"].min(), gv["_month"].max(), freq="M")
    tbl = (pd.crosstab(gv["MODULE.cluster_code"], gv["_month"])
           .reindex(index=clusters, columns=months, fill_value=0))
    print(tbl.assign(Total=tbl.sum(axis=1)).rename(index=SHORT).to_string())

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(15, 7), constrained_layout=True)
    mat = tbl.to_numpy()
    im = ax.imshow(mat, aspect="auto", cmap="YlOrRd", vmin=0)
    for i in range(mat.shape[0]):
        for j in range(mat.shape[1]):
            if mat[i, j]:
                ax.text(j, i, mat[i, j], ha="center", va="center", fontsize=12,
                        color="white" if mat[i, j] > mat.max() * 0.6 else "black")
    ax.set_xticks(range(len(months)))
    ax.set_xticklabels([m.strftime("%b %y") for m in months], rotation=45, ha="right")
    ax.set_yticks(range(len(clusters)))
    ax.set_yticklabels([f"{SHORT[c].replace('_', ' ')}  (n={int(tbl.loc[c].sum())})" for c in clusters])
    ax.grid(False)
    fig.colorbar(im, ax=ax, label="Number of modules")
    ax.set_xlabel("Month moved to Graveyard")
    ax.set_title(f"Quad modules in Graveyard per month — {len(gv)} modules")
    add_source_note(fig)
    out = f"{OUTPUT}/graveyard_monthly_heatmap.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


if __name__ == "__main__":
    main()
