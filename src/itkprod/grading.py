"""Shared constants, helpers, and data-loading for the graded-parquet (yield) analyses.

Import from this module rather than duplicating definitions across scripts.
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
from matplotlib.lines import Line2D
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
import seaborn as sns
from matplotlib.axes import Axes
from matplotlib.figure import Figure

from itkprod.clusters import cern_japan_module_mask
from itkprod.io import load_json
from itkprod.paths import GRADED_PARQUET, GRADED_V100_PARQUET, METADATA

# ---------------------------------------------------------------------------
# Paths
# ---------------------------------------------------------------------------

PARQUET = str(GRADED_PARQUET)  # produced by monitoring/grade.py


def data_date_str(parquet: str = PARQUET) -> str:
    """Date stamp of the data file (its mtime), e.g. '2026-11-11'."""
    return datetime.date.fromtimestamp(Path(parquet).stat().st_mtime).isoformat()


def add_source_note(fig: Figure, parquet: str = PARQUET, criteria_note: bool = False) -> None:
    """Stamp a small bottom-right footnote with the data file's date on a figure.

    criteria_note=True also stamps CRITERIA_NOTE bottom-left (use on yield plots).
    """
    date_str = datetime.date.fromtimestamp(Path(parquet).stat().st_mtime).isoformat()
    fig.text(0.99, 0.01, f"Data: {date_str}", ha="right", va="bottom",
              fontsize=8, color="gray")
    if criteria_note:
        fig.text(0.01, 0.01, CRITERIA_NOTE, ha="left", va="bottom",
                 fontsize=11, color="#444444", style="italic")

# ---------------------------------------------------------------------------
# Stage sets
# ---------------------------------------------------------------------------

FC_STAGES: frozenset[str] = frozenset({
    "MODULE/FINAL_COLD",
    "MODULE/FINAL_METROLOGY",
    "MODULE/COMPLETE",
    "MODULE/QC_STATUS",
    "MODULE/RECEPTION",
    "MODULE/TAB_CUTTING",
    "MODULE/DETECTOR_FINAL",
    "MODULE/LOADED",  # canonical code for any post-loading stage, see normalize_stage_codes
})

UG_STAGES: frozenset[str] = frozenset({
    "MODULE/UNHAPPY",
    "MODULE/GRAVEYARD",
})

# Excluded from both numerator and denominator (and from all-module counts).
EXCLUDED_STAGES: frozenset[str] = frozenset({"MODULE/NOTCONSIDEREDINYIELDS"})

# Stage-code prefixes of objects a module is loaded onto (OB module cells, IS
# loaded local supports). A module at any of these stages has finished module
# QC; their UNHAPPY / GRAVEYARD stages are failures after loading.
LOADED_STAGE_PREFIXES: tuple[str, ...] = ("OB_LOADED_MODULE_CELL/", "LLS/")
RAW_STAGE_COL = "MODULE.currentStage_code_raw"

# "Stuck": not completed (not FC_STAGES / UG_STAGES), assembled (first
# MODULE/INIT) more than STUCK_MIN_AGE_DAYS ago (~2x the median assembly ->
# completion time) AND no stage change for more than STUCK_MIN_IDLE_DAYS.
# Stuck modules are counted in the yield denominator as failures.
STUCK_MIN_AGE_DAYS = 165
STUCK_MIN_IDLE_DAYS = 90
STUCK_COL = "_is_stuck"


def add_stuck_flag(df: pd.DataFrame, ref_date: pd.Timestamp) -> pd.DataFrame:
    """Add STUCK_COL (bool) in place, measuring ages/idle times up to ref_date."""
    def _init_and_last(stages):
        init = last = pd.NaT
        try:
            for e in stages:
                t = pd.to_datetime(e["dateTime"], utc=True)
                if pd.isna(init) and e.get("code") == "MODULE/INIT":
                    init = t
                last = t
        except TypeError:
            pass
        return init, last
    il = df["MODULE.stages"].apply(_init_and_last)
    age  = (ref_date - pd.to_datetime([x[0] for x in il], utc=True)).days
    idle = (ref_date - pd.to_datetime([x[1] for x in il], utc=True)).days
    done = df["MODULE.currentStage_code"].isin(FC_STAGES | UG_STAGES)
    df[STUCK_COL] = (~done & (np.asarray(age) > STUCK_MIN_AGE_DAYS)
                     & (np.asarray(idle) > STUCK_MIN_IDLE_DAYS))
    return df


def normalize_stage_codes(df: pd.DataFrame) -> pd.DataFrame:
    """Map post-loading stage codes onto the module stage vocabulary, and drop
    EXCLUDED_STAGES rows.

    '<loaded prefix>/UNHAPPY' and '/GRAVEYARD' -> 'MODULE/UNHAPPY' / 'MODULE/GRAVEYARD';
    every other '<loaded prefix>/...' -> 'MODULE/LOADED' (in FC_STAGES). The
    original code is kept in RAW_STAGE_COL.
    """
    stage = df["MODULE.currentStage_code"]
    df = df.assign(**{RAW_STAGE_COL: stage})
    loaded = stage.fillna("").str.startswith(LOADED_STAGE_PREFIXES)
    suffix = stage.str.rsplit("/", n=1).str[-1]
    new = stage.where(~loaded, "MODULE/LOADED")
    failed = loaded & suffix.isin(["UNHAPPY", "GRAVEYARD"])
    new = new.where(~failed, "MODULE/" + suffix)
    df["MODULE.currentStage_code"] = new
    return df[~df["MODULE.currentStage_code"].isin(EXCLUDED_STAGES)]

# ---------------------------------------------------------------------------
# FINAL_COLD E_SUMMARY data-availability columns
# ---------------------------------------------------------------------------

COLD_ESUMMARY_COLS: list[str] = [
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.ADC_CALIBRATION.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.ANALOG_READBACK.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.DATA_TRANSMISSION.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.INJECTION_CAPACITANCE.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.MIN_HEALTH_TEST.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.PIXEL_FAILURE_ANALYSIS.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.SLDO.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.TUNING_TUNED.data_available",
    "GRADING.MODULE/FINAL_COLD.E_SUMMARY.VCAL_CALIBRATION.data_available",
]

# ---------------------------------------------------------------------------
# Grade columns
# ---------------------------------------------------------------------------

# "yellow" is a derived column added in-memory by load_quads() / load_triplets():
#   yellow = GRADING.GRADE.loadable AND NOT GRADING.GRADE.green
#          = passes at least one loadable grading profile (electrical + non-electrical
#            combination) but does NOT pass the strict green profile.
GRADE_COLS: dict[str, str] = {
    "green":  "GRADING.GRADE.green",
    "yellow": "GRADING.GRADE.yellow",
}

LOADABLE_COL     = "GRADING.GRADE.loadable"
YELLOW_GRADE_COL = GRADE_COLS["yellow"]

# (category, marker color, marker edge color, legend label) — scatter+line yield plots.
# Tiers from module-grading branch karri/loadable-5pct-badpix-cc (upstream v1.0.0 +
# green allows <=5% bad pixels/chip without CC, modules_with_cc allows <=2 CC/chip):
#   green ⊂ loadable ⊂ electrical_loadable_nonel_no_requirements
TIER_STYLE: list[tuple[str, str, str, str]] = [
    ("green",                                      "green",   "green",     "Green"),
    ("loadable",                                   "green",   "green",     "Loadable Up to 5%"),
    ("electrical_loadable_nonel_no_requirements",  "yellow",  "goldenrod", "Loadable Up to 5% & No Non-el"),
]
# Yield plots show only the two loadable tiers (green dropped for simplicity);
# tables keep all three via TIER_COLS.
CATEGORY_PLOT_STYLE: list[tuple[str, str, str, str]] = TIER_STYLE[1:]

# Comparison baseline: loadable under upstream module-grading v1.0.0 (1.2% bad
# pixels, <= 2 CC/module, OB flatness), graded from the same export. Added to
# frames by add_v100_loadable(); plotted as a grey series.
V100_PARQUET = str(GRADED_V100_PARQUET)
V100_CAT = "loadable_v100"
V100_COL = f"GRADING.GRADE.{V100_CAT}"
V100_STYLE: tuple[str, str, str, str] = (V100_CAT, "#bdbdbd", "#757575", "Loadable v1.0.0")


def loadable_dates(parquet: str = V100_PARQUET) -> pd.Series:
    """Serial number -> date each loadable module (LOADABLE_COL in `parquet`) became loadable:
    its Final Cold E_SUMMARY date, else the latest MODULE/FINAL_COLD sign-off, else the latest
    move to MODULE/COMPLETE (same dating as the cumulative yield plots). Empty if the parquet
    is missing."""
    if not Path(parquet).exists():
        return pd.Series(dtype="datetime64[ns, UTC]")
    df = pd.read_parquet(parquet, columns=["MODULE.serialNumber", LOADABLE_COL, FC_DATE_COL, "MODULE.stages"])
    df = df[df[LOADABLE_COL].fillna(False).astype(bool)]

    def _latest(stages, suffix):
        try:
            return max((pd.to_datetime(e["dateTime"], utc=True) for e in stages
                        if str(e.get("code", "")).endswith(suffix)), default=pd.NaT)
        except TypeError:
            return pd.NaT

    date = pd.to_datetime(df[FC_DATE_COL], utc=True, errors="coerce")
    for suffix in ("/FINAL_COLD", "/COMPLETE"):
        missing = date.isna()
        date[missing] = df.loc[missing, "MODULE.stages"].apply(lambda st, s=suffix: _latest(st, s))
    return pd.Series(date.to_numpy(), index=df["MODULE.serialNumber"].to_numpy()).dropna()


def add_v100_loadable(*frames: pd.DataFrame, parquet: str = V100_PARQUET) -> bool:
    """Add V100_COL (bool) in place to each frame, matched on serial number.

    Stuck modules count as failed (as for the other tiers); modules missing from
    the v1.0.0 grading are False. Returns False (and adds nothing) if the
    v1.0.0 parquet doesn't exist.
    """
    if not Path(parquet).exists():
        return False
    v = pd.read_parquet(parquet, columns=["MODULE.serialNumber", LOADABLE_COL])
    v = v.drop_duplicates("MODULE.serialNumber").set_index("MODULE.serialNumber")[LOADABLE_COL] == 1
    for df in frames:
        col = df["MODULE.serialNumber"].map(v).fillna(False).astype(bool)
        if STUCK_COL in df.columns:
            col &= ~df[STUCK_COL]
        df[V100_COL] = col
    return True


# Footnote for yield plots: the electrical bad-pixel allowance behind "loadable".
CRITERIA_NOTE = "Up to 5% bad pixels per chip"

# (category, legend label, color) — single-color yield lines/legend swatches
YIELD_LINE_STYLE: list[tuple[str, str, tuple]] = [
    ("green",  "Green",       sns.color_palette("tab10")[2]),
    ("yellow", "Loadable",(0.85, 0.75, 0.0)),
]

# category -> parquet column for the three yield tiers (green, loadable, no non-el req.)
TIER_COLS: dict[str, str] = {cat: f"GRADING.GRADE.{cat}" for cat, *_ in TIER_STYLE}

FC_DATE_COL = "MODULE.MODULE/FINAL_COLD.E_SUMMARY.date"

# Final Cold / Unhappy Complete / Unhappy Incomplete / Graveyard colors, shared
# by every yield-vs-bin right axis so they read as one system.
# "Unhappy Complete"   — reached Final Cold before being moved to Unhappy
# "Unhappy Incomplete" — removed from flow before completing Final Cold
FC_UG_COLORS: dict[str, str] = {
    "fc":                 "#4c96d7",
    "unhappy_complete":   "#ffb300",   # amber / yellow-orange
    "unhappy_incomplete": "#f57c00",   # orange / red-orange
    "graveyard":          "#888888",
    "stuck":              "#9575cd",   # purple
}


LEGEND_FONTSIZE = 17

# A yield point is drawn hollow ("too early to tell") when its bin has fewer
# than RELIABLE_MIN_N modules in the denominator, or (when n_all is known) less
# than RELIABLE_MIN_COMPLETION of the bin's modules have an outcome yet.
RELIABLE_MIN_N = 20
RELIABLE_MIN_COMPLETION = 0.5


def make_yield_figure(title: str, figsize: tuple[float, float]):
    """Return (fig, ax_yield, ax_outcome): yield panel on top, outcome-composition
    panel below, sharing the x-axis. Pass both axes to draw_yield_plot_axes."""
    fig, (ax, ax2) = plt.subplots(
        2, 1, sharex=True, figsize=figsize, constrained_layout=True,
        gridspec_kw={"height_ratios": [2, 1]},
    )
    # Title on the top axes (not fig.suptitle) so it centres over the plot,
    # not over plot + the legend placed outside on the right.
    ax.set_title(title, fontsize=28, pad=14)
    return fig, ax, ax2


def draw_yield_plot_axes(
    ax: Axes,
    ax2: Axes,
    x: np.ndarray,
    tbl: pd.DataFrame,
    xlabels: list[str],
    xlabel: str,
    right_mode: str,
    rotation: int = 45,
    legend_loc: str | None = None,
    categories: list[tuple[str, str, str, str]] = CATEGORY_PLOT_STYLE,
) -> None:
    """Shared body for every yield-vs-bin plot (by month/quarter or by batch,
    per-cluster or all-clusters), drawn on two stacked panels from
    make_yield_figure:

      ax  (top)    — yield % per grade category (lines + markers). Markers are
                     hollow for unreliable bins (see RELIABLE_MIN_N / RELIABLE_MIN_COMPLETION).
      ax2 (bottom) — stacked Final Cold / Unhappy Complete / Unhappy Incomplete /
                     Stuck / Graveyard per bin (Graveyard on top).

    `tbl` must have a `yield_<cat>` column (0-100) for each `categories` entry
    present, plus `n_fc` / `n_uh_c` / `n_uh_i` / `n_gr` (and optionally `n_st`).

    right_mode="count"    — bottom panel is raw module counts, labelled with the
                            bin total; use when bins carry their own natural total.
    right_mode="fraction" — bottom panel is each outcome's share of `n_all` (a
                            required column: all modules assembled in the bin),
                            labelled with the % of the bin that has an outcome.
    """
    # Stacked bottom -> top; Graveyard on top.
    segments = [
        ("n_fc",   "fc",                 "Final Cold"),
        ("n_uh_c", "unhappy_complete",   "Unhappy Complete"),
        ("n_uh_i", "unhappy_incomplete", "Unhappy Incomplete"),
        ("n_st",   "stuck",              "Stuck"),
        ("n_gr",   "graveyard",          "Graveyard"),
    ]
    segments = [seg for seg in segments if seg[0] in tbl.columns]
    counts = {col: tbl[col].to_numpy(dtype=float) for col, *_ in segments}
    n_denom = sum(counts.values())
    n_all = tbl["n_all"].to_numpy(dtype=float) if right_mode == "fraction" else None
    with np.errstate(invalid="ignore", divide="ignore"):
        completion = np.where(n_all > 0, n_denom / n_all, 0.0) if n_all is not None else None

    reliable = n_denom >= RELIABLE_MIN_N
    if completion is not None:
        reliable &= completion >= RELIABLE_MIN_COMPLETION

    # --- top panel: yield ---
    for cat, color, edgecolor, label in categories:
        ycol = f"yield_{cat}"
        if ycol not in tbl.columns:
            continue
        y = tbl[ycol].to_numpy(dtype=float)
        ax.plot(x, y, color=edgecolor, linewidth=2.5, alpha=0.8, zorder=2)
        face = [color if r else "white" for r in reliable]
        ax.scatter(x, y, s=150, facecolors=face, edgecolors=edgecolor, linewidths=2, zorder=3)
        # Legend proxy (filled), independent of whether the first point is hollow.
        ax.plot([], [], marker="o", color=edgecolor, markerfacecolor=color,
                markeredgecolor=edgecolor, markersize=13, linewidth=2.5, label=label)
    ax.set_ylim(0, 105)
    ax.set_ylabel("Yield (%)")
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right",
            va="top", fontsize=12, color="gray", zorder=5)
    ax.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.grid(axis="y", linestyle="--", linewidth=1.0, alpha=0.5, zorder=0)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)

    # --- bottom panel: outcome composition ---
    if right_mode == "fraction":
        with np.errstate(invalid="ignore", divide="ignore"):
            values = {c: np.where(n_all > 0, v / n_all, 0.0) for c, v in counts.items()}
    elif right_mode == "count":
        values = counts
    else:
        raise ValueError(f"unknown right_mode: {right_mode!r}")

    bottom = np.zeros(len(x))
    for col, color_key, label in segments:
        ax2.bar(x, values[col], bottom=bottom, color=FC_UG_COLORS[color_key], alpha=0.40,
                width=0.7, zorder=2, label=label, edgecolor="white", linewidth=0.5)
        bottom = bottom + values[col]

    label_rot = 90 if len(x) > 14 else 0
    if right_mode == "fraction":
        texts = [f"{100 * c:.0f}%" for c in completion]
        ax2.set_ylabel("Status")
        ax2.set_ylim(0, 1.55 if label_rot else 1.3)
        ax2.set_yticks([0, 0.5, 1.0])
        ax2.yaxis.set_major_formatter(mticker.FuncFormatter(lambda v, _: f"{v:.0%}"))
    else:
        texts = [f"{int(n)}" for n in n_denom]
        ax2.set_ylabel("Status")
        ax2.set_ylim(0, bottom.max() * (1.55 if label_rot else 1.3) if bottom.max() else 1)
        ax2.yaxis.set_major_locator(mticker.MaxNLocator(3, integer=True))
    for xi, top, txt in zip(x, bottom, texts):
        ax2.text(xi, top, f" {txt}" if label_rot else txt, ha="center", va="bottom",
                 fontsize=12, color="#333333", rotation=label_rot)
    ax2.grid(axis="y", linestyle="--", linewidth=0.8, alpha=0.4, zorder=0)
    ax2.xaxis.grid(False)
    ax2.set_axisbelow(True)

    ax2.set_xlim(-0.7, len(x) - 0.3)
    ax2.set_xlabel(xlabel)
    ax2.set_xticks(x)
    ax2.set_xticklabels(xlabels, rotation=rotation, ha="center" if rotation in (0, 90) else "right")

    # Legend: yield entries, a hollow-marker key, then outcomes top-of-stack first.
    handles_l, labels_l = ax.get_legend_handles_labels()
    handles_r, labels_r = ax2.get_legend_handles_labels()
    hollow = Line2D([], [], marker="o", linestyle="", markerfacecolor="white",
                    markeredgecolor="#555555", markersize=11)
    note = (f"Hollow: < {RELIABLE_MIN_N} modules"
            + (f"\nor < {RELIABLE_MIN_COMPLETION:.0%} completed" if completion is not None else ""))
    handles = handles_l + [hollow] + handles_r[::-1]
    labels = labels_l + [note] + labels_r[::-1]
    if legend_loc is None:
        ax.figure.legend(handles, labels, loc="outside right center", ncol=1,
                         framealpha=0.85, fontsize=LEGEND_FONTSIZE)
    else:
        ax.legend(handles, labels, loc=legend_loc, framealpha=0.85, fontsize=LEGEND_FONTSIZE)

# ---------------------------------------------------------------------------
# Cluster display names
# ---------------------------------------------------------------------------

SHORT: dict[str, str] = {
    "PIXEL_MODULE_CERN":         "CERN",
    "PIXEL_MODULE_CERN_JAPAN":   "CERN_JAPAN",
    "PIXEL_MODULE_FRANCE":       "France",
    "PIXEL_MODULE_GERMANY_BMBF": "Germany_BMBF",
    "PIXEL_MODULE_GERMANY_MPI":  "Germany_MPI",
    "PIXEL_MODULE_ITALY":        "Italy",
    "PIXEL_MODULE_JAPAN":        "Japan",
    "PIXEL_MODULE_UK":           "UK",
    "PIXEL_MODULE_USA":          "USA",
}

# ---------------------------------------------------------------------------
# CERN-Japan cluster
# ---------------------------------------------------------------------------
# Japan-assembled modules shipped to CERN mid-pipeline (before completing QC) are
# their own flow; same rule as itkprod.clusters.apply_cern_japan_cluster
# (configured in metadata/cern_japan_config.json).
CERN_JAPAN_CLUSTER = "PIXEL_MODULE_CERN_JAPAN"


def apply_cern_japan_cluster(df: pd.DataFrame) -> pd.DataFrame:
    """Reclassify Japan-assembled modules shipped to CERN before completing QC as CERN_JAPAN."""
    df = df.copy()
    df.loc[cern_japan_module_mask(df), "MODULE.cluster_code"] = CERN_JAPAN_CLUSTER
    return df

# ---------------------------------------------------------------------------
# Module category (OB / OE / IS thick / IS thin)
# ---------------------------------------------------------------------------

MODULE_CATEGORY_COL = "_module_category"

# Canonical display order — outermost to innermost
MODULE_CATEGORY_ORDER: list[str] = ["OB", "OE", "IS thick", "IS thin"]


# Clusters where module_system is incorrectly recorded as IS in the source data.
# All modules at these sites are OB; the bad system tag is a known data issue.
_IS_MISASSIGNED_AS_OB_CLUSTERS: frozenset[str] = frozenset({
    "PIXEL_MODULE_FRANCE",
    "PIXEL_MODULE_GERMANY_BMBF",
    "PIXEL_MODULE_CERN",
})

# Fallback cluster → module_system mapping used when GRADING.MODULE.module_system
# is absent from the parquet (schema change in newer exports).  Derived from the
# known ITk pixel production assignments:
#   OB  — FRANCE, GERMANY_BMBF, CERN (these were mis-labelled IS in older data)
#   EC  — JAPAN, ITALY, CERN_JAPAN (outer-endcap assembly sites)
#   IS  — UK, USA, GERMANY_MPI (inner-system assembly sites)
_CLUSTER_TO_MODULE_SYSTEM: dict[str, str] = {
    "PIXEL_MODULE_FRANCE":       "OB",
    "PIXEL_MODULE_GERMANY_BMBF": "OB",
    "PIXEL_MODULE_CERN":         "OB",
    "PIXEL_MODULE_CERN_JAPAN":   "EC",
    "PIXEL_MODULE_JAPAN":        "EC",
    "PIXEL_MODULE_ITALY":        "EC",
    "PIXEL_MODULE_UK":           "IS",
    "PIXEL_MODULE_USA":          "IS",
    "PIXEL_MODULE_GERMANY_MPI":  "IS",
}


def add_module_category(df: pd.DataFrame, combine_ob_cf: bool = True) -> pd.DataFrame:
    """Add MODULE_CATEGORY_COL to df, classifying each quad module as one of:
      OB       — module_system in {'OB', 'OB-CF'} (combine_ob_cf=True, default)
                 or module_system == 'OB' only (combine_ob_cf=False)
      OB-CF    — module_system == 'OB-CF' (only when combine_ob_cf=False;
                 OB-CF = combined-flow, modules assembled directly onto a stave cell)
      OE       — module_system == 'EC'
      IS thick — module_system == 'IS' AND module_type == 'L2_quad'
      IS thin  — module_system == 'IS' AND module_type == 'L1_quad'

    Unclassified rows (module_system or module_type missing / unrecognised)
    are left as pd.NA.

    Primary source: GRADING.MODULE.module_system from the parquet.
    Data-quality patch: modules at FRANCE, GERMANY_BMBF, and CERN clusters that
    carry module_system='IS' are misassigned in the source data — those sites are
    OB-only assembly sites.  They are reclassified to OB here.

    Fallback (when GRADING.MODULE.module_system is absent from the parquet):
    module system is inferred from MODULE.cluster_code via _CLUSTER_TO_MODULE_SYSTEM.
    """
    df  = df.copy()
    typ = df["GRADING.MODULE.module_type"]

    if "GRADING.MODULE.module_system" in df.columns:
        sys = df["GRADING.MODULE.module_system"].copy()
        # Patch: force IS → OB for known misassigned clusters
        misassigned = (sys == "IS") & df["MODULE.cluster_code"].isin(_IS_MISASSIGNED_AS_OB_CLUSTERS)
        sys[misassigned] = "OB"
    else:
        # GRADING.MODULE.module_system absent — derive from cluster code
        sys = df["MODULE.cluster_code"].map(_CLUSTER_TO_MODULE_SYSTEM)

    cat = pd.Series(pd.NA, index=df.index, dtype=object)
    if combine_ob_cf:
        cat[sys.isin({"OB", "OB-CF"})]              = "OB"
    else:
        cat[sys == "OB"]                             = "OB"
        cat[sys == "OB-CF"]                          = "OB-CF"
    cat[sys == "EC"]                                 = "OE"
    cat[(sys == "IS") & (typ == "L2_quad")]          = "IS thick"
    cat[(sys == "IS") & (typ == "L1_quad")]          = "IS thin"
    df[MODULE_CATEGORY_COL] = cat
    return df

# ---------------------------------------------------------------------------
# Vendor colours and batch helpers
# ---------------------------------------------------------------------------

VENDOR_COLORS: dict[str, tuple] = {
    "HPK":     sns.color_palette("tab10")[0],
    "Advafab": sns.color_palette("tab10")[1],
    "IZM":     sns.color_palette("tab10")[2],
    "Other":   sns.color_palette("tab10")[7],
}

_MONTH_ABBR: dict[str, str] = {
    "January": "Jan", "February": "Feb", "March": "Mar", "April": "Apr",
    "May": "May", "June": "Jun", "July": "Jul", "August": "Aug",
    "September": "Sep", "October": "Oct", "November": "Nov", "December": "Dec",
}


def format_failure_label(key: str, details: dict) -> str:
    """Human-readable label for one entry from a GRADING.FAILURE.* JSON blob.

    Maps the raw dot-separated key + reason to a concise string:
      E_SUMMARY.ANALOG_READBACK.AR_VDDA_TRIM / out_of_range → "Failed: ANALOG_READBACK AR_VDDA_TRIM"
      E_SUMMARY.SLDO                          / data_unavailable → "Missing: SLDO"
      IV_MEASURE.passed_QC                    / out_of_range → "Failed: IV passed_QC"
    """
    reason = details.get("reason", "")
    parts  = key.split(".")

    if parts[0] == "IV_MEASURE":
        param  = ".".join(parts[1:])
        prefix = "Missing" if reason == "data_unavailable" else "Failed"
        return f"{prefix}: IV {param}"

    if parts[0] == "E_SUMMARY" and len(parts) >= 2:
        test  = parts[1]
        if reason == "data_unavailable":
            return f"Missing: {test}"
        param = ".".join(parts[2:]) if len(parts) > 2 else ""
        return f"Failed: {test} {param}".rstrip()

    prefix = "Missing" if reason == "data_unavailable" else "Failed"
    return f"{prefix}: {key}"


def vendor(batch_name: str) -> str:
    """Return vendor key (HPK / Advafab / IZM / Other) from a batch name."""
    name = str(batch_name)
    if name.startswith("HPK"):      return "HPK"
    if name.startswith("Advafab"):  return "Advafab"
    if name.startswith("IZM"):      return "IZM"
    return "Other"


def short_batch_label(name: str) -> str:
    """Shorten a bare module batch name for axis labels.

    'HPK-HPK in-kind Quad Bare Module production batch 48'        → 'HPK #48'
    'IZM Quad Bare Module production batch 14 (May 2025)'          → 'IZM #14 (May 2025)'
    'Advafab ... batch 2 (new UBM vendor - July/August 2025)'      → 'Advafab #2 (Jul/Aug 2025)'
    """
    if not isinstance(name, str):
        return "Other (no batch)"
    v = vendor(name)
    num = re.search(r"batch\s+(\d+)", name)
    num_str = f"#{num.group(1)}" if num else ""
    date = re.search(r"\(([^)]+)\)", name)
    date_str = f" ({date.group(1)})" if date else ""
    date_str = date_str.replace("new UBM vendor -", "").replace(" with laser pre-grooving", "")
    for full, abbr in _MONTH_ABBR.items():
        date_str = date_str.replace(full, abbr)
    return f"{v} {num_str}{date_str}".strip()


_VENDOR_ABBR = {"HPK": "HPK", "Advafab": "Adv", "IZM": "IZM"}


def compact_batch_label(name: str) -> str:
    """Very short batch label for crowded axes: 'Adv 12', 'HPK 48', 'IZM 7'."""
    if not isinstance(name, str):
        return "no batch"
    v = vendor(name)
    num = re.search(r"batch\s+(\d+)", name)
    abbr = _VENDOR_ABBR.get(v, v)
    if num:
        return f"{abbr} {num.group(1)}"
    if "pre-production" in name:
        # e.g. 'Advafab V2 Micron150 Quad Bare Module last pre-production batch' -> 'Adv pre Micron150'
        sensor = re.search(r"V\d+\s+(\S+)\s+Quad", name)
        return f"{abbr} pre" + (f" {sensor.group(1)}" if sensor else "")
    return short_batch_label(name).replace(v, abbr, 1)


def batch_median_dates(df: pd.DataFrame, batch_col: str = "BARE_MODULE_0.batch_number") -> pd.Series:
    """Median MODULE.cts timestamp per batch, in one grouped pass (indexed by batch_col).

    Prefer this over filtering df once per batch in a sort key: on a wide
    (many-column) DataFrame, `df[df[batch_col] == b]` reindexes every column
    each call, which is O(n_batches * n_columns) instead of one O(n_rows) pass.
    """
    cts = pd.to_datetime(df["MODULE.cts"], utc=True, errors="coerce")
    return cts.groupby(df[batch_col]).median()


# ---------------------------------------------------------------------------
# Failure classification
# ---------------------------------------------------------------------------

FAILURE_PRIORITY: list[tuple[str, str]] = [
    ("IV Measure",            "IV_MEASURE"),
    ("Analog Readback",       "E_SUMMARY.ANALOG_READBACK"),
    ("SLDO",                  "E_SUMMARY.SLDO"),
    ("Data Transmission",     "E_SUMMARY.DATA_TRANSMISSION"),
    ("ADC Calibration",       "E_SUMMARY.ADC_CALIBRATION"),
    ("VCal Calibration",      "E_SUMMARY.VCAL_CALIBRATION"),
    ("Injection Capacitance", "E_SUMMARY.INJECTION_CAPACITANCE"),
    ("LP Mode",               "E_SUMMARY.LP_MODE"),
    ("Min Health Test",       "E_SUMMARY.MIN_HEALTH_TEST"),
    ("Tuning",                "E_SUMMARY.TUNING_TUNED"),
    ("Pixel Failure Analysis","E_SUMMARY.PIXEL_FAILURE_ANALYSIS"),
    ("Disabled Columns",      "E_SUMMARY.GRADING.MODULE_DISABLED_COLUMNS_NUMBER"),
    ("Bad Pixels",            "E_SUMMARY.MODULE_BAD_PIXEL_NUMBER"),
]

# Optional per-category value filter: a module only counts for a category if
# at least one matching failure entry satisfies the filter.  Keyed by the
# prefix string from FAILURE_PRIORITY.  Absent → no extra filter (any match counts).
FAILURE_PRIORITY_FILTER: dict[str, object] = {
    # Empty since the switch to upstream group failure analysis
    # (GRADING.FAILURE.electrical / .non_electrical): those blobs already report
    # each blocker as evaluated under the module's target path, so e.g. a CC
    # count tolerated by modules_with_cc never appears as a blocker.
}

CATEGORY_LABELS: list[str] = [lbl for lbl, _ in FAILURE_PRIORITY]
ALL_CATEGORY_LABELS: list[str] = CATEGORY_LABELS + ["Non-electrical", "Missing data only"]


def _classify_failures(failure_json: str) -> tuple[dict, set[str]] | None:
    """Parse a GRADING.FAILURE.* JSON blob; return (failures, real_keys), or None if empty/invalid."""
    try:
        failures = json.loads(failure_json)
    except (TypeError, json.JSONDecodeError):
        return None
    if not failures:
        return None
    real_keys = {k for k, v in failures.items() if v.get("reason") != "data_unavailable"}
    return failures, real_keys


def _key_matches_prefix(k: str, prefix: str) -> bool:
    """True if k is or is a child of prefix in a dot-separated path hierarchy.

    Failure blob keys carry a leading stage path (e.g. MODULE/FINAL_COLD.) that
    is absent from the short FAILURE_PRIORITY prefixes, so a plain startswith
    check misses every real match.  This helper anchors the prefix to a dot
    boundary anywhere in the key.
    """
    seg = "." + prefix
    return k == prefix or k.startswith(prefix + ".") or (seg + ".") in k or k.endswith(seg)


def _priority_matches(failures: dict, real_keys: set[str], prefix: str) -> bool:
    """True if any real failure key matches prefix AND passes the value filter (if any)."""
    filt = FAILURE_PRIORITY_FILTER.get(prefix)
    for k in real_keys:
        if _key_matches_prefix(k, prefix):
            if filt is None or filt(failures[k]):
                return True
    return False


def _unfiltered_real_keys(failures: dict, real_keys: set[str]) -> set[str]:
    """Remove keys that match a FAILURE_PRIORITY prefix but are excluded by its
    value filter (e.g. DC with actual ≤ 6144).  These are recognised electrical
    failures that didn't reach the category threshold; they should not cause the
    module to be classified as "Non-electrical".
    """
    excluded = set()
    for _, prefix in FAILURE_PRIORITY:
        filt = FAILURE_PRIORITY_FILTER.get(prefix)
        if filt is None:
            continue  # no filter for this category, nothing to strip
        for k in real_keys:
            if _key_matches_prefix(k, prefix) and not filt(failures[k]):
                excluded.add(k)
    return real_keys - excluded


def classify_module(failure_json: str) -> str:
    """Return the highest-priority exclusive failure category for one failing module.

    Real (out-of-range) failures are assigned first by priority order.
    Categories with a FAILURE_PRIORITY_FILTER are only matched when the filter
    passes (e.g. Disabled Columns requires actual > 6144).

    Keys that match a FAILURE_PRIORITY prefix but fail its value filter are
    stripped before the Non-electrical / Missing-data fallback so they do not
    incorrectly pull a module into "Non-electrical".

    Modules whose only failures are missing data → "Missing data only".
    """
    parsed = _classify_failures(failure_json)
    if parsed is None:
        return "Non-electrical"
    failures, real_keys = parsed

    for label, prefix in FAILURE_PRIORITY:
        if _priority_matches(failures, real_keys, prefix):
            return label

    # Strip keys excluded only by the value filter before the fallback decision.
    remaining = _unfiltered_real_keys(failures, real_keys)

    if remaining:
        return "Non-electrical"

    if any(v.get("reason") == "data_unavailable" for v in failures.values()):
        return "Missing data only"

    # No categorizable failures and no missing-data entries — exclude from plot.
    return None


def classify_module_all(failure_json: str) -> list[str]:
    """Return every matching real failure category for one failing module (inclusive —
    a module failing multiple test types appears in each of their categories).

    Falls back to ["Missing data only"] / ["Non-electrical"] the same way as
    classify_module().
    """
    parsed = _classify_failures(failure_json)
    if parsed is None:
        return ["Non-electrical"]
    failures, real_keys = parsed

    labels = [
        label for label, prefix in FAILURE_PRIORITY
        if _priority_matches(failures, real_keys, prefix)
    ]

    # For inclusive counting: also check for non-electrical failures independently.
    # Strip filter-excluded electrical keys, then look for anything that doesn't
    # match any FAILURE_PRIORITY prefix — those are genuine non-electrical failures
    # and should appear in the inclusive count even alongside electrical labels.
    remaining = _unfiltered_real_keys(failures, real_keys)
    non_elec = {
        k for k in remaining
        if not any(_key_matches_prefix(k, prefix) for _, prefix in FAILURE_PRIORITY)
    }
    if non_elec:
        labels.append("Non-electrical")

    if labels:
        return labels

    if any(v.get("reason") == "data_unavailable" for v in failures.values()):
        return ["Missing data only"]

    # No categorizable failures — exclude from plot.
    return []


# ---------------------------------------------------------------------------
# Failure-type classification (electrical vs non-electrical)
# ---------------------------------------------------------------------------

# Failure key prefixes that identify electrical test failures.  Everything else
# is treated as a non-electrical failure (metrology, parylene, visual inspection,
# wirebonding, wirebond-protection envelope, …).
ELEC_FAILURE_PREFIXES: tuple[str, ...] = ("E_SUMMARY.", "IV_MEASURE.")


def _is_elec_key(k: str) -> bool:
    """True if k is an electrical failure key (E_SUMMARY.* or IV_MEASURE.*).

    Keys carry a leading stage path (e.g. MODULE/FINAL_COLD.) so a plain
    startswith check misses every match; this anchors each prefix to a dot
    boundary anywhere in the key.
    """
    return any(("." + p) in k or k.startswith(p) for p in ELEC_FAILURE_PREFIXES)

# Ordered list of failure-type category strings, matching the return values of
# classify_failure_type() for failing modules — use for consistent table/plot order.
FAILURE_TYPE_CATEGORIES: list[str] = [
    "electrical_only",
    "non_elec_only",
    "both",
    "missing_data_only",
]

# Human-readable labels for each failure-type category (including "none" for
# passing modules, for display in combined tables).
FAILURE_TYPE_LABELS: dict[str, str] = {
    "none":              "No failure (passing)",
    "electrical_only":   "Electrical only",
    "non_elec_only":     "Non-electrical only",
    "both":              "Elec & non-elec",
    "missing_data_only": "Missing data only",
}


def merge_failure_blobs(el_json: str | None, nonel_json: str | None) -> str:
    """Merge electrical and non-electrical failure JSON blobs into one.

    Combines GRADING.FAILURE.electrical.green_electrical and
    GRADING.FAILURE.non_electrical.green_nonelectrical into a single JSON
    string suitable for passing to classify_failure_type() or classify_module().
    Keys from both dicts are merged; if the same key appears in both the
    electrical blob takes precedence.
    """
    merged: dict = {}
    for blob in (nonel_json, el_json):
        if not blob:
            continue
        try:
            merged.update(json.loads(blob))
        except (TypeError, json.JSONDecodeError):
            pass
    return json.dumps(merged) if merged else ""


def classify_failure_type(failure_json: str) -> str:
    """Classify a module's failure as electrical, non-electrical, both, or missing data.

    Pass the merged blob from merge_failure_blobs() to capture failures across
    both electrical (GRADING.FAILURE.electrical.green_electrical) and
    non-electrical (GRADING.FAILURE.non_electrical.green_nonelectrical) domains.
    Returns one of:

      "none"              — null / empty JSON; module passes all criteria
      "electrical_only"   — real (out-of-range) failures only in E_SUMMARY.* / IV_MEASURE.*
      "non_elec_only"     — real failures only in non-electrical criteria
                            (metrology, parylene, wirebonding, visual inspection, …)
      "both"              — real failures of both electrical and non-electrical type
      "missing_data_only" — no real failures; only data_unavailable entries

    Metadata-only keys (starting with "_", e.g. "_status": "unevaluated") are
    ignored and never counted as failures.
    """
    if not isinstance(failure_json, str):
        return "none"
    try:
        failures = json.loads(failure_json)
    except (TypeError, json.JSONDecodeError):
        return "none"
    if not failures:
        return "none"

    # Real failure keys: not a metadata field, value is a dict, reason is out-of-range
    real_keys = [
        k for k, v in failures.items()
        if not k.startswith("_")
        and isinstance(v, dict)
        and v.get("reason") != "data_unavailable"
    ]

    if not real_keys:
        has_missing = any(
            isinstance(v, dict) and v.get("reason") == "data_unavailable"
            for k, v in failures.items()
            if not k.startswith("_")
        )
        return "missing_data_only" if has_missing else "none"

    has_elec     = any(_is_elec_key(k) for k in real_keys)
    has_non_elec = any(not _is_elec_key(k) for k in real_keys)

    if has_elec and has_non_elec:
        return "both"
    if has_elec:
        return "electrical_only"
    return "non_elec_only"

# ---------------------------------------------------------------------------
# Data loading
# ---------------------------------------------------------------------------

# Columns needed by the analysis scripts beyond the full GRADING.* set.
# The parquet has 43k+ columns (mostly raw stage/test data); loading only
# these keeps each script's footprint to ~115 columns instead of 43k+.
_NEEDED_COLS: list[str] = [
    # Core module identity / pipeline state
    "MODULE.serialNumber",
    "MODULE.currentStage_code",
    "MODULE.currentStage_order",
    "MODULE.cluster_code",
    "MODULE.institution_code",
    "MODULE.currentLocation_code",
    "MODULE.cts",
    "MODULE.flags",
    "MODULE.locations",
    "MODULE.stages",
    # Specific stage/test values used by analysis scripts
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.date",
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.institution_code",
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.PIXEL_FAILURE_COLUMN_DISABLED_1",
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.PIXEL_FAILURE_COLUMN_DISABLED_2",
    "MODULE.MODULE/FINAL_COLD.E_SUMMARY.PIXEL_FAILURE_COLUMN_DISABLED_3",
    # Bare module / chip metadata
    "BARE_MODULE_0.batch_number",
    "FE_CHIP_0.TARGET_IREF_TRIM_VERSION",
]


def _parquet_columns(parquet: str) -> list[str]:
    """Return the minimal column list to load: all GRADING.* plus _NEEDED_COLS."""
    available = set(pq.read_schema(parquet).names)
    grading = [c for c in available if c.startswith("GRADING")]
    extra   = [c for c in _NEEDED_COLS if c in available]
    return grading + extra


def load_modules(module_type: str, parquet: str = PARQUET) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load graded parquet and return (denominator_df, all_modules_df) for one module type.

    module_type     — substring matched against GRADING.MODULE.module_type, e.g. "quad" or "triplet"
    denominator_df  — modules of this type at FC stages or in UG (the grading denominator)
    all_modules_df  — all modules of this type regardless of stage (used for completion fractions)

    Only the columns required by the analysis scripts are loaded (GRADING.*
    plus a small set of MODULE/BARE_MODULE/FE_CHIP metadata).  This reduces
    the in-memory footprint from 43k+ columns to ~115.
    """
    df = pd.read_parquet(parquet, columns=_parquet_columns(parquet))
    # Pre-production bare module batches (metadata/excluded_bm_batches.json, shared with
    # the production plots) are not part of the yield.
    excluded = {e["batch_number"] for e in load_json(METADATA / "excluded_bm_batches.json")}
    df = df[~df["BARE_MODULE_0.batch_number"].isin(excluded)]
    df = apply_cern_japan_cluster(df)
    df = normalize_stage_codes(df)
    is_type = df["GRADING.MODULE.module_type"].str.contains(module_type, na=False)
    df = df[is_type].copy()
    # Reference "now" for stuck: the latest stage change anywhere in the export
    # (not the file date), so regrading the same export gives the same stuck set.
    ref_date = df["MODULE.stages"].apply(
        lambda st: max((pd.to_datetime(e["dateTime"], utc=True) for e in st), default=pd.NaT)
        if st is not None and not isinstance(st, float) else pd.NaT
    ).max()
    add_stuck_flag(df, ref_date)
    # Stuck modules count as failed: clear every yield-tier pass.
    for col in set(TIER_COLS.values()) | {LOADABLE_COL}:
        if col in df.columns:
            df.loc[df[STUCK_COL], col] = False if df[col].dtype == bool else 0
    at_fc   = df["MODULE.currentStage_code"].isin(FC_STAGES)
    is_ug   = df["MODULE.currentStage_code"].isin(UG_STAGES)

    all_modules = df
    denom       = df[at_fc | is_ug | df[STUCK_COL]].copy()
    return denom, all_modules


def _add_yellow_col(df: pd.DataFrame) -> None:
    """Add GRADING.GRADE.yellow in place.

    Yellow = loadable but not green: the module passes at least one
    (electrical, non-electrical) grading profile combination but does not
    pass the strict green profile.  Both source columns are booleans from
    the grading pipeline; the result is cast to float (0.0/1.0) to match
    the convention used by the rest of the codebase for `== 1` checks.
    """
    df[YELLOW_GRADE_COL] = df[LOADABLE_COL].astype(float)


def load_quads(parquet: str = PARQUET) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load graded parquet and return (denominator_df, all_quads_df) for quad modules.

    Both frames carry the derived GRADING.GRADE.yellow column on top of
    whatever load_modules() returns.
    """
    denom, all_quads = load_modules("quad", parquet)
    _add_yellow_col(denom)
    _add_yellow_col(all_quads)
    return denom, all_quads


def load_triplets(parquet: str = PARQUET) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Load graded parquet and return (denominator_df, all_triplets_df) for triplet modules.

    Both frames carry the derived GRADING.GRADE.yellow column.
    """
    denom, all_triplets = load_modules("triplet", parquet)
    _add_yellow_col(denom)
    _add_yellow_col(all_triplets)
    return denom, all_triplets
