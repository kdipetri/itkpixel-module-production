"""Yield drivers ("Yield Drivers" tab): why quads are not loadable, all clusters and per cluster.

A module "fails" when it is in the yield denominator and not GRADING.GRADE.loadable
(stuck modules count as failed). Failure reasons come from the same merged group-failure
blob and categories as analyze_quad_yield.py (FAILURE_PRIORITY in itkprod.grading).

Website grid, 3 rows x 2 (all clusters: no suffix; per cluster: _<CLUSTER>, e.g. _UK; CERN_JAPAN separate):
  row 1: pareto | cuts;  row 2: by_month_count | by_month;  row 3: trend_count | trend
  TL yield_drivers_pareto[_C].png   yield loss by failure category (each module once: highest-priority failing test), with
                                    cumulative share of the loss
  TR yield_drivers_trend[_C].png    failure rate per category by assembly quarter
  BL yield_drivers_by_month[_C].png heatmap: failure rate per category by month assembled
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
    FC_DATE_COL,
    FC_UG_COLORS,
    LEGEND_FONTSIZE,
    SHORT,
    STUCK_COL,
    UG_STAGES,
    classify_module,
    data_date_str,
    load_quads,
)
from itkprod.paths import PLOTS
from itkprod.plotting import HEATMAP_CMAP

LOADABLE = "GRADING.GRADE.loadable"
FIGSIZE = (15, 8.5)
STUCK = "Stuck (counted as failed)"
UNCLASSIFIED = "Unclassified"
MIN_QUARTER_N = 15
TOP_CUTS = 10
_STAGE_PREFIX = re.compile(r"^(MODULE/[A-Z_]+|BAREMODULERECEPTION)\.")


# ---------------------------------------------------------------------------
# Per-module failure category and cuts
# ---------------------------------------------------------------------------

NONEL_TESTS = "Non-electrical tests"
BAD_FLAG = "BAD flag"
UG_NO_TEST = "Unhappy/Graveyard, no failed test"  # renamed in prepare()
GRAVEYARD = "Graveyard"
UNHAPPY_NO_TEST = "Unhappy, no failed test"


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
    if blob is None:  # nothing left after dropping missing data: left the flow untested
        return UG_NO_TEST if row["_is_ug"] else UNCLASSIFIED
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


# The export's IV pass codes (IV_MEASURE.passed_QC*): 1 = passed, 15 = failed, and for a
# stage with no IV measurement 0 (Final Warm) or 2 (Final Cold). module-grading compares
# them with sel [1, 1], so a missing IV test shows up as an out-of-range IV "failure".
IV_NO_TEST_CODES = {0, 2}


def _fix_iv(blob: str | None, is_ug: bool) -> str | None:
    """Turn 'no IV test' entries into missing data: dropped for Unhappy/Graveyard modules (as
    analyze_quad_yield drops their other missing data), data_unavailable otherwise."""
    if not blob:
        return blob
    try:
        d = json.loads(blob)
    except (TypeError, json.JSONDecodeError):
        return blob
    out = {}
    for k, v in d.items():
        if "IV_MEASURE" in k and v.get("reason") == "out_of_range":
            try:
                code = int(float(v.get("actual")))
            except (TypeError, ValueError):
                code = None
            if code in IV_NO_TEST_CODES:
                if is_ug:
                    continue
                v = {**v, "reason": "data_unavailable", "orig_reason": "no IV test"}
        out[k] = v
    if not out:
        return None
    real = [v for v in out.values() if v.get("reason") != "data_unavailable"]
    return json.dumps(out if real else {"_missing": {"reason": "data_unavailable"}})


OUTCOMES = [  # (key, label) in stacking order; colours from FC_UG_COLORS
    ("fc", "Final Cold or later"),
    ("unhappy_complete", "Unhappy complete"),
    ("unhappy_incomplete", "Unhappy incomplete"),
    ("graveyard", "Graveyard"),
    ("stuck", "Stuck"),
]


def prepare(denom: pd.DataFrame) -> pd.DataFrame:
    denom = denom.copy()
    denom["_is_ug"] = denom["MODULE.currentStage_code"].isin(UG_STAGES)
    add_yellow_failure_blob(denom)
    denom[YELLOW_BLOB_COL] = [_fix_iv(b, ug) for b, ug in zip(denom[YELLOW_BLOB_COL], denom["_is_ug"])]
    stage = denom["MODULE.currentStage_code"]
    fc = pd.to_datetime(denom[FC_DATE_COL], utc=True, errors="coerce")
    outcome = pd.Series("fc", index=denom.index)
    outcome[(stage == "MODULE/UNHAPPY") & fc.notna()] = "unhappy_complete"
    outcome[(stage == "MODULE/UNHAPPY") & fc.isna()] = "unhappy_incomplete"
    outcome[stage == "MODULE/GRAVEYARD"] = "graveyard"
    outcome[denom[STUCK_COL]] = "stuck"
    denom["_outcome"] = outcome
    denom["_cat"] = denom.apply(_category, axis=1)
    # Every failed Graveyard module is one category (the Graveyard Modules tab has the detail);
    # Unhappy modules without any failed test are another.
    denom.loc[denom["_cat"].notna() & (denom["_outcome"] == "graveyard"), "_cat"] = GRAVEYARD
    denom.loc[denom["_cat"] == UG_NO_TEST, "_cat"] = UNHAPPY_NO_TEST
    denom["_cuts"] = [set() if (c is None or c == STUCK) else _cuts(b)
                      for c, b in zip(denom["_cat"], denom[YELLOW_BLOB_COL])]
    denom["_init"] = denom["MODULE.stages"].apply(
        lambda st: min((pd.to_datetime(e["dateTime"], utc=True) for e in st if e.get("code") == "MODULE/INIT"),
                       default=pd.NaT) if st is not None and not isinstance(st, float) else pd.NaT)
    return denom


# Failure categories grouped by kind of problem, in display order (heatmap rows top -> bottom,
# legend top -> bottom; the stacked bars stack the reverse, so removed/stalled modules sit at
# the bottom). Each group has its own colour family; Stuck / Graveyard match the other tabs.
CATEGORY_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [  # rainbow by group, greys for removed
    ("Sensor", [("IV Measure", "#5b4fcf")]),                                                           # blue-violet
    ("Powering &\ncalibration", [("SLDO", "#b0175e"), ("Analog Readback", "#b30000"), ("ADC Calibration", "#e00000"),
                                 ("VCal Calibration", "#ff2a2a"), ("LP Mode", "#ff6666")]),            # reds
    ("Readout &\ntuning", [("Data Transmission", "#ff7000"), ("Tuning", "#ff9a1f"),
                           ("Injection Capacitance", "#ffbe5c")]),                                     # oranges
    ("Pixel quality", [("Min Health Test", "#b8860b"), ("Pixel Failure Analysis", "#e6b800"),
                       ("Disabled Columns", "#ffd92f"), ("Bad Pixels", "#fff3a0")]),                   # yellows
    ("Non-electrical", [(NONEL_TESTS, "#31a354")]),                                                    # green
    ("Not measured", [("Missing data only", "#4292c6")]),                                              # blue
    ("Removed /\nstalled", [(BAD_FLAG, "#e0e0e0"), (UNHAPPY_NO_TEST, "#b5b5b5"),                       # greys
                            (STUCK, "#5f5f5f"), (GRAVEYARD, "#888888")]),
]


def category_colors(df: pd.DataFrame) -> tuple[list[str], dict[str, str]]:
    """Categories in CATEGORY_GROUPS order with their colours; categories not listed (e.g.
    'Unclassified') go last in light grey."""
    order = [c for _, cats in CATEGORY_GROUPS for c, _ in cats]
    colors = {c: col for _, cats in CATEGORY_GROUPS for c, col in cats}
    for c in df["_cat"].dropna().unique():
        if c not in colors:
            order.append(c)
            colors[c] = "#eeeeee"
    return order, colors


# Groups drawn without a separator between them in the heatmaps (all electrical test failures)
ELECTRICAL_TEST_GROUPS = {"Powering &\ncalibration", "Readout &\ntuning", "Pixel quality"}


def _group_of(cat: str) -> str:
    return next((g for g, cats in CATEGORY_GROUPS if any(c == cat for c, _ in cats)), "Other")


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
    """Yield loss per failure category (each module once), bars stacked by the module's outcome
    (Final Cold or later / Unhappy complete / incomplete / Graveyard / Stuck), with the
    cumulative share of the loss."""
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
    bottom = np.zeros(len(counts))
    for key, olabel in OUTCOMES:
        y = np.array([100 * ((df["_cat"] == c) & (df["_outcome"] == key)).sum() / n for c in counts.index])
        if y.sum() == 0:
            continue
        ax.bar(x, y, bottom=bottom, color=FC_UG_COLORS[key], width=0.75, edgecolor="white", linewidth=0.5,
               label=olabel, zorder=2)
        bottom += y
    for xi, l, c in zip(x, loss.values, counts.values):
        ax.text(xi, l, f"−{l:.1f}\n({c})", ha="center", va="bottom", fontsize=11)
    ax.set_xticks(x)
    ax.set_xticklabels(counts.index, rotation=35, ha="right", fontsize=13)
    ax.set_ylabel("Yield loss (percentage points)")
    ax.set_ylim(0, loss.max() * 1.25)
    ax.xaxis.grid(False)
    ax2 = ax.twinx()
    ax2.plot(x, 100 * counts.cumsum() / counts.sum(), color="#333333", marker="o", linewidth=2, zorder=3,
             label="Cumulative share of the loss")
    ax2.set_ylim(0, 105)
    ax2.set_ylabel("Cumulative share of the loss (%)", color="#555555")
    ax2.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax2.grid(False)
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1[::-1] + h2, l1[::-1] + l2, loc="center right", fontsize=LEGEND_FONTSIZE - 4, framealpha=0.9,
              title="Module outcome", title_fontsize=LEGEND_FONTSIZE - 4)
    _save(fig, out, DENOM_NOTE + " Each failed module is counted once, under its highest-priority failing "
          "test; bars stacked by the module's outcome.\nA missing IV test (module left the flow before Final "
          "Warm/Cold) is missing data, not an IV failure. All Graveyard modules = 'Graveyard' (details: Graveyard Modules tab).\n"
          "Bar labels: yield loss in percentage points (modules).",
          stamp=True)


def plot_trend(df: pd.DataFrame, label: str, out: str, order: list[str], colors: dict[str, str],
               fraction: bool = True) -> None:
    """Stacked failed modules by category and assembly quarter: % of the quarter's denominator
    (fraction=True) or number of modules."""
    q = df["_init"].dt.tz_localize(None).dt.to_period("Q")
    sizes = q.value_counts().sort_index()
    quarters = [p for p in sizes.index if sizes[p] >= MIN_QUARTER_N]
    if not quarters:
        return _placeholder(out, f"{label} — failed modules by category and assembly quarter",
                            f"Fewer than {MIN_QUARTER_N} modules per quarter")
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    what = "failure rate" if fraction else "failed modules"
    ax.set_title(f"{label} — {what} by category and assembly quarter", fontsize=21, pad=12)
    x = np.arange(len(quarters))
    bottom = np.zeros(len(quarters))
    for cat in reversed(order):  # removed/stalled at the bottom; legend (reversed) reads in display order
        y = np.array([((q == p) & (df["_cat"] == cat)).sum() * (100 / sizes[p] if fraction else 1)
                      for p in quarters], dtype=float)
        if y.sum() == 0:
            continue
        ax.bar(x, y, bottom=bottom, color=colors[cat], width=0.75, edgecolor="white", linewidth=0.5,
               label=cat, zorder=2)
        bottom += y
    for xi, tot in zip(x, bottom):
        ax.text(xi, tot, f"{tot:.0f}%" if fraction else f"{int(tot)}", ha="center", va="bottom", fontsize=12)
    ax.set_xticks(x)
    ax.set_xticklabels([f"{p.year} Q{p.quarter}\n(n={sizes[p]})" for p in quarters], fontsize=12)
    ax.set_xlabel("Quarter of assembly")
    if fraction:
        ax.set_ylabel("Failed modules (% of denominator)")
        ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
        ax.set_ylim(0, 100)
    else:
        ax.set_ylabel("Failed modules")
        ax.set_ylim(0, max(bottom.max(), 1) * 1.12)
    ax.xaxis.grid(False)
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color="gray")
    h, l = ax.get_legend_handles_labels()
    fig.legend(h[::-1], l[::-1], loc="outside right center", fontsize=LEGEND_FONTSIZE - 4, framealpha=0.9)
    _save(fig, out, DENOM_NOTE + f" Quarters with ≥ {MIN_QUARTER_N} modules in the denominator. Recent quarters "
          "are mostly modules that finished quickly.")


MIN_MONTH_N = 5


def plot_by_month(df: pd.DataFrame, label: str, out: str, order: list[str], fraction: bool = True) -> None:
    """Heatmap: failure category (rows) x month assembled (first MODULE/INIT); cell = % of
    that month's denominator failing with that category (fraction=True) or the number of
    failed modules (each module counted once)."""
    month = df["_init"].dt.tz_localize(None).dt.to_period("M")
    sizes = month.value_counts().sort_index()
    months = [p for p in sizes.index if sizes[p] >= MIN_MONTH_N]
    if not months:
        return _placeholder(out, f"{label} — failure rate by category and month assembled",
                            f"Fewer than {MIN_MONTH_N} modules per month")
    cats = [c for c in order if (df["_cat"] == c).any()]
    scale = (lambda p: 100 / sizes[p]) if fraction else (lambda p: 1)
    m = np.array([[((month == p) & (df["_cat"] == c)).sum() * scale(p) for p in months] for c in cats], dtype=float)
    total = np.array([((month == p) & df["_cat"].notna()).sum() * scale(p) for p in months], dtype=float)

    sns.set_theme(style="white", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} — " + ("failure rate (%)" if fraction else "failed modules") +
                 " by category and month assembled", fontsize=21, pad=12)
    vmax = max(np.nanmax(m), 1)
    ax.imshow(np.where(m > 0, m, np.nan), aspect="auto", cmap=HEATMAP_CMAP, vmin=0, vmax=vmax)
    small = len(months) > 16
    fs = 9 if small else 11
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            if m[i, j] > 0:
                txt = (f"{m[i, j]:.0f}" if m[i, j] >= 0.5 else "<1") if fraction else f"{int(m[i, j])}"
                ax.text(j, i, txt, ha="center", va="center",
                        fontsize=fs, color="white" if m[i, j] > 0.6 * vmax else "black")
    for j, t in enumerate(total):  # total failure rate per month
        ax.text(j, -0.75, f"{t:.0f}" if fraction else f"{int(t)}", ha="center", va="bottom", fontsize=fs,
                color="#333333", fontweight="bold")
    ax.text(-0.6, -0.75, "all:", ha="right", va="bottom", fontsize=10, color="#333333")
    ax.set_yticks(range(len(cats)))
    ax.set_yticklabels(cats, fontsize=12)
    ax.set_xticks(range(len(months)))
    ax.set_xticklabels([(p.strftime("%b\n%Y") if (k == 0 or p.month == 1) else p.strftime("%b")) + f"\n({sizes[p]})"
                        for k, p in enumerate(months)], fontsize=fs)
    ax.set_xticks(np.arange(len(months) + 1) - 0.5, minor=True)
    ax.set_yticks(np.arange(len(cats) + 1) - 0.5, minor=True)
    ax.grid(which="minor", color="white", linewidth=1.5)
    ax.tick_params(which="minor", length=0)
    ax.set_ylim(len(cats) - 0.5, -1.4)
    # Dotted separators between sensor | electrical tests | non-electrical | not measured | removed
    groups = [_group_of(c) for c in cats]
    for k in range(1, len(cats)):
        a, b = groups[k - 1], groups[k]
        if a != b and not {a, b} <= ELECTRICAL_TEST_GROUPS:
            ax.axhline(k - 0.5, color="black", linestyle=":", linewidth=1.5)
    ax.set_xlabel("Month assembled (n = denominator)")
    cell = ("% of the month's denominator failing with that category" if fraction else
            "number of failed modules in that category")
    _save(fig, out, DENOM_NOTE + f" Cell = {cell} (each module counted once); top row = all failures.\n"
          f"Months with ≥ {MIN_MONTH_N} modules. Recent months are mostly modules that finished quickly.", stamp=True)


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


def make_all(df: pd.DataFrame, label: str, suffix: str, order: list[str], colors: dict[str, str]) -> None:
    plot_pareto(df, label, f"yield_drivers_pareto{suffix}.png", colors)
    plot_trend(df, label, f"yield_drivers_trend{suffix}.png", order, colors)
    plot_trend(df, label, f"yield_drivers_trend_count{suffix}.png", order, colors, fraction=False)
    plot_by_month(df, label, f"yield_drivers_by_month{suffix}.png", order)
    plot_by_month(df, label, f"yield_drivers_by_month_count{suffix}.png", order, fraction=False)
    plot_cuts(df, label, f"yield_drivers_cuts{suffix}.png")


def main() -> None:
    denom, _ = load_quads()
    df = prepare(denom)
    order, colors = category_colors(df)
    print(f"Denominator {len(df)}; failed {int(df['_cat'].notna().sum())}")
    print(df["_cat"].value_counts().to_string())
    make_all(df, "All clusters", "", order, colors)
    for code, short in sorted(SHORT.items()):
        sub = df[df["MODULE.cluster_code"] == code]
        make_all(sub, short.replace("_", " "), f"_{short}", order, colors)


if __name__ == "__main__":
    main()
