"""Breakdowns of completed quad modules by category (Final Cold / Unhappy /
Graveyard), over time and per site.

Cumulative-over-time plot: cumulative completed modules by category over time
(total | FC-tested (not UG) | UNHAPPY | GRAVEYARD), per cluster, plus one
combined plot comparing all clusters.

Completion date:
  FC-tested (not UG)  →  MODULE.MODULE/FINAL_COLD.E_SUMMARY.date
  UNHAPPY / GRAVEYARD →  MODULE.stages stage-history entry dateTime for the
                          UNHAPPY/GRAVEYARD transition (exact transition time)

Output:
  web/plots/cluster_completion_<CLUSTER>.png
  web/plots/cluster_completion_all_clusters.png — same plot, but for all quad
    modules across every cluster combined (not broken out by cluster), for an
    overall production-completion view.

Monthly (non-cumulative) completion: three unstacked bars per calendar month —
Final Cold / Unhappy / Graveyard module counts completed that month.

Output:
  web/plots/cluster_completion_monthly_<CLUSTER>.png
  web/plots/cluster_completion_monthly_all_clusters.png

Per-site breakdown: three unstacked bars per site (site = institution that
performed FINAL_COLD testing; see analyze_quad_yield.prepare_site_data for
the fallback rules) — raw Final Cold / Unhappy / Graveyard counts.

Output:
  web/plots/site_ug_count_<CLUSTER>.png

Per-cluster Unhappy/Graveyard fraction: stacked bars, fraction of modules in
Unhappy / Graveyard per cluster. Denominator: FC + Unhappy + Graveyard.

Output:
  web/plots/quad_cluster_ug_fraction.png
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import matplotlib.ticker as mticker
import numpy as np
import pandas as pd
import seaborn as sns

from analyze_quad_yield import (
    CLUSTER_COL,
    SITE_COL,
    _apply_style,
    _figsize,
    institution_label,
    prepare_cluster_yield_data,
    prepare_site_data,
)
from itkprod.grading import (
    FC_DATE_COL,
    FC_STAGES,
    UG_STAGES,
    add_source_note,
    load_quads,
)
from itkprod.paths import PLOTS

# Matches plot_yield_evolution.FIGSIZE so the cumulative and monthly completion
# plots are the same size as the yield-by-batch / yield-by-month plots.
FIGSIZE = (12, 7)

UG_COLORS = {
    "unhappy_complete":   "#ffb300",   # amber / yellow-orange
    "unhappy_incomplete": "#f57c00",   # orange / red-orange
    "graveyard":          "tab:red",
}


def _ug_transition_date(stages) -> pd.Timestamp:
    """Extract the datetime when a module was moved to UNHAPPY or GRAVEYARD."""
    if stages is None:
        return pd.NaT
    try:
        for entry in stages:
            if entry.get("code") in UG_STAGES:
                return pd.to_datetime(entry["dateTime"], utc=True)
    except Exception:
        pass
    return pd.NaT

COLORS = {
    "fc":                 "tab:blue",
    "unhappy_complete":   UG_COLORS["unhappy_complete"],
    "unhappy_incomplete": UG_COLORS["unhappy_incomplete"],
    "graveyard":          "tab:red",
    "total":              "#212121",
}

# Local display names differ from itkprod.grading.SHORT only in using spaces instead of
# underscores for two-word clusters (nicer as a plot title); kept separate on
# purpose rather than reusing itkprod.grading.SHORT.
SHORT = {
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


def _parse_date(series: pd.Series) -> pd.Series:
    return pd.to_datetime(series, utc=True).dt.tz_localize(None)


def _style_xaxis(ax: plt.Axes) -> None:
    ax.xaxis.set_major_locator(mdates.MonthLocator())
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%b %Y"))
    ax.xaxis.set_minor_locator(mdates.WeekdayLocator(byweekday=mdates.MO))
    ax.tick_params(axis="x", which="major", rotation=45)
    ax.tick_params(axis="x", which="minor", length=3, width=0.8)


def annotate_quads(quads: pd.DataFrame) -> pd.DataFrame:
    """Add `_fc_not_ug` / `_is_uh_complete` / `_is_uh_incomplete` / `_is_grave` boolean columns."""
    quads    = quads.copy()
    at_fc    = quads["MODULE.currentStage_code"].isin(FC_STAGES)
    is_ug    = quads["MODULE.currentStage_code"].isin(UG_STAGES)
    is_uh    = quads["MODULE.currentStage_code"] == "MODULE/UNHAPPY"
    fc_dates = pd.to_datetime(quads[FC_DATE_COL], utc=True, errors="coerce")
    quads["_fc_not_ug"]       = at_fc & ~is_ug
    quads["_is_uh_complete"]   = is_uh & fc_dates.notna()
    quads["_is_uh_incomplete"] = is_uh & fc_dates.isna()
    quads["_is_grave"]         = quads["MODULE.currentStage_code"] == "MODULE/GRAVEYARD"
    return quads


def _group_subsets(
    grp: pd.DataFrame,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Split an annotated quads group into (fc, uh_complete, uh_incomplete, graveyard),
    each with a `_date` column of its completion/transition date."""
    fc          = grp[grp["_fc_not_ug"]].copy()
    uh_complete = grp[grp["_is_uh_complete"]].copy()
    uh_incomplete = grp[grp["_is_uh_incomplete"]].copy()
    graveyard   = grp[grp["_is_grave"]].copy()

    fc["_date"] = _parse_date(fc[FC_DATE_COL])
    # pd.to_datetime(..., utc=True) so an empty group still yields datetime64, not object
    def _ug_dates(subset: pd.DataFrame) -> pd.Series:
        return pd.to_datetime(subset["MODULE.stages"].apply(_ug_transition_date), utc=True).dt.tz_localize(None)

    uh_complete["_date"]   = _ug_dates(uh_complete)
    uh_incomplete["_date"] = _ug_dates(uh_incomplete)
    graveyard["_date"]     = _ug_dates(graveyard)
    return fc, uh_complete, uh_incomplete, graveyard


def cluster_subsets(
    cluster: str, quads: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """Split an annotated quads dataframe into (fc, uh_complete, uh_incomplete, graveyard)
    for one cluster, each with a `_date` column."""
    return _group_subsets(quads[quads["MODULE.cluster_code"] == cluster])


def _cumulative_series(
    fc: pd.DataFrame,
    uh_complete: pd.DataFrame,
    uh_incomplete: pd.DataFrame,
    graveyard: pd.DataFrame,
) -> dict | None:
    """Compute the weekly cumulative count series, or None if there's no data to plot."""
    n_fc, n_uhc, n_uhi, n_gr = len(fc), len(uh_complete), len(uh_incomplete), len(graveyard)
    n_total = n_fc + n_uhc + n_uhi + n_gr
    if n_total == 0:
        return None

    all_dates = pd.concat([
        fc["_date"], uh_complete["_date"], uh_incomplete["_date"], graveyard["_date"]
    ]).dropna()
    if all_dates.empty:
        return None

    today = pd.Timestamp.now().normalize()
    t_min = all_dates.min().normalize()
    t_max = max(all_dates.max().normalize() + pd.Timedelta(days=7), today)
    xs = pd.date_range(t_min, t_max, freq="W-MON")

    def cumulative(dates: pd.Series) -> np.ndarray:
        d = dates.dropna().sort_values()
        return np.array([(d <= w).sum() for w in xs])

    cum_fc  = cumulative(fc["_date"])
    cum_uhc = cumulative(uh_complete["_date"])
    cum_uhi = cumulative(uh_incomplete["_date"])
    cum_gr  = cumulative(graveyard["_date"])
    cum_tot = cum_fc + cum_uhc + cum_uhi + cum_gr

    return dict(
        xs=xs,
        cum_fc=cum_fc, cum_uhc=cum_uhc, cum_uhi=cum_uhi, cum_gr=cum_gr, cum_tot=cum_tot,
        n_fc=n_fc, n_uhc=n_uhc, n_uhi=n_uhi, n_gr=n_gr, n_total=n_total,
    )


def _monthly_counts(
    fc: pd.DataFrame,
    uh_complete: pd.DataFrame,
    uh_incomplete: pd.DataFrame,
    graveyard: pd.DataFrame,
) -> dict | None:
    """Per-calendar-month Final Cold / Unhappy Complete / Unhappy Incomplete / Graveyard
    counts (not cumulative), or None if there's no data to plot."""
    all_dates = pd.concat([
        fc["_date"], uh_complete["_date"], uh_incomplete["_date"], graveyard["_date"]
    ]).dropna()
    if all_dates.empty:
        return None

    months = sorted(all_dates.dt.to_period("M").astype(str).unique())
    labels = [pd.Period(m).strftime("%b %Y") for m in months]

    def counts_by_month(dates: pd.Series) -> np.ndarray:
        vc = dates.dropna().dt.to_period("M").astype(str).value_counts()
        return np.array([vc.get(m, 0) for m in months], dtype=float)

    return dict(
        labels=labels,
        n_fc=counts_by_month(fc["_date"]),
        n_uhc=counts_by_month(uh_complete["_date"]),
        n_uhi=counts_by_month(uh_incomplete["_date"]),
        n_gr=counts_by_month(graveyard["_date"]),
    )


def build_count_fig(
    fc: pd.DataFrame,
    uh_complete: pd.DataFrame,
    uh_incomplete: pd.DataFrame,
    graveyard: pd.DataFrame,
    title: str,
) -> plt.Figure | None:
    """Cumulative module-completion-count figure, or None if no data."""
    d = _cumulative_series(fc, uh_complete, uh_incomplete, graveyard)
    if d is None:
        return None

    sns.set_theme(style="whitegrid", context="poster")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.step(d["xs"], d["cum_tot"], where="post", color=COLORS["total"],              lw=3.5, label=f"Total ({d['n_total']})")
    ax.step(d["xs"], d["cum_fc"],  where="post", color=COLORS["fc"],                 lw=3.0, label=f"Final Cold ({d['n_fc']})")
    ax.step(d["xs"], d["cum_uhc"], where="post", color=COLORS["unhappy_complete"],   lw=3.0, label=f"Unhappy Complete ({d['n_uhc']})")
    ax.step(d["xs"], d["cum_uhi"], where="post", color=COLORS["unhappy_incomplete"], lw=3.0, label=f"Unhappy Incomplete ({d['n_uhi']})", linestyle="--")
    ax.step(d["xs"], d["cum_gr"],  where="post", color=COLORS["graveyard"],          lw=3.0, label=f"Graveyard ({d['n_gr']})")
    ax.set_ylabel("Cumulative modules")
    ax.set_title(title)
    ax.set_ylim(bottom=0)
    ax.legend(loc="upper left", framealpha=0.85)
    ax.grid(axis="y", linestyle="--", linewidth=0.6, alpha=0.5)
    ax.xaxis.grid(False)
    ax.set_axisbelow(True)
    _style_xaxis(ax)
    return fig


def plot_cluster(
    cluster: str,
    fc: pd.DataFrame,
    uh_complete: pd.DataFrame,
    uh_incomplete: pd.DataFrame,
    graveyard: pd.DataFrame,
) -> None:
    short = SHORT.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
    slug  = short.replace(" ", "_")

    fig = build_count_fig(fc, uh_complete, uh_incomplete, graveyard, title=f"{short} — cumulative module completion")
    if fig is not None:
        out1 = f"{PLOTS}/cluster_completion_{slug}.png"
        add_source_note(fig)
        fig.savefig(out1, dpi=150, bbox_inches="tight")
        plt.close(fig)
        print(f"Saved: {out1}")

    fig = build_monthly_count_fig(fc, uh_complete, uh_incomplete, graveyard, title=f"{short} — monthly module completion")
    if fig is not None:
        out2 = f"{PLOTS}/cluster_completion_monthly_{slug}.png"
        add_source_note(fig)
        fig.savefig(out2, dpi=150, bbox_inches="tight")
        plt.close(fig)
        print(f"Saved: {out2}")


def plot_all_clusters(quads: pd.DataFrame) -> None:
    """Same plots as plot_cluster, but for all quad modules across every cluster combined."""
    fc, uh_complete, uh_incomplete, graveyard = _group_subsets(quads)

    fig = build_count_fig(fc, uh_complete, uh_incomplete, graveyard, title="All clusters — cumulative module completion")
    if fig is not None:
        out1 = f"{PLOTS}/cluster_completion_all_clusters.png"
        add_source_note(fig)
        fig.savefig(out1, dpi=150, bbox_inches="tight")
        plt.close(fig)
        print(f"Saved: {out1}")

    fig = build_monthly_count_fig(fc, uh_complete, uh_incomplete, graveyard, title="All clusters — monthly module completion")
    if fig is not None:
        out2 = f"{PLOTS}/cluster_completion_monthly_all_clusters.png"
        add_source_note(fig)
        fig.savefig(out2, dpi=150, bbox_inches="tight")
        plt.close(fig)
        print(f"Saved: {out2}")


COUNT_DEFS: list[tuple[str, str, str]] = [
    ("_fc",  "steelblue",                         "Final Cold"),
    ("_uhc", UG_COLORS["unhappy_complete"],        "Unhappy Complete"),
    ("_uhi", UG_COLORS["unhappy_incomplete"],      "Unhappy Incomplete"),
    ("_gr",  UG_COLORS["graveyard"],               "Graveyard"),
]


def _build_count_bars_fig(
    labels: list[str], counts: dict[str, np.ndarray], title: str,
    figsize: tuple[float, float], rotation: int = 90, show_counts: bool = True,
) -> plt.Figure:
    """Shared drawer: three separate (unstacked) bars per label — Final Cold,
    Unhappy, Graveyard counts — so the raw Unhappy/Graveyard counts sit next to
    the Final Cold count for scale context — e.g. 17 UG next to 0 Final Cold
    (all failures) reads very differently from 17 UG next to 150 Final Cold.
    """
    n_bars = len(COUNT_DEFS)
    group_width = 0.75
    bar_width = group_width / n_bars
    offsets = np.linspace(-(group_width - bar_width) / 2,
                           (group_width - bar_width) / 2, n_bars)
    x = np.arange(len(labels))

    y_max = max(max(arr.max() for arr in counts.values()), 1)
    y_pad = y_max * 0.02

    sns.set_theme(style="whitegrid", context="poster")
    fig, ax = plt.subplots(figsize=figsize, constrained_layout=True)

    for offset, (key, color, clabel) in zip(offsets, COUNT_DEFS):
        vals = counts[key]
        ax.bar(x + offset, vals, width=bar_width, color=color, label=clabel, lw=0)
        if show_counts:
            for i, v in enumerate(vals):
                if v > 0:
                    ax.text(x[i] + offset, v + y_pad, f"{int(v)}",
                            ha="center", va="bottom", fontsize=9, color="#333333")

    ax.set_ylabel("Number of Modules")
    ax.set_title(title)
    ax.set_ylim(0, y_max * 1.2)
    ax.yaxis.set_major_locator(mticker.MaxNLocator(integer=True))
    ax.legend(loc="upper left", framealpha=0.85)
    _apply_style(ax, labels, rotation=rotation)
    return fig


def build_ug_count_fig(
    groups: list[str],
    labels: list[str],
    quads: pd.DataFrame,
    group_col: str = CLUSTER_COL,
    title: str = "Final Cold / Unhappy / Graveyard Modules",
) -> plt.Figure:
    """Four separate (unstacked) bars per group: Final Cold, Unhappy Complete,
    Unhappy Incomplete, Graveyard module counts."""
    fc_dates = pd.to_datetime(quads[FC_DATE_COL], utc=True, errors="coerce")
    is_uh    = quads["MODULE.currentStage_code"] == "MODULE/UNHAPPY"
    is_uhc   = is_uh & fc_dates.notna()
    is_uhi   = is_uh & fc_dates.isna()
    counts = {
        "_fc":  np.array([(quads.loc[quads[group_col] == g, "_fc"]).sum() for g in groups], dtype=float),
        "_uhc": np.array([(is_uhc & (quads[group_col] == g)).sum() for g in groups], dtype=float),
        "_uhi": np.array([(is_uhi & (quads[group_col] == g)).sum() for g in groups], dtype=float),
        "_gr":  np.array([(quads.loc[quads[group_col] == g,
                                      "MODULE.currentStage_code"] == "MODULE/GRAVEYARD").sum()
                          for g in groups], dtype=float),
    }
    return _build_count_bars_fig(labels, counts, title, figsize=_figsize(len(labels)))


def build_monthly_count_fig(
    fc: pd.DataFrame,
    uh_complete: pd.DataFrame,
    uh_incomplete: pd.DataFrame,
    graveyard: pd.DataFrame,
    title: str,
) -> plt.Figure | None:
    """Four separate (unstacked) bars per calendar month: Final Cold, Unhappy Complete,
    Unhappy Incomplete, Graveyard module counts completed that month (not cumulative),
    or None if there's no data to plot."""
    d = _monthly_counts(fc, uh_complete, uh_incomplete, graveyard)
    if d is None:
        return None
    counts = {"_fc": d["n_fc"], "_uhc": d["n_uhc"], "_uhi": d["n_uhi"], "_gr": d["n_gr"]}
    return _build_count_bars_fig(d["labels"], counts, title, figsize=FIGSIZE, rotation=45, show_counts=False)


def plot_site_ug_count(cluster: str, short: str, sites: list[str], grp: pd.DataFrame) -> None:
    labels = [institution_label(s) for s in sites]
    fig = build_ug_count_fig(sites, labels, grp, group_col=SITE_COL,
                              title=f"{short} — Completed Modules by Site")
    out = f"{PLOTS}/site_ug_count_{short.replace(' ', '_')}.png"
    add_source_note(fig)
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def build_ug_fraction_fig(
    groups: list[str],
    labels: list[str],
    quads: pd.DataFrame,
    denom: np.ndarray,
    group_col: str = CLUSTER_COL,
    title: str = "Unhappy & Graveyard Fraction",
) -> plt.Figure:
    x = np.arange(len(groups))
    width = 0.75

    fc_dates = pd.to_datetime(quads[FC_DATE_COL], utc=True, errors="coerce")
    is_uh    = quads["MODULE.currentStage_code"] == "MODULE/UNHAPPY"
    is_uhc   = is_uh & fc_dates.notna()
    is_uhi   = is_uh & fc_dates.isna()

    n_uhc = np.array([(is_uhc & (quads[group_col] == g)).sum() for g in groups], dtype=float)
    n_uhi = np.array([(is_uhi & (quads[group_col] == g)).sum() for g in groups], dtype=float)
    n_gr  = np.array([(quads.loc[quads[group_col] == g,
                                  "MODULE.currentStage_code"] == "MODULE/GRAVEYARD").sum()
                      for g in groups], dtype=float)

    f_uhc = np.where(denom > 0, n_uhc / denom, np.nan)
    f_uhi = np.where(denom > 0, n_uhi / denom, np.nan)
    f_gr  = np.where(denom > 0, n_gr  / denom, np.nan)

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=_figsize(len(groups)), constrained_layout=True)

    ax.bar(x, f_uhc * 100, width=width, color=UG_COLORS["unhappy_complete"],
           label="Unhappy Complete", lw=0)
    ax.bar(x, f_uhi * 100, bottom=f_uhc * 100, width=width,
           color=UG_COLORS["unhappy_incomplete"], label="Unhappy Incomplete", lw=0)
    ax.bar(x, f_gr * 100, bottom=(f_uhc + f_uhi) * 100, width=width,
           color=UG_COLORS["graveyard"], label="Graveyard", lw=0)

    total_f = f_uhc + f_uhi + f_gr
    y_pad = 0.5
    for i in range(len(groups)):
        if denom[i] > 0:
            ax.text(x[i], total_f[i] * 100 + y_pad,
                    f"{total_f[i]*100:.1f}%", ha="center", va="bottom",
                    fontsize=11, color="#333333")

    ax.set_ylabel("Fraction of Completed Modules (%)")
    ax.set_title(title)
    ax.set_ylim(0, 100)
    ax.yaxis.set_major_formatter(mticker.PercentFormatter())
    ax.legend(loc="upper left", framealpha=0.85)
    _apply_style(ax, labels)
    return fig


def plot_ug_fraction(clusters: list[str], labels: list[str], quads: pd.DataFrame, denom: np.ndarray) -> None:
    fig = build_ug_fraction_fig(clusters, labels, quads, denom)
    out = f"{PLOTS}/quad_cluster_ug_fraction.png"
    add_source_note(fig)
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def main() -> None:
    _, all_quads = load_quads()
    quads = annotate_quads(all_quads)

    for cluster in sorted(SHORT.keys()):
        fc, uh_complete, uh_incomplete, graveyard = cluster_subsets(cluster, quads)
        plot_cluster(cluster, fc, uh_complete, uh_incomplete, graveyard)

    plot_all_clusters(quads)

    clusters, labels, denom, site_quads = prepare_cluster_yield_data(all_quads)
    plot_ug_fraction(clusters, labels, site_quads, denom)

    for cluster in clusters:
        site_data = prepare_site_data(cluster, site_quads)
        if site_data is None:
            continue
        sites, _, grp = site_data
        short = SHORT.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
        plot_site_ug_count(cluster, short, sites, grp)


if __name__ == "__main__":
    main()
