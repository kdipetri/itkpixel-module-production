"""Quad module yield over time: by bare module batch, and by month of completion.

Both plot families share style and drawing code (itkprod.grading.draw_yield_plot_axes):
  Left Y-axis  — yield % per grading category (scatter + line)
  Right Y-axis — stacked Final Cold / Unhappy / Graveyard

Yield by bare module batch (web/plots/quad_yield_by_batch_<cluster>.png,
web/plots/quad_yield_by_batch_all_clusters.png)
  Right axis is a fraction of all modules assigned to that batch (not just
  completed ones), since batch size is independent of how many have resolved
  so far.

Yield by month / quarter of assembly, per cluster
(web/plots/quad_yield_by_{month,quarter}_<CLUSTER>.png) plus all clusters combined
(web/plots/quad_yield_by_{month,quarter}_all_clusters.png)
  Assembly date = dateTime of the first MODULE/INIT entry in MODULE.stages.
  Right axis is the fraction of all quads assembled in that period that have
  completed (Final Cold / Unhappy / Graveyard) or are stuck (itkprod.grading.STUCK_COL,
  counted as failed), labelled in-denominator/assembled.

Cumulative yield by month of completion, per cluster
(web/plots/quad_yield_cumulative_<CLUSTER>.png) and all clusters
(web/plots/quad_yield_cumulative_all_clusters.png)
  Completion date used:
    FC modules  → MODULE.MODULE/FINAL_COLD.E_SUMMARY.date
    UG modules  → dateTime of MODULE/UNHAPPY or MODULE/GRAVEYARD transition
                 in MODULE.stages history
  Right axis is a raw count of modules completed that month.
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import CATEGORY_PLOT_STYLE
from itkprod.grading import (
    FC_DATE_COL,
    FC_STAGES,
    SHORT,
    STUCK_COL,
    STUCK_MIN_AGE_DAYS,
    STUCK_MIN_IDLE_DAYS,
    V100_STYLE,
    add_v100_loadable,
    UG_STAGES,
    add_source_note,
    batch_median_dates,
    draw_yield_plot_axes,
    load_quads,
    compact_batch_label,
    make_yield_figure,
    short_batch_label,
)
from itkprod.paths import PLOTS

# v1.0.0 baseline (grey) first, then loadable ⊂ loadable with no non-el requirements.
CATEGORIES = [V100_STYLE] + CATEGORY_PLOT_STYLE

BATCH_COL = "BARE_MODULE_0.batch_number"
FC_DATE_COL = "MODULE.MODULE/FINAL_COLD.E_SUMMARY.date"

# Fixed across every plot in this module so batch/month/cumulative figures are
# all directly comparable in size, regardless of how many bins each has.
FIGSIZE = (16, 9)  # extra width for the legend on the right
XTICK_ROTATION = 45

# Titles are just the cluster name (or this, for all clusters combined); the
# x-axis label says what the bins are.
ALL_TITLE = "All Clusters - Quads"

# Local display names differ from itkprod.grading.SHORT only in using spaces instead of
# underscores for two-word clusters (nicer as a plot title); kept separate on
# purpose rather than reusing itkprod.grading.SHORT for titles.
CLUSTER_TITLE: dict[str, str] = {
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

# ---------------------------------------------------------------------------
# Yield by bare module batch
# ---------------------------------------------------------------------------


def _batch_labels(batches: list[str]) -> list[str]:
    """Compact labels ('Adv 12'); batches sharing a label get a/b/c suffixes in
    the given (production-date) order, e.g. two 'Advafab #6' -> 'Adv 6a', 'Adv 6b'."""
    compact = [compact_batch_label(b) for b in batches]
    seen: dict[str, int] = {}
    out = []
    for lbl in compact:
        if compact.count(lbl) > 1:
            out.append(f"{lbl}{'abcdefgh'[seen.get(lbl, 0)]}")
            seen[lbl] = seen.get(lbl, 0) + 1
        else:
            out.append(lbl)
    return out


def build_batch_table(grp: pd.DataFrame, all_grp: pd.DataFrame) -> pd.DataFrame | None:
    """Build a per-batch yield table (columns: _label, n_fc, n_uh, n_gr, n_all,
    yield_<cat>), or None if `grp` has no batch data.

    Uses a single grouped pass per quantity instead of re-filtering the (wide)
    grp/all_grp DataFrames once per batch — on a many-column DataFrame, filtering
    per batch in a Python loop reindexes every column each time.
    """
    median_dates = batch_median_dates(grp, BATCH_COL)
    batches = sorted(grp[BATCH_COL].dropna().unique(), key=lambda b: median_dates[b])
    if not batches:
        return None

    stage    = grp["MODULE.currentStage_code"]
    fc_dates = pd.to_datetime(grp[FC_DATE_COL], utc=True, errors="coerce")
    is_fc    = stage.isin(FC_STAGES) & ~stage.isin(UG_STAGES)
    is_uhc   = (stage == "MODULE/UNHAPPY") & fc_dates.notna()
    is_uhi   = (stage == "MODULE/UNHAPPY") & fc_dates.isna()
    is_gv    = stage == "MODULE/GRAVEYARD"
    is_st    = grp[STUCK_COL]
    by_batch = grp[BATCH_COL]

    n_all  = all_grp.groupby(all_grp[BATCH_COL]).size()
    n_fc   = is_fc.groupby(by_batch).sum()
    n_uh_c = is_uhc.groupby(by_batch).sum()
    n_uh_i = is_uhi.groupby(by_batch).sum()
    n_gr   = is_gv.groupby(by_batch).sum()
    n_st   = is_st.groupby(by_batch).sum()

    cat_cols     = [f"GRADING.GRADE.{cat}" for cat, *_ in CATEGORIES]
    present_cols = [c for c in cat_cols if c in grp.columns]
    pass_sums    = grp.groupby(by_batch)[present_cols].apply(lambda g: (g == 1).sum())

    tbl = pd.DataFrame({
        "_label": _batch_labels(batches),
        "n_all":  [int(n_all.get(b, 0))   for b in batches],
        "n_fc":   [int(n_fc.get(b, 0))    for b in batches],
        "n_uh_c": [int(n_uh_c.get(b, 0))  for b in batches],
        "n_uh_i": [int(n_uh_i.get(b, 0))  for b in batches],
        "n_gr":   [int(n_gr.get(b, 0))    for b in batches],
        "n_st":   [int(n_st.get(b, 0))    for b in batches],
    })
    n_denom = tbl["n_fc"] + tbl["n_uh_c"] + tbl["n_uh_i"] + tbl["n_gr"] + tbl["n_st"]

    for cat, *_ in CATEGORIES:
        col = f"GRADING.GRADE.{cat}"
        if col in present_cols:
            tbl[f"yield_{cat}"] = [
                (pass_sums.loc[b, col] / n_denom[i]) * 100 if n_denom[i] else np.nan
                for i, b in enumerate(batches)
            ]
    return tbl


def build_yield_by_batch_fig(title: str, tbl: pd.DataFrame, width_scale: float = 1.0) -> plt.Figure:
    """Return a Figure: yield % per grade category (left) + stacked Final Cold /
    Unhappy / Graveyard fraction of all modules (right), per batch."""
    x = np.arange(len(tbl))

    sns.set_theme(style="whitegrid", context="poster")
    fig, ax, ax2 = make_yield_figure(title, (FIGSIZE[0] * width_scale, FIGSIZE[1]))

    draw_yield_plot_axes(
        ax, ax2, x, tbl,
        xlabels=tbl["_label"].tolist(),
        xlabel="Bare module batch (in order of batch production date)",
        right_mode="fraction",
        rotation=90,
        categories=CATEGORIES,
    )
    if len(tbl) > 25:  # many batches (all clusters) in the standard figure size: smaller labels
        for a in fig.axes:
            a.tick_params(axis="x", labelsize=max(7, int(560 / len(tbl))))
            for t in a.texts:  # per-bar "% completed" labels: small and vertical so they don't overlap
                if t.get_text().strip().endswith("%") and t.get_text().strip()[:-1].isdigit():
                    t.set_fontsize(7)
                    t.set_rotation(90)
                    t.set_verticalalignment("bottom")
    return fig


def plot_yield_by_batch(cluster: str, grp: pd.DataFrame, all_quads: pd.DataFrame) -> plt.Figure | None:
    short   = SHORT.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
    all_grp = all_quads[all_quads["MODULE.cluster_code"] == cluster]
    tbl = build_batch_table(grp, all_grp)
    if tbl is None:
        return None
    return build_yield_by_batch_fig(short.replace('_', ' '), tbl)


def plot_yield_by_batch_all_clusters(denom: pd.DataFrame, all_quads: pd.DataFrame) -> None:
    tbl = build_batch_table(denom, all_quads)
    if tbl is None:
        return
    fig = build_yield_by_batch_fig(ALL_TITLE, tbl)  # same size as the other plots of the grid
    out = f"{PLOTS}/quad_yield_by_batch_all_clusters.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


# ---------------------------------------------------------------------------
# Yield by month of completion
# ---------------------------------------------------------------------------


def _ug_transition_date(stages) -> pd.Timestamp:
    if stages is None:
        return pd.NaT
    try:
        for entry in stages:
            if entry.get("code") in UG_STAGES:
                return pd.to_datetime(entry["dateTime"], utc=True)
    except Exception:
        pass
    return pd.NaT


def _init_date(stages) -> pd.Timestamp:
    """dateTime of the first MODULE/INIT entry (module assembly start)."""
    if stages is None:
        return pd.NaT
    try:
        for entry in stages:
            if entry.get("code") == "MODULE/INIT":
                return pd.to_datetime(entry["dateTime"], utc=True)
    except Exception:
        pass
    return pd.NaT


PERIOD_NAME = {"M": "month", "Q": "quarter"}


def _period_label(period: str, freq: str) -> str:
    """'2026-03' -> 'Mar 2026' (monthly); '2026Q1' -> '2026 Q1' (quarterly)."""
    if freq == "Q":
        return period.replace("Q", " Q")
    return pd.Period(period, freq="M").strftime("%b %Y")


def _period_of(dates: pd.Series, freq: str) -> pd.Series:
    return dates.dt.tz_localize(None).dt.to_period(freq).astype(str)


def _build_table(
    grp: pd.DataFrame,
    date_col: str = "_date",
    freq: str = "M",
    all_grp: pd.DataFrame | None = None,
) -> pd.DataFrame | None:
    """Build per-period yield table for a cluster group, binned on date_col.

    freq: "M" (month) or "Q" (quarter). If all_grp (every module of the group,
    any stage, carrying date_col) is given, adds n_all = modules in that period
    regardless of stage, so the right axis can show the fraction completed;
    periods with assembled-but-not-completed modules only are kept too.
    """
    grp = grp.copy()
    grp["_month"] = _period_of(grp[date_col], freq)
    grp = grp[grp["_month"].notna() & (grp["_month"] != "NaT")]
    if grp.empty:
        return None

    fc_dates = pd.to_datetime(grp[FC_DATE_COL], utc=True, errors="coerce")
    stage = grp["MODULE.currentStage_code"]
    grp["_is_fc"]  = stage.isin(FC_STAGES) & ~stage.isin(UG_STAGES)
    grp["_is_uhc"] = (stage == "MODULE/UNHAPPY") & fc_dates.notna()
    grp["_is_uhi"] = (stage == "MODULE/UNHAPPY") & fc_dates.isna()
    grp["_is_gr"]  = stage == "MODULE/GRAVEYARD"
    grp["_is_st"]  = grp[STUCK_COL]

    periods = set(grp["_month"].dropna().unique())
    n_all_s = None
    if all_grp is not None:
        all_period = _period_of(all_grp[date_col], freq)
        all_period = all_period[all_period.notna() & (all_period != "NaT")]
        n_all_s = all_period.value_counts().rename("n_all")
        periods |= set(n_all_s.index)
    ordered_months = sorted(periods)
    n_denom_s = grp.groupby("_month").size().rename("n_denom")
    n_fc_s    = grp.groupby("_month")["_is_fc"].sum().rename("n_fc")
    n_uhc_s   = grp.groupby("_month")["_is_uhc"].sum().rename("n_uh_c")
    n_uhi_s   = grp.groupby("_month")["_is_uhi"].sum().rename("n_uh_i")
    n_gr_s    = grp.groupby("_month")["_is_gr"].sum().rename("n_gr")
    n_st_s    = grp.groupby("_month")["_is_st"].sum().rename("n_st")

    cat_cols     = [f"GRADING.GRADE.{cat}" for cat, *_ in CATEGORIES]
    present_cats = [c for c in cat_cols if c in grp.columns]
    pass_sums    = grp.groupby("_month")[present_cats].apply(lambda g: (g == 1).sum())
    pass_sums.columns = [
        f"pass_{cat}" for cat, *_ in CATEGORIES
        if f"GRADING.GRADE.{cat}" in grp.columns
    ]

    tbl = (
        pd.DataFrame(index=ordered_months)
        .join(n_denom_s)
        .join(n_fc_s)
        .join(n_uhc_s)
        .join(n_uhi_s)
        .join(n_gr_s)
        .join(n_st_s)
        .join(pass_sums)
    )
    if n_all_s is not None:
        tbl = tbl.join(n_all_s)
    tbl = tbl.reset_index().rename(columns={"index": "_month"})
    for col in ("n_denom", "n_fc", "n_uh_c", "n_uh_i", "n_gr", "n_st", "n_all"):
        if col in tbl.columns:
            tbl[col] = tbl[col].fillna(0).astype(int)
    for cat, *_ in CATEGORIES:
        col = f"pass_{cat}"
        if col in tbl.columns:
            tbl[col] = tbl[col].fillna(0)
    tbl["_month_label"] = [_period_label(m, freq) for m in tbl["_month"]]
    return tbl


def _add_month_yield_cols(tbl: pd.DataFrame) -> None:
    for cat, *_ in CATEGORIES:
        pcol = f"pass_{cat}"
        if pcol in tbl.columns:
            tbl[f"yield_{cat}"] = tbl[pcol] / tbl["n_denom"].replace(0, np.nan) * 100


def build_month_fig(title: str, tbl: pd.DataFrame, freq: str = "M") -> plt.Figure:
    """Return a Figure: yield % per grade category (left) + stacked Final Cold /
    Unhappy / Graveyard as a fraction of all modules assembled in the period
    (right, labelled completed/assembled), per month or quarter of assembly."""
    x = np.arange(len(tbl))

    sns.set_theme(style="whitegrid", context="poster")
    fig, ax, ax2 = make_yield_figure(title, FIGSIZE)

    if freq == "Q":  # few bins: horizontal labels with the denominator, as on the cluster plot
        xlabels = [f"{lbl}\n(n={int(n)})" for lbl, n in zip(tbl["_month_label"], tbl["n_denom"])]
        rotation = 0
    else:
        xlabels, rotation = tbl["_month_label"].tolist(), XTICK_ROTATION
    draw_yield_plot_axes(
        ax, ax2, x, tbl,
        xlabels=xlabels,
        xlabel=f"{PERIOD_NAME[freq].capitalize()} of assembly",
        right_mode="fraction",
        rotation=rotation,
        categories=CATEGORIES,
    )
    if freq == "Q":
        ax2.tick_params(axis="x", labelsize=15)
    return fig


def _plot_assembly_period(grp: pd.DataFrame, all_grp: pd.DataFrame, freq: str,
                          title_prefix: str, slug: str) -> None:
    tbl = _build_table(grp, "_assembly_date", freq=freq, all_grp=all_grp)
    if tbl is None:
        return
    _add_month_yield_cols(tbl)
    period = PERIOD_NAME[freq]
    fig = build_month_fig(title_prefix, tbl, freq)
    out = f"{PLOTS}/quad_yield_by_{period}_{slug}.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def plot_cluster(cluster: str, denom_quad: pd.DataFrame, all_quads: pd.DataFrame,
                 freq: str = "M") -> None:
    grp = denom_quad[denom_quad["MODULE.cluster_code"] == cluster]
    all_grp = all_quads[all_quads["MODULE.cluster_code"] == cluster]
    short = CLUSTER_TITLE.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
    _plot_assembly_period(grp, all_grp, freq, short, short.replace(" ", "_"))


def plot_all_clusters_month(denom_quad: pd.DataFrame, all_quads: pd.DataFrame,
                            freq: str = "M") -> None:
    _plot_assembly_period(denom_quad, all_quads, freq, ALL_TITLE, "all_clusters")


def build_cumulative_fig_from_table(title: str, tbl: pd.DataFrame) -> plt.Figure:
    """Cumulative yield-by-month figure built from an already-computed per-month table."""
    x = np.arange(len(tbl))

    cum_tbl = tbl.copy()
    for col in ("n_denom", "n_fc", "n_uh_c", "n_uh_i", "n_gr", "n_st"):
        if col in tbl.columns:
            cum_tbl[col] = tbl[col].cumsum()
    for cat, *_ in CATEGORIES:
        pcol = f"pass_{cat}"
        if pcol in tbl.columns:
            cum_pass = tbl[pcol].cumsum()
            cum_tbl[f"yield_{cat}"] = cum_pass / cum_tbl["n_denom"].replace(0, np.nan) * 100

    sns.set_theme(style="whitegrid", context="poster")
    fig, ax, ax2 = make_yield_figure(title, FIGSIZE)

    draw_yield_plot_axes(
        ax, ax2, x, cum_tbl,
        xlabels=tbl["_month_label"].tolist(),
        xlabel="Month of sign-off",
        right_mode="count",
        rotation=XTICK_ROTATION,
        categories=CATEGORIES,
    )
    ax.set_ylabel("Cumulative Yield (%)")

    return fig


def build_cumulative_fig(cluster: str, denom_quad: pd.DataFrame) -> plt.Figure | None:
    """Cumulative yield-by-month figure for one cluster, or None if no data."""
    grp = denom_quad[denom_quad["MODULE.cluster_code"] == cluster]
    tbl = _build_table(grp)
    if tbl is None:
        return None
    short = CLUSTER_TITLE.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
    return build_cumulative_fig_from_table(short, tbl)


def plot_cluster_cumulative(cluster: str, denom_quad: pd.DataFrame) -> None:
    fig = build_cumulative_fig(cluster, denom_quad)
    if fig is None:
        return
    short = CLUSTER_TITLE.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
    slug  = short.replace(" ", "_")
    out = f"{PLOTS}/quad_yield_cumulative_{slug}.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def plot_all_clusters_cumulative(denom_quad: pd.DataFrame) -> None:
    tbl = _build_table(denom_quad)
    if tbl is None:
        return
    fig = build_cumulative_fig_from_table(ALL_TITLE, tbl)
    out = f"{PLOTS}/quad_yield_cumulative_all_clusters.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def _entered_state_date(stages, state: str) -> pd.Timestamp:
    """Latest move into `state` ('UNHAPPY' / 'GRAVEYARD'), incl. post-loading codes such as
    LLS/UNHAPPY or OB_LOADED_MODULE_CELL/GRAVEYARD."""
    try:
        return max((pd.to_datetime(e["dateTime"], utc=True) for e in stages
                    if str(e.get("code", "")).endswith("/" + state)), default=pd.NaT)
    except TypeError:
        return pd.NaT


def _stuck_since(stages) -> pd.Timestamp:
    """Date a module became stuck: the later of first MODULE/INIT + STUCK_MIN_AGE_DAYS and
    last stage change + STUCK_MIN_IDLE_DAYS (it has had no stage change since)."""
    init = _init_date(stages)
    try:
        last = max(pd.to_datetime(e["dateTime"], utc=True) for e in stages)
    except (TypeError, ValueError):
        return pd.NaT
    if pd.isna(init):
        return pd.NaT
    return max(init + pd.Timedelta(days=STUCK_MIN_AGE_DAYS), last + pd.Timedelta(days=STUCK_MIN_IDLE_DAYS))


def _utc(s: pd.Series) -> pd.Series:
    """Dates as tz-aware UTC (an all-NaT apply result comes back tz-naive, e.g. for the few triplets)."""
    return pd.to_datetime(s, utc=True)


def prepare_denom(denom_quad: pd.DataFrame) -> pd.DataFrame:
    """Add `_date` (date of the module's outcome) and `_assembly_date` (first MODULE/INIT)
    columns to a denom quads dataframe. Outcome date:
      Final Cold or later  -> Final Cold E_SUMMARY date (backups: latest MODULE/FINAL_COLD,
                              then latest MODULE/COMPLETE sign-off)
      Unhappy / Graveyard  -> latest move into Unhappy / Graveyard (complete or incomplete)
      Stuck                -> date it became stuck (see _stuck_since)"""
    denom_quad = denom_quad.copy()
    stage = denom_quad["MODULE.currentStage_code"]
    stages = denom_quad["MODULE.stages"]
    date = pd.to_datetime(denom_quad[FC_DATE_COL], utc=True, errors="coerce")
    # Backup when there is no Final Cold E_SUMMARY date: latest MODULE/FINAL_COLD sign-off.
    no_fc = date.isna()
    date[no_fc] = _utc(stages[no_fc].apply(lambda st: _entered_state_date(st, "FINAL_COLD")))
    # Last resort (modules that skipped Final Cold): latest move to MODULE/COMPLETE.
    no_fc = date.isna()
    date[no_fc] = _utc(stages[no_fc].apply(lambda st: _entered_state_date(st, "COMPLETE")))
    for state in ("UNHAPPY", "GRAVEYARD"):
        is_state = stage == f"MODULE/{state}"
        date[is_state] = _utc(stages[is_state].apply(lambda st, s=state: _entered_state_date(st, s)))
    is_stuck = denom_quad[STUCK_COL]
    date[is_stuck] = _utc(stages[is_stuck].apply(_stuck_since))
    denom_quad["_date"] = date
    denom_quad["_assembly_date"] = stages.apply(_init_date)
    return denom_quad


def main() -> None:
    denom, all_quads = load_quads()
    if not add_v100_loadable(denom, all_quads):
        print("note: web/plots/graded_v1.0.0.parquet not found — v1.0.0 series omitted")
    denom_dated = prepare_denom(denom)
    all_dated = all_quads.assign(_assembly_date=all_quads["MODULE.stages"].apply(_init_date))

    for cluster in sorted(SHORT.keys()):
        grp = denom[denom["MODULE.cluster_code"] == cluster]
        if len(grp):
            fig = plot_yield_by_batch(cluster, grp, all_quads)
            if fig is not None:
                short = SHORT.get(cluster, cluster.replace("PIXEL_MODULE_", ""))
                out = f"{PLOTS}/quad_yield_by_batch_{short}.png"
                fig.savefig(out, dpi=150, bbox_inches="tight")
                plt.close(fig)
                print(f"Saved: {out}")

        for freq in ("M", "Q"):
            plot_cluster(cluster, denom_dated, all_dated, freq)
        plot_cluster_cumulative(cluster, denom_dated)

    plot_yield_by_batch_all_clusters(denom, all_quads)
    for freq in ("M", "Q"):
        plot_all_clusters_month(denom_dated, all_dated, freq)
    plot_all_clusters_cumulative(denom_dated)


if __name__ == "__main__":
    main()
