"""Compare MODULE_DISABLED_COLUMNS_NUMBER vs PIXEL_FAILURE_DISCONNECTED_PIXELS
for L0 triplets at Final Cold.

Left panel:  distribution of total disconnected pixels per module, by flavor.
Right panel: scatter of disconnected pixels vs disabled core columns, by flavor.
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

# ── palette ──────────────────────────────────────────────────────────────────
C = {"Norway": "#2a78d6", "Italy": "#eb6834", "Spain": "#1baf7a"}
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

dc     = pd.to_numeric(df[P + "MODULE_DISABLED_COLUMNS_NUMBER"], errors="coerce")
disc_1 = pd.to_numeric(df[P + "PIXEL_FAILURE_DISCONNECTED_PIXELS_1"], errors="coerce")
disc_2 = pd.to_numeric(df[P + "PIXEL_FAILURE_DISCONNECTED_PIXELS_2"], errors="coerce")
disc_3 = pd.to_numeric(df[P + "PIXEL_FAILURE_DISCONNECTED_PIXELS_3"], errors="coerce")
disc   = disc_1.add(disc_2, fill_value=0).add(disc_3, fill_value=0)

cmp = pd.DataFrame({
    "flavor":      df["_flavor"],
    "dc_pixels":   dc,
    "dc_core":     (dc / 3072).round().astype("Int64"),
    "disc_pixels": disc,
}).dropna()

FLAVORS = ["Norway", "Italy", "Spain"]

# ── figure ───────────────────────────────────────────────────────────────────
fig, (ax_left, ax_right) = plt.subplots(
    1, 2, figsize=(11, 4.5),
    facecolor=SURFACE,
    gridspec_kw={"width_ratios": [1.2, 1]},
)
fig.subplots_adjust(left=0.09, right=0.97, top=0.82, bottom=0.18, wspace=0.35)

rng = np.random.default_rng(42)

# ── LEFT: distribution of disconnected pixels by flavor ──────────────────────
# Histogram per flavor, overlaid, log x-axis
# Use bins spaced in log space
log_bins = np.logspace(np.log10(1), np.log10(20000), 22)

for fl in FLAVORS:
    vals = cmp[cmp["flavor"] == fl]["disc_pixels"].values
    ax_left.hist(
        vals, bins=log_bins,
        color=C[fl], alpha=0.75, label=fl,
        linewidth=0, zorder=3,
    )
    # mark median as vertical tick
    med = np.median(vals)
    ax_left.axvline(med, color=C[fl], linewidth=1.2, linestyle="--", zorder=4, alpha=0.9)

ax_left.set_xscale("log")
ax_left.set_xlabel("Disconnected pixels (sum across chips)", fontsize=9, color=INK2, labelpad=6)
ax_left.set_ylabel("Modules", fontsize=9, color=INK2, labelpad=6)
ax_left.set_title("PIXEL_FAILURE_DISCONNECTED_PIXELS", fontsize=10, color=INK, pad=8)

# legend
ax_left.legend(
    fontsize=8, frameon=False,
    loc="upper left",
    labelcolor=INK2,
    handlelength=1.2, handleheight=0.8,
)
# median note
ax_left.text(
    0.98, 0.97,
    "dashed = median",
    transform=ax_left.transAxes,
    ha="right", va="top",
    fontsize=7, color=MUTED,
)

# stat table: median per flavor in a corner text box
med_vals = {fl: np.median(cmp[cmp["flavor"] == fl]["disc_pixels"].values) for fl in FLAVORS}
stat_lines = ["median:"]
for fl in FLAVORS:
    stat_lines.append(f"  {fl}: {int(med_vals[fl]):,}")
ax_left.text(
    0.97, 0.97,
    "\n".join(stat_lines),
    transform=ax_left.transAxes,
    ha="right", va="top",
    fontsize=7.5, color=INK2,
    linespacing=1.5,
    bbox=dict(boxstyle="round,pad=0.3", facecolor=SURFACE, edgecolor=BASELINE, linewidth=0.6),
)

# style
ax_left.set_facecolor(SURFACE)
for spine in ("top", "right"):
    ax_left.spines[spine].set_visible(False)
ax_left.spines["left"].set_color(BASELINE)
ax_left.spines["bottom"].set_color(BASELINE)
ax_left.spines["left"].set_linewidth(0.8)
ax_left.spines["bottom"].set_linewidth(0.8)
ax_left.yaxis.grid(True, color=GRID, linewidth=0.6, zorder=0)
ax_left.set_axisbelow(True)
ax_left.tick_params(labelsize=8, colors=INK2, length=0)

# ── RIGHT: scatter — dc_core_cols vs disc_pixels ─────────────────────────────
jitter_amp = 0.12
for fl in FLAVORS:
    sub = cmp[cmp["flavor"] == fl]
    jitter = rng.uniform(-jitter_amp, jitter_amp, size=len(sub))
    ax_right.scatter(
        sub["disc_pixels"],
        sub["dc_core"].astype(float) + jitter,
        c=C[fl], label=fl,
        s=22, linewidths=0.4, edgecolors=SURFACE,
        alpha=0.85, zorder=3,
    )

ax_right.set_xscale("log")
ax_right.set_xlabel("Disconnected pixels (sum across chips)", fontsize=9, color=INK2, labelpad=6)
ax_right.set_ylabel("Disabled core columns\n(MODULE_DISABLED_COLUMNS_NUMBER / 3072)",
                    fontsize=8.5, color=INK2, labelpad=6)
ax_right.set_title("Relationship between the two metrics", fontsize=10, color=INK, pad=8)

ax_right.yaxis.set_major_locator(mticker.MaxNLocator(integer=True, nbins=6))

# Spearman r annotation
from scipy import stats as sp_stats
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/
r, _ = sp_stats.spearmanr(cmp["disc_pixels"], cmp["dc_core"].astype(float))
ax_right.text(
    0.97, 0.97,
    f"Spearman ρ = {r:.2f}",
    transform=ax_right.transAxes,
    ha="right", va="top",
    fontsize=8, color=MUTED,
)

# style
ax_right.set_facecolor(SURFACE)
for spine in ("top", "right"):
    ax_right.spines[spine].set_visible(False)
ax_right.spines["left"].set_color(BASELINE)
ax_right.spines["bottom"].set_color(BASELINE)
ax_right.spines["left"].set_linewidth(0.8)
ax_right.spines["bottom"].set_linewidth(0.8)
ax_right.yaxis.grid(True, color=GRID, linewidth=0.6, zorder=0)
ax_right.set_axisbelow(True)
ax_right.tick_params(labelsize=8, colors=INK2, length=0)

# ── figure title ─────────────────────────────────────────────────────────────
fig.text(
    0.5, 0.96,
    "L0 Triplet at Final Cold — disabled columns vs disconnected pixels",
    ha="center", va="top",
    fontsize=12, fontweight="bold", color=INK,
)

add_source_note(fig)

outpath = Path(f"{OUTPUT}/triplet_dc_vs_disconnected.png")
outpath.parent.mkdir(exist_ok=True)
fig.savefig(outpath, dpi=150, facecolor=SURFACE, bbox_inches="tight")
plt.close(fig)
print(f"Saved: {outpath}")
