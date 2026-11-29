"""MODULE_BAD_PIXEL_NUMBER = ELECTRICALLY_BAD_PIXEL_NUMBER + PIXEL_FAILURE_DISCONNECTED_PIXELS
                          = (elec - disabled_col_px) + disconnected + disabled_col_px

Three panels (one per triplet flavor), each showing overlaid histograms of the
three components at Final Cold.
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

# ── palette ──────────────────────────────────────────────────────────────────
FLAVOR_C = {"Norway": "#2a78d6", "Italy": "#eb6834", "Spain": "#1baf7a"}
# Component colors (sequential: dark→medium→light from same hues, validated adjacent)
COMP_C = {
    "Electrical (excl. DC)": "#2a78d6",   # slot 1 blue
    "Disconnected pixels":   "#eb6834",   # slot 2 orange
    "Disabled columns":      "#1baf7a",   # slot 3 aqua
}
SURFACE  = "#fcfcfb"
GRID     = "#e1e0d9"
INK      = "#0b0b0b"
INK2     = "#52514e"
MUTED    = "#898781"
BASELINE = "#c3c2b7"

# ── data ─────────────────────────────────────────────────────────────────────
df, _ = load_modules("triplet")

def flavor(sn):
    if not isinstance(sn, str) or len(sn) < 9:
        return "Unknown"
    return {"04": "Norway", "54": "Italy", "S4": "Spain"}.get(sn[6:8], "Unknown")

df["_flavor"] = df["MODULE.serialNumber"].apply(flavor)

P = "MODULE.MODULE/FINAL_COLD.E_SUMMARY."

bad  = pd.to_numeric(df[P + "MODULE_BAD_PIXEL_NUMBER"], errors="coerce")
elec = pd.to_numeric(df[P + "MODULE_ELECTRICALLY_BAD_PIXEL_NUMBER"], errors="coerce")
dc   = pd.to_numeric(df[P + "MODULE_DISABLED_COLUMNS_NUMBER"], errors="coerce")
d1   = pd.to_numeric(df[P + "PIXEL_FAILURE_DISCONNECTED_PIXELS_1"], errors="coerce")
d2   = pd.to_numeric(df[P + "PIXEL_FAILURE_DISCONNECTED_PIXELS_2"], errors="coerce")
d3   = pd.to_numeric(df[P + "PIXEL_FAILURE_DISCONNECTED_PIXELS_3"], errors="coerce")
disc = d1.add(d2, fill_value=0).add(d3, fill_value=0)

cmp = pd.DataFrame({
    "flavor":     df["_flavor"],
    "bad":        bad,
    "elec_ex_dc": (elec - dc).clip(lower=0),   # pure electrical (no column failures)
    "disc":       disc,
    "dc_px":      dc,
}).dropna()

FLAVORS = ["Norway", "Italy", "Spain"]
COMPONENTS = [
    ("Electrical (excl. DC)", "elec_ex_dc"),
    ("Disconnected pixels",   "disc"),
    ("Disabled columns",      "dc_px"),
]

log_bins = np.logspace(np.log10(1), np.log10(30000), 25)

# ── figure ───────────────────────────────────────────────────────────────────
fig, axes = plt.subplots(
    1, 3, figsize=(12, 4.2),
    facecolor=SURFACE,
    sharey=False,
)
fig.subplots_adjust(wspace=0.28, left=0.07, right=0.97, top=0.82, bottom=0.20)

for ax, fl in zip(axes, FLAVORS):
    grp = cmp[cmp["flavor"] == fl]
    n   = len(grp)

    # total bad pixels — thin outline only for reference
    ax.hist(
        grp["bad"], bins=log_bins,
        histtype="step", color=FLAVOR_C[fl],
        linewidth=1.5, linestyle="--", zorder=4, label="Total (BAD_PIXEL_NUMBER)",
    )

    # histograms for always-positive components (all N modules)
    for label, col in COMPONENTS[:2]:   # electrical, disconnected
        ax.hist(
            grp[col], bins=log_bins,
            color=COMP_C[label], alpha=0.70, linewidth=0,
            zorder=3, label=label,
        )

    # disabled columns: discrete, mostly zero → show as stem lines at actual values
    dc_label, dc_col = COMPONENTS[2]
    dc_nonzero = grp[dc_col][grp[dc_col] > 0]
    dc_counts = dc_nonzero.value_counts().sort_index()   # {pixel_val: count}
    for px_val, cnt in dc_counts.items():
        ax.vlines(
            px_val, 0, cnt,
            color=COMP_C[dc_label], linewidth=4,
            zorder=5,
        )
        ax.plot(px_val, cnt, "^",
                color=COMP_C[dc_label], markersize=6, zorder=6)
    # dummy handle for legend
    ax.vlines([], [], [], color=COMP_C[dc_label], linewidth=4, label=dc_label)

    # stat box
    lines = []
    for label, col in COMPONENTS[:2]:
        med = grp[col].median()
        frac = grp[col].sum() / grp["bad"].sum() * 100
        lines.append(f"{label[:20]}: med {int(med):,}  ({frac:.0f}%)")
    dc_nonzero_n = int((grp[dc_col] > 0).sum())
    dc_frac = grp[dc_col].sum() / grp["bad"].sum() * 100
    lines.append(
        f"Disabled cols: {dc_nonzero_n}/{n} mods  ({dc_frac:.0f}% px)"
    )
    ax.text(
        0.97, 0.97,
        "\n".join(lines),
        transform=ax.transAxes,
        ha="right", va="top",
        fontsize=6.5, color=INK2, linespacing=1.5,
        bbox=dict(boxstyle="round,pad=0.3", facecolor=SURFACE,
                  edgecolor=BASELINE, linewidth=0.6),
    )

    # style
    ax.set_facecolor(SURFACE)
    ax.set_xscale("log")
    ax.set_xlim(1, 35000)
    for spine in ("top", "right"):
        ax.spines[spine].set_visible(False)
    ax.spines["left"].set_color(BASELINE)
    ax.spines["bottom"].set_color(BASELINE)
    ax.spines["left"].set_linewidth(0.8)
    ax.spines["bottom"].set_linewidth(0.8)
    ax.yaxis.grid(True, color=GRID, linewidth=0.6, zorder=0)
    ax.set_axisbelow(True)
    ax.tick_params(labelsize=8, colors=INK2, length=0)

    ax.set_title(
        f"{fl}  (N = {n})",
        fontsize=10, fontweight="semibold",
        color=SURFACE, pad=6,
        bbox=dict(boxstyle="round,pad=0.3", facecolor=FLAVOR_C[fl], linewidth=0),
    )
    if fl == "Italy":
        ax.set_xlabel("Pixels", fontsize=9, color=INK2, labelpad=6)
    if fl == "Norway":
        ax.set_ylabel("Modules", fontsize=9, color=INK2, labelpad=6)

# shared legend below the panels
handles, labels = axes[1].get_legend_handles_labels()
fig.legend(
    handles, labels,
    loc="lower center",
    ncol=4,
    fontsize=8,
    frameon=False,
    labelcolor=INK2,
    bbox_to_anchor=(0.5, -0.02),
    handlelength=1.4,
)

fig.text(
    0.5, 0.96,
    "L0 Triplet at Final Cold — bad pixel composition (BAD = electrical + disconnected + disabled cols)",
    ha="center", va="top",
    fontsize=11, fontweight="bold", color=INK,
)

add_source_note(fig)

outpath = Path(f"{OUTPUT}/triplet_bad_pixel_composition.png")
outpath.parent.mkdir(exist_ok=True)
fig.savefig(outpath, dpi=150, facecolor=SURFACE, bbox_inches="tight")
plt.close(fig)
print(f"Saved: {outpath}")
