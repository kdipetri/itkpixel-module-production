"""Plot L0 triplet module yield per IZM bare module batch.

Left Y-axis: yield % for loadable and loadable with no non-electrical requirements.
Right Y-axis: fraction of modules from that batch in the denominator
              (at or past the FINAL_COLD pipeline stage, or UNHAPPY/GRAVEYARD).
              Modules at QC_CROSSCHECK (sent back for retesting) don't count
              even if FINAL_COLD data exists from an earlier pass.

Output: output/triplets/triplet_yield_by_batch.png
"""

from __future__ import annotations

import re

import matplotlib
matplotlib.use("Agg")  # non-GUI backend
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import CATEGORY_PLOT_STYLE as CATEGORIES
from itkprod.grading import PARQUET, add_source_note, load_triplets
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

OUTPUT = f"{OUTPUT}/triplet_yield_by_batch.png"

BATCH_COL = "BARE_MODULE_0.batch_number"


def _x_label(name: str) -> str:
    num = re.search(r"batch\s+([\d.]+)", name)
    return num.group(1) if num else "?"


def main() -> None:
    sns.set_theme(style="whitegrid", context="poster")

    denom_t, all_t = load_triplets(PARQUET)

    # Compute xlabel once per unique batch value
    unique_batches = all_t[BATCH_COL].dropna().unique()
    xlabel_map = {b: _x_label(b) for b in unique_batches}
    all_t["_xlabel"] = all_t[BATCH_COL].map(xlabel_map)
    denom_t["_xlabel"] = denom_t[BATCH_COL].map(xlabel_map)

    ordered_batches = (
        all_t[[BATCH_COL, "_xlabel"]]
        .drop_duplicates(subset=BATCH_COL)
        .query("_xlabel != '?'")
        .assign(_batch_num=lambda d: pd.to_numeric(d["_xlabel"], errors="coerce"))
        .sort_values("_batch_num")
        .drop(columns="_batch_num")
        .set_index(BATCH_COL)
    )

    n_all = all_t.groupby(BATCH_COL).size().rename("n_all")
    n_denom = denom_t.groupby(BATCH_COL).size().rename("n_denom")

    cat_cols = [f"GRADING.GRADE.{cat}" for cat, *_ in CATEGORIES]
    yield_sums = denom_t.groupby(BATCH_COL)[cat_cols].apply(lambda g: (g == 1).sum())
    yield_pct = yield_sums.div(n_denom, axis=0) * 100
    yield_pct.columns = [f"yield_{cat}" for cat, *_ in CATEGORIES]

    tbl = (
        ordered_batches
        .join(n_all)
        .join(n_denom)
        .join(yield_pct)
        .reset_index()
    )
    tbl["n_all"] = tbl["n_all"].fillna(0).astype(int)
    tbl["n_denom"] = tbl["n_denom"].fillna(0).astype(int)
    tbl["frac_denom"] = tbl["n_denom"] / tbl["n_all"].replace(0, np.nan)

    fig, ax = plt.subplots(figsize=(18, 9), constrained_layout=True)
    fig.suptitle("Triplet module yield by bare module batch (IZM)", fontweight="bold")

    if tbl.empty:
        ax.set_title("No data")
        add_source_note(fig, criteria_note=True)
        plt.savefig(OUTPUT, dpi=150, bbox_inches="tight")
        plt.close(fig)
        print(f"Saved: {OUTPUT}")
        return

    x = np.arange(len(tbl))
    xlabels = tbl["_xlabel"].tolist()

    ax2 = ax.twinx()

    for cat, color, edgecolor, label in CATEGORIES:
        y = tbl[f"yield_{cat}"].values
        ax.scatter(x, y, color=color, edgecolors=edgecolor, linewidths=1.2,
                   s=120, zorder=3, label=label)
        ax.plot(x, y, color=edgecolor, linewidth=1.2, alpha=0.5, zorder=2)

    ax2.bar(x, tbl["frac_denom"] * 100, color="steelblue", alpha=0.18,
            width=0.6, zorder=1, label="Fraction completed")
    ax2.set_ylim(0, 119)
    ax2.set_ylabel("Fraction of modules completed (%)", color="steelblue")
    ax2.tick_params(axis="y", labelcolor="steelblue")
    ax2.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax2.grid(False)

    ax.set_xlim(-0.7, len(tbl) - 0.3)
    ax.set_ylim(0, 119)
    ax.set_ylabel("Yield (%)")
    ax.set_xlabel("Batch number")
    ax.set_xticks(x)
    ax.set_xticklabels(xlabels, rotation=45, ha="right")
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="y", linestyle="--", linewidth=1.0, alpha=0.5, zorder=0)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)

    for xi, (_, row) in enumerate(tbl.iterrows()):
        ax.annotate(f"n={int(row['n_all'])}", xy=(xi, 101),
                    ha="center", va="bottom", color="gray",
                    rotation=90, clip_on=False)

    handles_l, labels_l = ax.get_legend_handles_labels()
    handles_r, labels_r = ax2.get_legend_handles_labels()
    ax.legend(handles_l + handles_r, labels_l + labels_r,
              loc="lower right", framealpha=0.8)

    add_source_note(fig, criteria_note=True)
    plt.savefig(OUTPUT, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {OUTPUT}")


if __name__ == "__main__":
    main()
