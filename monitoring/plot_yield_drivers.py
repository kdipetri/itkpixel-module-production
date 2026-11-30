"""Yield drivers ("Yield Drivers" tab): why quads are not loadable, all clusters and per cluster.

A module "fails" when it is in the yield denominator and not GRADING.GRADE.loadable
(stuck modules count as failed). Failure reasons come from the same merged group-failure
blob and categories as analyze_quad_yield.py (FAILURE_PRIORITY in itkprod.grading).

Website grid (all clusters: no suffix; per cluster: _<CLUSTER>, e.g. _UK; CERN_JAPAN separate):
  TL yield_drivers_pareto[_C].png   yield loss by failure category (each module once: highest-priority failing test), with
                                    cumulative share of the loss
  TR yield_drivers_trend[_C].png    failure rate per category by assembly quarter
  BL yield_drivers_source[_C].png   failure rate per category by bare module batch (all clusters,
                                    grouped by vendor) / by assembly site (per cluster)
  BR yield_drivers_cuts[_C].png     the individual cuts most often blocking modules: failing it at
                                    all vs. it being the only reason the module is not loadable
"""

from __future__ import annotations

import collections
import json
import re

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from analyze_quad_yield import YELLOW_BLOB_COL, add_yellow_failure_blob
from itkprod.grading import (
    FAILURE_PRIORITY,
    LEGEND_FONTSIZE,
    SHORT,
    STUCK_COL,
    UG_STAGES,
    batch_median_dates,
    classify_module,
    compact_batch_label,
    data_date_str,
    load_quads,
    vendor,
)
from itkprod.paths import PLOTS

LOADABLE = "GRADING.GRADE.loadable"
FIGSIZE = (15, 8.5)
STUCK = "Stuck (counted as failed)"
UNCLASSIFIED = "Unclassified"
MIN_QUARTER_N = 15
MIN_BATCH_N = 20
MIN_SITE_N = 10
TOP_CUTS = 10
_STAGE_PREFIX = re.compile(r"^(MODULE/[A-Z_]+|BAREMODULERECEPTION)\.")


# ---------------------------------------------------------------------------
# Per-module failure category and cuts
# ---------------------------------------------------------------------------

NONEL_TESTS = "Non-electrical tests"
BAD_FLAG = "BAD flag"
UG_NO_TEST = "Unhappy/Graveyard, no failed test"


def _category(row) -> str | None:
    """One category per denominator module (exclusive, as the failure-category plots):
    None if loadable; Stuck; else the highest-priority failing electrical test
    (FAILURE_PRIORITY), else non-electrical test failures, a BAD (forbidden) flag, or
    Unhappy/Graveyard without any failed test; 'Missing data only' / 'Unclassified'."""
    if row[LOADABLE] == 1:
        return None
    if row[STUCK_COL]:
        return STUCK
    blob = row[YELLOW_BLOB_COL]
    if blob is None:
        return UNCLASSIFIED
    cat = classify_module(blob)
    if cat != "Non-electrical":
        return cat or UNCLASSIFIED
    try:
        d = json.loads(blob)
    except (TypeError, json.JSONDecodeError):
        return UNCLASSIFIED
    real = {k: v for k, v in d.items() if v.get("reason") != "data_unavailable" and k != "_missing"}
    if any(k != "MODULE.FORBIDDEN" for k in real):
        return NONEL_TESTS
    reason = str(real.get("MODULE.FORBIDDEN", {}).get("reason", ""))
    return BAD_FLAG if reason.startswith("forbidden_flag:") else UG_NO_TEST


def _cuts(blob: str | None) -> set[str]:
    """Distinct real (out-of-range) cuts blocking a module, stage prefix removed. Forbidden
    stages (Unhappy/Graveyard: the outcome, not a cut) are left out; forbidden flags kept."""
    if not blob:
        return set()
    try:
        d = json.loads(blob)
    except (TypeError, json.JSONDecodeError):
        return set()
    out = set()
    for k, v in d.items():
        reason = str(v.get("reason", ""))
        if reason == "data_unavailable" or k == "_missing":
            continue
        if k == "MODULE.FORBIDDEN":
            if reason.startswith("forbidden_flag:"):
                out.add("Flag " + reason.split(":", 1)[1])
            continue
        out.add(_STAGE_PREFIX.sub("", k))
    return out


_TEST_LABEL = {prefix: lbl for lbl, prefix in FAILURE_PRIORITY}


def _cut_label(cut: str) -> str:
    """'E_SUMMARY.SLDO.SLDO_VDDD' -> 'SLDO: SLDO_VDDD' (test names as in the failure categories)."""
    if cut in _TEST_LABEL:  # the cut is a whole category, e.g. E_SUMMARY.MODULE_BAD_PIXEL_NUMBER
        return _TEST_LABEL[cut]
    parts = cut.split(".")
    for n in (3, 2, 1):
        test = ".".join(parts[:n])
        if test in _TEST_LABEL and len(parts) > n:
            return f"{_TEST_LABEL[test]}: {'.'.join(parts[n:])}"
    if len(parts) >= 2:
        return f"{parts[0].replace('_', ' ').capitalize()}: {'.'.join(parts[1:])}"
    return cut


def prepare(denom: pd.DataFrame) -> pd.DataFrame:
    denom = denom.copy()
    denom["_is_ug"] = denom["MODULE.currentStage_code"].isin(UG_STAGES)
    add_yellow_failure_blob(denom)
    denom["_cat"] = denom.apply(_category, axis=1)
    denom["_cuts"] = [set() if (c is None or c == STUCK) else _cuts(b)
                      for c, b in zip(denom["_cat"], denom[YELLOW_BLOB_COL])]
    denom["_init"] = denom["MODULE.stages"].apply(
        lambda st: min((pd.to_datetime(e["dateTime"], utc=True) for e in st if e.get("code") == "MODULE/INIT"),
                       default=pd.NaT) if st is not None and not isinstance(st, float) else pd.NaT)
    return denom


def category_colors(df: pd.DataFrame) -> tuple[list[str], dict[str, str]]:
    """Categories in descending all-cluster loss order (fixed colours for every plot)."""
    order = df["_cat"].dropna().value_counts().index.tolist()
    special = {STUCK: "#9575cd", UG_NO_TEST: "#3d3d3a", "Missing data only": "#c3c2b7", UNCLASSIFIED: "#e0e0e0"}
    palette = iter(sns.color_palette("tab20", 20).as_hex())
    colors = {c: special.get(c) or next(palette) for c in order}
    return order, colors


def _placeholder(out: str, title: str, msg: str) -> None:
    sns.set_theme(style="white", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_axis_off()
    ax.set_title(title, fontsize=21, pad=12)
    ax.text(0.5, 0.5, msg, ha="center", va="center", fontsize=22, color="gray", transform=ax.transAxes)
    fig.savefig(f"{PLOTS}/{out}", dpi=150, bbox_inches="tight")
    plt.close(fig)


def _save(fig, out: str, note: str, stamp: bool = False) -> None:
    if stamp:  # data date as the footnote's last line (where an in-axes stamp would collide)
        note += f"\nData: {data_date_str()}"
    fig.text(0.01, -0.02, note, ha="left", va="top", fontsize=11, color="#444444", linespacing=1.4)
    fig.savefig(f"{PLOTS}/{out}", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {PLOTS}/{out}")


DENOM_NOTE = ("Denominator: quads at Final Cold or later, Unhappy, Graveyard, or stuck; failed = not Loadable "
              "(stuck counted as failed).")


# ---------------------------------------------------------------------------
# Plots
# ---------------------------------------------------------------------------

def plot_pareto(df: pd.DataFrame, label: str, out: str, colors: dict[str, str]) -> None:
    n = len(df)
    counts = df["_cat"].dropna().value_counts()
    if n == 0 or counts.empty:
        return _placeholder(out, f"{label} — yield loss by failure category", "No failing modules")
    loss = 100 * counts / n
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    yield_pct = 100 * (df[LOADABLE] == 1).mean()
    ax.set_title(f"{label} — yield loss by failure category  (Loadable {yield_pct:.1f}%, n={n})",
                 fontsize=21, pad=12)
    x = np.arange(len(counts))
    ax.bar(x, loss.values, color=[colors.get(c, "#999999") for c in counts.index], width=0.75, zorder=2)
    for xi, l, c in zip(x, loss.values, counts.values):
        ax.text(xi, l, f"−{l:.1f}\n({c})", ha="center", va="bottom", fontsize=11)
    ax.set_xticks(x)
    ax.set_xticklabels(counts.index, rotation=35, ha="right", fontsize=13)
    ax.set_ylabel("Yield loss (percentage points)")
    ax.set_ylim(0, loss.max() * 1.25)
    ax.xaxis.grid(False)
    ax2 = ax.twinx()
    ax2.plot(x, 100 * counts.cumsum() / counts.sum(), color="#333333", marker="o", linewidth=2, zorder=3)
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("Cumulative share of the loss (%)", color="#555555")
    ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax2.grid(False)
    _save(fig, out, DENOM_NOTE + " Each failed module is counted once, under its highest-priority failing "
          "test (as the exclusive failure-category plot);\nbar labels: yield loss in percentage points (modules).",
          stamp=True)


def plot_trend(df: pd.DataFrame, label: str, out: str, order: list[str], colors: dict[str, str]) -> None:
    q = df["_init"].dt.tz_localize(None).dt.to_period("Q")
    sizes = q.value_counts().sort_index()
    quarters = [p for p in sizes.index if sizes[p] >= MIN_QUARTER_N]
    if not quarters:
        return _placeholder(out, f"{label} — failure rate by category and assembly quarter",
                            f"Fewer than {MIN_QUARTER_N} modules per quarter")
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} — failure rate by category and assembly quarter", fontsize=21, pad=12)
    x = np.arange(len(quarters))
    bottom = np.zeros(len(quarters))
    for cat in order:
        y = np.array([100 * ((q == p) & (df["_cat"] == cat)).sum() / sizes[p] for p in quarters])
        if y.sum() == 0:
            continue
        ax.bar(x, y, bottom=bottom, color=colors[cat], width=0.75, edgecolor="white", linewidth=0.5,
               label=cat, zorder=2)
        bottom += y
    for xi, tot in zip(x, bottom):
        ax.text(xi, tot, f"{tot:.0f}%", ha="center", va="bottom", fontsize=12)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{p.year} Q{p.quarter}\n(n={sizes[p]})" for p in quarters], fontsize=12)
    ax.set_xlabel("Quarter of assembly")
    ax.set_ylabel("Failed modules (% of denominator)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_ylim(0, max(bottom.max(), 1) * 1.12)
    ax.xaxis.grid(False)
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color="gray")
    h, l = ax.get_legend_handles_labels()
    fig.legend(h[::-1], l[::-1], loc="outside right center", fontsize=LEGEND_FONTSIZE - 4, framealpha=0.9)
    _save(fig, out, DENOM_NOTE + f" Quarters with ≥ {MIN_QUARTER_N} modules in the denominator. Recent quarters "
          "are mostly modules that finished quickly.")


def plot_source(df: pd.DataFrame, label: str, out: str, order: list[str], by: str) -> None:
    """Heatmap: failure category (rows) x bare module batch (by='batch', grouped by vendor)
    or assembly site (by='site'); cell = % of that column's denominator."""
    if by == "batch":
        col = "BARE_MODULE_0.batch_number"
        sizes = df[col].value_counts()
        keys = [k for k in sizes.index if sizes[k] >= MIN_BATCH_N]
        dates = batch_median_dates(df)
        keys.sort(key=lambda k: (vendor(k), dates.get(k, pd.Timestamp.max)))
        names = [compact_batch_label(k) for k in keys]
        xlabel, min_n = "Bare module batch (grouped by vendor, in production order)", MIN_BATCH_N
    else:
        col = "MODULE.institution_code"
        sizes = df[col].value_counts()
        keys = [k for k in sizes.index if sizes[k] >= MIN_SITE_N]
        names = list(keys)
        xlabel, min_n = "Assembly site", MIN_SITE_N
    what = "bare module batch" if by == "batch" else "assembly site"
    if not keys:
        return _placeholder(out, f"{label} — failure rate by category and {what}",
                            f"No {what} with ≥ {min_n} modules")
    cats = [c for c in order if (df["_cat"] == c).any()]
    m = np.array([[100 * ((df[col] == k) & (df["_cat"] == c)).sum() / sizes[k] for k in keys] for c in cats])
    total = np.array([100 * ((df[col] == k) & df["_cat"].notna()).sum() / sizes[k] for k in keys])

    sns.set_theme(style="white", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} — failure rate (%) by category and {what}", fontsize=21, pad=12)
    vmax = max(np.nanmax(m), 1)
    ax.imshow(np.where(m > 0, m, np.nan), aspect="auto", cmap="Reds", vmin=0, vmax=vmax)
    small = len(keys) > 20
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            if m[i, j] > 0:
                ax.text(j, i, f"{m[i, j]:.0f}" if m[i, j] >= 0.5 else "<1", ha="center", va="center",
                        fontsize=8 if small else 11,
                        color="white" if m[i, j] > 0.6 * vmax else "black")
    for j, t in enumerate(total):  # total failure rate on top
        ax.text(j, -0.75, f"{t:.0f}", ha="center", va="bottom", fontsize=8 if small else 11, color="#333333",
                fontweight="bold")
    ax.text(-0.6, -0.75, "all:", ha="right", va="bottom", fontsize=10, color="#333333")
    ax.set_yticks(range(len(cats)))
    ax.set_yticklabels(cats, fontsize=12)
    ax.set_xticks(range(len(keys)))
    ax.set_xticklabels([f"{nm} ({sizes[k]})" for nm, k in zip(names, keys)], rotation=60 if small else 30,
                       ha="right", fontsize=9 if small else 12)
    ax.set_xticks(np.arange(len(keys) + 1) - 0.5, minor=True)
    ax.set_yticks(np.arange(len(cats) + 1) - 0.5, minor=True)
    ax.grid(which="minor", color="white", linewidth=1.5)
    ax.tick_params(which="minor", length=0)
    ax.set_ylim(len(cats) - 0.5, -2.0 if by == "batch" else -1.4)
    if by == "batch":  # vendor separators and names
        vs = [vendor(k) for k in keys]
        for j in range(1, len(vs)):
            if vs[j] != vs[j - 1]:
                ax.axvline(j - 0.5, color="black", linewidth=2)
        start = 0
        for j in range(1, len(vs) + 1):
            if j == len(vs) or vs[j] != vs[start]:
                ax.text((start + j - 1) / 2, -1.45, vs[start], ha="center", va="bottom", fontsize=13,
                        fontweight="bold")
                start = j
    ax.set_xlabel(xlabel)
    _save(fig, out, DENOM_NOTE + f" Cell = % of the column's denominator failing with that category (each module "
          f"counted once); top row = all failures. Columns with ≥ {min_n} modules; (n) = denominator.", stamp=True)


def plot_cuts(df: pd.DataFrame, label: str, out: str) -> None:
    failed = df[df["_cat"].notna() & (df["_cat"] != STUCK)]
    any_n = collections.Counter(c for cuts in failed["_cuts"] for c in cuts)
    only_n = collections.Counter(next(iter(cuts)) for cuts in failed["_cuts"] if len(cuts) == 1)
    if not any_n:
        return _placeholder(out, f"{label} — cuts blocking modules", "No failing modules with cut information")
    top = [c for c, _ in any_n.most_common(TOP_CUTS)][::-1]
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} — the {len(top)} cuts most often blocking modules  ({len(failed)} failed, not stuck)",
                 fontsize=21, pad=12)
    y = np.arange(len(top))
    h = 0.38
    ax.barh(y + h / 2, [any_n[c] for c in top], height=h, color="#9ecae1", label="Fails this cut", zorder=2)
    ax.barh(y - h / 2, [only_n.get(c, 0) for c in top], height=h, color="#08519c",
            label="Only reason not Loadable", zorder=2)
    for yi, c in zip(y, top):
        ax.text(any_n[c], yi + h / 2, f" {any_n[c]}", va="center", fontsize=11)
        ax.text(only_n.get(c, 0), yi - h / 2, f" {only_n.get(c, 0)}", va="center", fontsize=11, color="#08519c")
    ax.set_yticks(y)
    ax.set_yticklabels([_cut_label(c) for c in top], fontsize=12)
    ax.set_xlabel("Failed modules")
    ax.set_xlim(0, max(any_n.values()) * 1.15)
    ax.yaxis.grid(False)
    ax.text(0.99, 0.02, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="bottom",
            fontsize=11, color="gray")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 0.06), fontsize=LEGEND_FONTSIZE - 3, framealpha=0.9)
    _save(fig, out, "Failed (not Loadable), non-stuck modules in the denominator. A cut = one criterion from the "
          "grading failure analysis (any stage), or a forbidden flag;\nforbidden Unhappy/Graveyard stages are "
          "outcomes and left out. 'Only reason' = the module would be Loadable without this cut.")


def make_all(df: pd.DataFrame, label: str, suffix: str, order: list[str], colors: dict[str, str],
             by: str) -> None:
    plot_pareto(df, label, f"yield_drivers_pareto{suffix}.png", colors)
    plot_trend(df, label, f"yield_drivers_trend{suffix}.png", order, colors)
    plot_source(df, label, f"yield_drivers_source{suffix}.png", order, by)
    plot_cuts(df, label, f"yield_drivers_cuts{suffix}.png")


def main() -> None:
    denom, _ = load_quads()
    df = prepare(denom)
    order, colors = category_colors(df)
    print(f"Denominator {len(df)}; failed {int(df['_cat'].notna().sum())}")
    print(df["_cat"].value_counts().to_string())
    make_all(df, "All clusters", "", order, colors, by="batch")
    for code, short in sorted(SHORT.items()):
        sub = df[df["MODULE.cluster_code"] == code]
        make_all(sub, short.replace("_", " "), f"_{short}", order, colors, by="site")


if __name__ == "__main__":
    main()
