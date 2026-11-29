"""2D histogram: disconnected pixels at Initial Warm vs Final Warm, per sensor vendor.

Produces four figures:
  disconnected_pixels_iw_vs_fw.png               — per module, by vendor
  disconnected_pixels_iw_vs_fw_advafab_batches.png — per module, Advafab batch groups
  disconnected_pixels_iw_vs_fw_perchip.png        — per FE chip, by vendor
  disconnected_pixels_iw_vs_fw_perchip_advafab_batches.png — per FE chip, Advafab batch groups
"""

import re
from pathlib import Path

import matplotlib.colors as mcolors
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from itkprod.io import parquet_to_df
from itkprod.plotting import add_data_timestamp
from itkprod.paths import DATA, study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

plt.rcParams.update({
    "font.size": 12,
    "axes.titlesize": 13,
    "axes.labelsize": 12,
    "legend.fontsize": 11,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})
plt.style.use("seaborn-v0_8-whitegrid")

IW_COL = "MODULE.MODULE/INITIAL_WARM.E_SUMMARY.MODULE_DISCONNECTED_PIXEL_NUMBER"
FW_COL = "MODULE.MODULE/FINAL_WARM.E_SUMMARY.MODULE_DISCONNECTED_PIXEL_NUMBER"

IW_FE_COLS = [f"MODULE.MODULE/INITIAL_WARM.E_SUMMARY.MODULE_DISCONNECTED_PIXEL_NUMBER_FE_{i}" for i in range(1, 5)]
FW_FE_COLS = [f"MODULE.MODULE/FINAL_WARM.E_SUMMARY.MODULE_DISCONNECTED_PIXEL_NUMBER_FE_{i}" for i in range(1, 5)]

VENDOR_MAP = {
    "0": "Advafab",
    "2": "IZM",
    "3": "HPK",
    "4": "HPK-CERN",
}
VENDOR_ORDER = ["Advafab", "IZM", "HPK", "HPK-CERN"]

COLS = [
    "MODULE.serialNumber",
    "BARE_MODULE_0.VENDOR",
    "BARE_MODULE_0.batch_number",
    "PCB_0.PCB_BOM_VERSION",
    "PCB_0.PCB_DESIGN_VERSION",
    "MODULE.IS_PREPRODUCTION_MODULE",
    IW_COL, FW_COL,
] + IW_FE_COLS + FW_FE_COLS

# Advafab batches 6.2–9 (new UBM-vendor era)
ADVAFAB_NEW_BATCHES = {6.2, 7.0, 8.0, 9.0}
_BATCH_NUM_RE = re.compile(r'production batch (\d+(?:\.\d+)?)')

N_BINS = 50


def _advafab_batch_group(batch_name):
    if not isinstance(batch_name, str):
        return "Other batches"
    m = _BATCH_NUM_RE.search(batch_name)
    if m and float(m.group(1)) in ADVAFAB_NEW_BATCHES:
        return "Batches 6.2–9"
    return "Other batches"


def load_and_filter():
    df, data_date = parquet_to_df(Path(f"{DATA}/df_pixel_modules.parquet"), columns=COLS)
    prod = df[
        df["MODULE.IS_PREPRODUCTION_MODULE"].ne(True)
        & df["MODULE.serialNumber"].str.contains("20UP[IG]M[0125S][345]", na=False)
        & df["PCB_0.PCB_BOM_VERSION"].str.startswith("2", na=False)
        & df["PCB_0.PCB_DESIGN_VERSION"].isin(["4", "5"])
    ].copy()
    prod["vendor"] = prod["BARE_MODULE_0.VENDOR"].map(VENDOR_MAP)
    both = prod[prod[IW_COL].notna() & prod[FW_COL].notna()].copy()
    both["advafab_group"] = both["BARE_MODULE_0.batch_number"].apply(_advafab_batch_group)
    return both, data_date


def build_per_chip_df(df):
    """Return one row per (module, FE chip) with IW and FW disconnected pixel counts."""
    frames = []
    for i, (iw_fe, fw_fe) in enumerate(zip(IW_FE_COLS, FW_FE_COLS), start=1):
        chip = df[["vendor", "advafab_group", iw_fe, fw_fe]].copy()
        chip = chip.rename(columns={iw_fe: "iw", fw_fe: "fw"})
        chip["fe"] = i
        frames.append(chip)
    chip_df = pd.concat(frames, ignore_index=True)
    return chip_df[chip_df["iw"].notna() & chip_df["fw"].notna()]


def _axis_limit(series, quantile=0.995):
    p = series.quantile(quantile)
    if p <= 0:
        return 10
    magnitude = 10 ** int(np.floor(np.log10(p)))
    return int(np.ceil(p / magnitude) * magnitude)


def _draw_panel(ax, iw, fw, lim, title, unit="entries"):
    bins = np.linspace(0, lim, N_BINS + 1)
    h, xedges, yedges = np.histogram2d(iw, fw, bins=bins)
    h_masked = np.ma.masked_where(h == 0, h)
    norm = mcolors.LogNorm(vmin=1, vmax=max(h_masked.max(), 2))
    im = ax.pcolormesh(xedges, yedges, h_masked.T, norm=norm, cmap="YlOrRd")
    ax.plot([0, lim], [0, lim], color="steelblue", lw=1.2, ls="--", alpha=0.8, label="IW = FW")
    ax.set_xlim(0, lim)
    ax.set_ylim(0, lim)
    ax.set_title(title)
    ax.legend(fontsize=10, loc="upper left")
    n_clipped = int(((iw > lim) | (fw > lim)).sum())
    if n_clipped:
        ax.text(
            0.98, 0.05,
            f"{n_clipped} {'chip' if unit == 'chips' else 'module'}{'s' if n_clipped > 1 else ''} outside range",
            transform=ax.transAxes, ha="right", va="bottom", fontsize=9, color="gray",
        )
    return im


def _add_cbar(fig, ax, im, unit):
    cbar = fig.colorbar(im, ax=ax, pad=0.01)
    cbar.set_label(f"{'Chips' if unit == 'chips' else 'Modules'} / bin", fontsize=10)


# ── per-module figures ────────────────────────────────────────────────────────

def plot_2d_hist(df, data_date):
    fig, axes = plt.subplots(2, 2, figsize=(11, 10))
    axes = axes.flatten()
    for ax, vendor in zip(axes, VENDOR_ORDER):
        sub = df[df["vendor"] == vendor]
        lim = max(_axis_limit(sub[IW_COL]), _axis_limit(sub[FW_COL]))
        ax.set_xlabel("Disconnected pixels at Initial Warm")
        ax.set_ylabel("Disconnected pixels at Final Warm")
        im = _draw_panel(ax, sub[IW_COL].values, sub[FW_COL].values, lim,
                         f"{vendor}  (n = {len(sub):,})")
        _add_cbar(fig, ax, im, "modules")
    fig.suptitle("Disconnected Pixels: Initial Warm vs Final Warm", fontsize=14, y=1.01)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    _save(fig, f"{OUTPUT}/disconnected_pixels_iw_vs_fw.png")


def plot_advafab_batch_groups(df, data_date):
    adva = df[df["vendor"] == "Advafab"]
    lim = _axis_limit(pd.concat([adva[IW_COL], adva[FW_COL]]))
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    for ax, group in zip(axes, ["Batches 6.2–9", "Other batches"]):
        sub = adva[adva["advafab_group"] == group]
        ax.set_xlabel("Disconnected pixels at Initial Warm")
        ax.set_ylabel("Disconnected pixels at Final Warm")
        im = _draw_panel(ax, sub[IW_COL].values, sub[FW_COL].values, lim,
                         f"Advafab — {group}  (n = {len(sub):,})")
        _add_cbar(fig, ax, im, "modules")
    fig.suptitle("Advafab: Disconnected Pixels IW vs FW by Batch Group", fontsize=13, y=1.02)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    _save(fig, f"{OUTPUT}/disconnected_pixels_iw_vs_fw_advafab_batches.png")


# ── per-chip figures ──────────────────────────────────────────────────────────

def plot_2d_hist_perchip(chip_df, data_date):
    fig, axes = plt.subplots(2, 2, figsize=(11, 10))
    axes = axes.flatten()
    for ax, vendor in zip(axes, VENDOR_ORDER):
        sub = chip_df[chip_df["vendor"] == vendor]
        lim = max(_axis_limit(sub["iw"]), _axis_limit(sub["fw"]))
        ax.set_xlabel("Disconnected pixels / chip at Initial Warm")
        ax.set_ylabel("Disconnected pixels / chip at Final Warm")
        im = _draw_panel(ax, sub["iw"].values, sub["fw"].values, lim,
                         f"{vendor}  (n = {len(sub):,} chips)", unit="chips")
        _add_cbar(fig, ax, im, "chips")
    fig.suptitle("Disconnected Pixels per Chip: Initial Warm vs Final Warm", fontsize=14, y=1.01)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    _save(fig, f"{OUTPUT}/disconnected_pixels_iw_vs_fw_perchip.png")


def plot_advafab_batch_groups_perchip(chip_df, data_date):
    adva = chip_df[chip_df["vendor"] == "Advafab"]
    lim = _axis_limit(pd.concat([adva["iw"], adva["fw"]]))
    fig, axes = plt.subplots(1, 2, figsize=(12, 5))
    for ax, group in zip(axes, ["Batches 6.2–9", "Other batches"]):
        sub = adva[adva["advafab_group"] == group]
        ax.set_xlabel("Disconnected pixels / chip at Initial Warm")
        ax.set_ylabel("Disconnected pixels / chip at Final Warm")
        im = _draw_panel(ax, sub["iw"].values, sub["fw"].values, lim,
                         f"Advafab — {group}  (n = {len(sub):,} chips)", unit="chips")
        _add_cbar(fig, ax, im, "chips")
    fig.suptitle("Advafab: Disconnected Pixels per Chip IW vs FW by Batch Group", fontsize=13, y=1.02)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    _save(fig, f"{OUTPUT}/disconnected_pixels_iw_vs_fw_perchip_advafab_batches.png")


def _save(fig, path):
    out = Path(path)
    out.parent.mkdir(exist_ok=True)
    fig.savefig(out)
    plt.close(fig)
    print(f"Saved {out}")


def main():
    df, data_date = load_and_filter()
    print(f"Modules with both IW and FW data: {len(df):,}")
    for v in VENDOR_ORDER:
        print(f"  {v}: {(df['vendor'] == v).sum():,}")

    plot_2d_hist(df, data_date)

    adva = df[df["vendor"] == "Advafab"]
    for g in ["Batches 6.2–9", "Other batches"]:
        print(f"  Advafab {g}: {(adva['advafab_group'] == g).sum():,}")
    plot_advafab_batch_groups(df, data_date)

    chip_df = build_per_chip_df(df)
    print(f"\nChips with both IW and FW data: {len(chip_df):,}")
    for v in VENDOR_ORDER:
        print(f"  {v}: {(chip_df['vendor'] == v).sum():,}")

    plot_2d_hist_perchip(chip_df, data_date)

    adva_chip = chip_df[chip_df["vendor"] == "Advafab"]
    for g in ["Batches 6.2–9", "Other batches"]:
        print(f"  Advafab {g}: {(adva_chip['advafab_group'] == g).sum():,}")
    plot_advafab_batch_groups_perchip(chip_df, data_date)


if __name__ == "__main__":
    main()
