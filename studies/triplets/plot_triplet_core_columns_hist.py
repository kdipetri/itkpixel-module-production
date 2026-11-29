"""Histogram of disabled core columns per triplet module, one panel per flavor.

Core columns are derived from PFA: sum(PIXEL_FAILURE_COLUMN_DISABLED_1/2/3) / 3072.
Each disabled core column contains 3072 pixels (8 cols × 384 rows per chip).
"""
import sys, warnings
warnings.filterwarnings("ignore")
sys.path.insert(0, ".")

from itkprod.grading import load_modules, add_source_note
import pandas as pd
import numpy as np
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from pathlib import Path
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

# ── palette (validated, slots 1-3) ──────────────────────────────────────────
C = {
    "Norway": "#2a78d6",  # blue
    "Italy":  "#eb6834",  # orange
    "Spain":  "#1baf7a",  # aqua (contrast warn → direct labels required)
}
SURFACE  = "#fcfcfb"
GRID     = "#e1e0d9"
INK      = "#0b0b0b"
INK2     = "#52514e"
MUTED    = "#898781"
BASELINE = "#c3c2b7"

# ── data ────────────────────────────────────────────────────────────────────
df, _ = load_modules("triplet")


def flavor(sn: str) -> str:
    if not isinstance(sn, str) or len(sn) < 9:
        return "Unknown"
    return {"04": "Norway", "54": "Italy", "S4": "Spain"}.get(sn[6:8], "Unknown")


df["_flavor"] = df["MODULE.serialNumber"].apply(flavor)

FC_CD = [
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.PIXEL_FAILURE_COLUMN_DISABLED_1",
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.PIXEL_FAILURE_COLUMN_DISABLED_2",
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.PIXEL_FAILURE_COLUMN_DISABLED_3",
]
# 3072 pixels per core column (8 pixel-cols × 384 rows per chip)
fc_vals = df[FC_CD].apply(pd.to_numeric, errors="coerce")
df["_core_cols"] = (fc_vals.sum(axis=1, min_count=1) / 3072).round()

FLAVORS = ["Norway", "Italy", "Spain"]
OUTLIER_THRESHOLD = 10   # flag values above this (none expected with PFA metric)
X_MAX = 7                # histogram x range 0..X_MAX-1; values >= X_MAX grouped into last bin

# ── build per-flavor bin arrays ──────────────────────────────────────────────
# bins: 0, 1, 2, 3, 4, 5+
bin_edges = list(range(X_MAX + 1))   # [0,1,2,3,4,5,6]
bin_labels = [str(i) for i in range(X_MAX - 1)] + [f"≥{X_MAX - 1}"]

flavor_data = {}
for fl in FLAVORS:
    vals = df[df["_flavor"] == fl]["_core_cols"].dropna().astype(float)
    n_total = int((df["_flavor"] == fl).sum())
    n_outliers = int((vals >= OUTLIER_THRESHOLD).sum())
    clipped = vals.clip(upper=X_MAX - 1)
    counts, _ = np.histogram(clipped, bins=bin_edges)
    flavor_data[fl] = dict(
        vals=vals,
        counts=counts,
        n_fc=len(vals),
        n_total=n_total,
        n_outliers=n_outliers,
    )

y_max = max(d["counts"].max() for d in flavor_data.values()) + 1

# ── figure ───────────────────────────────────────────────────────────────────
fig, axes = plt.subplots(
    1, 3,
    figsize=(10, 4),
    sharey=True,
    facecolor=SURFACE,
)
fig.subplots_adjust(wspace=0.08, left=0.08, right=0.97, top=0.82, bottom=0.18)

x = np.arange(X_MAX)
bar_w = 0.65

for ax, fl in zip(axes, FLAVORS):
    d = flavor_data[fl]
    color = C[fl]

    bars = ax.bar(
        x, d["counts"],
        width=bar_w,
        color=color,
        linewidth=0,
        zorder=3,
    )

    # direct count labels on each bar (relief rule for aqua)
    for xi, cnt in enumerate(d["counts"]):
        if cnt > 0:
            ax.text(
                xi, cnt + 0.15,
                str(cnt),
                ha="center", va="bottom",
                fontsize=8, color=INK, fontweight="normal",
            )

    # outlier annotation
    if d["n_outliers"] > 0:
        ax.text(
            0.97, 0.97,
            f"+{d['n_outliers']} module{'s' if d['n_outliers']>1 else ''}\nwith ≥{OUTLIER_THRESHOLD} cols\n(not shown)",
            transform=ax.transAxes,
            ha="right", va="top",
            fontsize=7, color=INK2,
            linespacing=1.4,
        )

    # style
    ax.set_facecolor(SURFACE)
    ax.set_xlim(-0.6, X_MAX - 0.4)
    ax.set_ylim(0, y_max + 1.5)
    ax.set_xticks(x)
    ax.set_xticklabels(bin_labels, fontsize=9, color=INK2)
    ax.tick_params(axis="y", labelsize=9, colors=INK2)
    ax.tick_params(axis="x", length=0)
    ax.tick_params(axis="y", length=0)
    ax.yaxis.set_major_locator(mticker.MaxNLocator(integer=True, nbins=6))

    # spines
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    ax.spines["left"].set_linewidth(0.8)
    ax.spines["bottom"].set_linewidth(0.8)

    # gridlines
    ax.yaxis.grid(True, color=GRID, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)

    # flavor title (colored band) with N embedded
    ax.set_title(
        f"{fl}  (N = {d['n_fc']} FC / {d['n_total']} total)",
        fontsize=10, fontweight="semibold",
        color=SURFACE, pad=6,
        bbox=dict(boxstyle="round,pad=0.3", facecolor=color, linewidth=0),
    )

    # x-axis label only on middle panel
    if fl == "Italy":
        ax.set_xlabel("Disabled core columns (from PFA, sum across chips)", fontsize=9, color=INK2, labelpad=6)

# shared y-label on leftmost
axes[0].set_ylabel("Modules", fontsize=9, color=INK2, labelpad=6)

# figure title
fig.text(
    0.5, 0.96,
    "L0 Triplet — disabled core columns per module at Final Cold (PFA)",
    ha="center", va="top",
    fontsize=12, fontweight="bold", color=INK,
)

add_source_note(fig)

outpath = Path(f"{OUTPUT}/triplet_core_columns_hist.png")
outpath.parent.mkdir(exist_ok=True)
fig.savefig(outpath, dpi=150, facecolor=SURFACE, bbox_inches="tight")
plt.close(fig)
print(f"Saved: {outpath}")
