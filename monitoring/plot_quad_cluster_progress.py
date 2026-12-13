"""Stacked bar chart: quad modules by pipeline band vs. cluster assembly targets.

Bands (exclusive, bottom to top):
  Assembled    — passed through MODULE/INIT, not UG, not IW-tested, not FC-tested
  Initial Warm — passed through MODULE/INITIAL_WARM, not UG, not FC-tested
  Final Cold   — at or past the FINAL_COLD pipeline stage, not UG
  Unhappy      — currently in MODULE/UNHAPPY
  Graveyard    — currently in MODULE/GRAVEYARD

Reads cluster assembly ('build') targets from metadata/module_targets.json.
Output: web/plots/quad_cluster_progress.png
"""

from __future__ import annotations

import json

import matplotlib
matplotlib.use("Agg")
import matplotlib.lines as mlines
import matplotlib.patches as mpatches
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.clusters import load_module_targets
from itkprod.grading import (
    FC_STAGES,
    PARQUET,
    UG_STAGES,
    add_source_note,
    apply_cern_japan_cluster,
    normalize_stage_codes,
)
from itkprod.paths import PLOTS



# Local display names differ from itkprod.grading.SHORT only in using spaces instead of
# underscores for two-word clusters (nicer as a plot title); kept separate on
# purpose rather than reusing itkprod.grading.SHORT.
SHORT: dict[str, str] = {
    "PIXEL_MODULE_CERN":         "CERN",
    "PIXEL_MODULE_CERN_JAPAN":   "CERN_JAPAN",
    "PIXEL_MODULE_FRANCE":       "France",
    "PIXEL_MODULE_GERMANY_BMBF": "Germany BMBF",
    "PIXEL_MODULE_GERMANY_MPI":  "Germany MPI",
    "PIXEL_MODULE_ITALY":        "Italy",
    "PIXEL_MODULE_JAPAN":        "Japan",
    "PIXEL_MODULE_UK":           "UK",
    "PIXEL_MODULE_USA":          "USA",
}

COLORS = {
    "assembled":    "tab:purple",
    "initial_warm": "tab:blue",
    "fc":           "tab:green",
    "unhappy":      "tab:orange",
    "graveyard":    "tab:red",
    "target":       "black",
}


def _has_stage(stages, code: str) -> bool:
    """Return True if `code` appears anywhere in a module's stage history."""
    if stages is None:
        return False
    try:
        return any(entry.get("code") == code for entry in stages)
    except Exception:
        return False


def main() -> None:
    raw_targets = load_module_targets("build")

    # Only the columns used here: the full graded export (~45k columns) no longer fits in 16 GB (2026-12-13).
    df = pd.read_parquet(PARQUET, columns=["GRADING.MODULE.module_type", "MODULE.currentStage_code",
                                           "MODULE.stages", "MODULE.cluster_code", "MODULE.locations"])
    df = apply_cern_japan_cluster(df)
    df = normalize_stage_codes(df)
    is_quad = df["GRADING.MODULE.module_type"].str.contains("quad", na=False)
    quads = df[is_quad].copy()

    at_fc = quads["MODULE.currentStage_code"].isin(FC_STAGES)
    is_ug = quads["MODULE.currentStage_code"].isin(UG_STAGES)

    has_init = quads["MODULE.stages"].apply(lambda s: _has_stage(s, "MODULE/INIT"))
    has_iw   = quads["MODULE.stages"].apply(lambda s: _has_stage(s, "MODULE/INITIAL_WARM"))

    quads["_graveyard"]    = quads["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"
    quads["_unhappy"]      = quads["MODULE.currentStage_code"] == "MODULE/UNHAPPY"
    quads["_fc"]           = at_fc & ~is_ug
    quads["_initial_warm"] = has_iw & ~is_ug & ~quads["_fc"]
    quads["_assembled"]    = has_init & ~is_ug & ~quads["_fc"] & ~has_iw

    # Sort clusters by target descending
    clusters = sorted(raw_targets.keys(), key=lambda k: raw_targets[k], reverse=True)
    labels   = [SHORT.get(c, c) for c in clusters]
    targets  = np.array([raw_targets[c] for c in clusters])

    def counts(col: str) -> np.ndarray:
        return np.array([quads.loc[quads["MODULE.cluster_code"] == c, col].sum() for c in clusters])

    n_as = counts("_assembled")
    n_iw = counts("_initial_warm")
    n_fc = counts("_fc")
    n_uh = counts("_unhappy")
    n_gr = counts("_graveyard")
    total = n_as + n_iw + n_fc + n_uh + n_gr

    x = np.arange(len(clusters))
    width = 0.75

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(8, 7), constrained_layout=True)

    b0 = np.zeros(len(clusters))
    for n, key in [
        (n_gr, "graveyard"),
        (n_uh, "unhappy"),
        (n_fc, "fc"),
        (n_iw, "initial_warm"),
        (n_as, "assembled"),
    ]:
        ax.bar(x, n, bottom=b0, width=width, lw=0, color=COLORS[key])
        b0 = b0 + n

    # Target markers with count label
    for i, t in enumerate(targets):
        ax.plot([x[i] - width / 2, x[i] + width / 2], [t, t],
                color=COLORS["target"], solid_capstyle="round", zorder=5)
        ax.text(x[i], t+0.04, f"{int(t)}", ha="center", va="bottom",
                fontsize=12, color=COLORS["target"], zorder=6)

    # Total count labels above each bar
    y_pad = max(targets.max(), total.max()) * 0.01
    for i in range(len(clusters)):
        ax.text(x[i], total[i] + y_pad, f"{int(total[i])}", ha="center", va="bottom",
                fontsize=12, color="#333333")

    ax.set_xticks(x)
    ax.set_xticklabels(labels, rotation=90, ha="right")
    ax.set_ylabel("# Quad modules")
    ax.set_title("Quad Module Progress")
    ax.set_ylim(bottom=0, top=max(targets.max(), total.max()) * 1.12)
    ax.yaxis.set_major_locator(mticker.MaxNLocator(integer=True, nbins=8))
    ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)

    for midpoint in x[:-1] + 0.5:
        ax.axvline(midpoint, color="grey", linewidth=0.8, alpha=0.4, zorder=0)

    # Legend in requested order: Target, Assembled, Initial Warm, Final Cold, Unhappy, Graveyard
    ax.legend(handles=[
        mlines.Line2D([], [], color=COLORS["target"],       lw=2.5, label="Target"),
        mpatches.Patch(color=COLORS["assembled"],            label="Assembled"),
        mpatches.Patch(color=COLORS["initial_warm"],         label="Initial Warm"),
        mpatches.Patch(color=COLORS["fc"],                   label="Final Cold"),
        mpatches.Patch(color=COLORS["unhappy"],              label="Unhappy"),
        mpatches.Patch(color=COLORS["graveyard"],            label="Graveyard"),
    ], loc="upper right", framealpha=0.85)

    out = f"{PLOTS}/quad_cluster_progress.png"
    add_source_note(fig)
    plt.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")

    # Summary table
    hdr = f"{'Cluster':<18} {'Target':>7} {'Assembled':>10} {'Init Warm':>10} {'FC':>6} {'Unhappy':>8} {'Graveyard':>10} {'Total':>7} {'%':>7}"
    print(f"\n{hdr}")
    print("-" * len(hdr))
    for i, c in enumerate(clusters):
        pct = 100 * total[i] / targets[i] if targets[i] > 0 else 0
        print(f"{SHORT.get(c, c):<18} {targets[i]:>7} {n_as[i]:>10} {n_iw[i]:>10} {n_fc[i]:>6} {n_uh[i]:>8} {n_gr[i]:>10} {total[i]:>7} {pct:>6.1f}%")


if __name__ == "__main__":
    main()
