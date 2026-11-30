"""Time from assembly to completion of quads ("Time to Completion" tab), all clusters and per cluster.

Cohort: quads whose first MODULE/INIT is on or after RECENT_SINCE.
"Completed" = first entry into an FC-or-later stage (FC_STAGES) or
Unhappy/Graveyard in the stage history. Modules not completed yet (including
stuck ones) are right-censored at the export's latest stage change.

  1. Kaplan-Meier curve of the fraction not yet completed vs days since
     assembly, per cluster + all clusters (unbiased medians despite many
     recent modules still open; long tails visible).
  2. "Where the time goes": per cluster, a bar of length = median days to
     completion (completed modules), split by each stage group's share of the
     mean time, parylene highlighted; whisker to the 90th percentile.

  Website grid (all clusters: no suffix; per cluster: _<CLUSTER>, e.g. _UK; CERN_JAPAN separate):
  TL time_to_completion_km_by_quarter[_C].png  Kaplan-Meier curves by assembly quarter
  TR time_to_completion_stages.png             where the time goes, by cluster (all clusters)
     time_to_completion_stages_by_site_C.png   where the time goes, by assembly site (per cluster)
  BL time_to_completion_within[_C].png         % completed within 120 / 180 days vs assembly month
  BR time_to_completion_open_age[_C].png       open modules: age by current stage, stuck separate

Output also: web/plots/time_to_completion_km.png (KM per cluster, not on the website).
"""

from __future__ import annotations

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns

from itkprod.grading import (
    FC_STAGES,
    LEGEND_FONTSIZE,
    SHORT,
    STUCK_COL,
    STUCK_MIN_AGE_DAYS,
    STUCK_MIN_IDLE_DAYS,
    UG_STAGES,
    data_date_str,
    load_quads,
)
from itkprod.paths import PLOTS


RECENT_SINCE = pd.Timestamp("2026-01-01", tz="UTC")   # cohort for "where the time goes"
HISTORY_SINCE = pd.Timestamp("2025-01-01", tz="UTC")  # cohort for the trend plots
FIGSIZE = (15, 8.5)  # every plot of the grid, so the panels line up
MIN_SITE_N = 10
MAX_QUARTERS = 6
MIN_QUARTER_N = 15
MIN_MONTH_N = 5
CLUSTER_MERGE = {"PIXEL_MODULE_CERN_JAPAN": "PIXEL_MODULE_JAPAN"}
DONE_CODES = FC_STAGES | UG_STAGES
MIN_CLUSTER_N = 30

# Stage groups in pipeline order -> colour (bottlenecks highlighted, rest muted).
# A stage-history timestamp is that stage's sign-off, so the time charged to a
# stage runs from the previous sign-off to its own (e.g. Final Cold = Final Warm
# sign-off -> Final Cold sign-off). "Initial Warm" also includes the (short,
# optional) INITIAL_COLD stage; "Parylene" includes the post-parylene warm/cold
# tests; "Thermal Cycles" includes the long-term stability test.
STAGE_GROUPS: list[tuple[str, tuple[str, ...], str]] = [
    ("Assembly",             ("MODULE/INIT", "MODULE/ASSEMBLY"),                      "#cfd8dc"),
    ("Wirebonding",          ("MODULE/WIREBONDING",),                                 "#b0bec5"),
    ("Initial Warm",         ("MODULE/INITIAL_WARM", "MODULE/INITIAL_COLD"),          "#90a4ae"),
    ("Parylene",             ("MODULE/PARYLENE_MASKING", "MODULE/PARYLENE_COATING",
                              "MODULE/PARYLENE_UNMASKING", "MODULE/POST_PARYLENE_WARM",
                              "MODULE/POST_PARYLENE_COLD"),                           "#e65100"),
    ("Wirebond protection",  ("MODULE/WIREBOND_PROTECTION",),                         "#a5c8e1"),
    ("Thermal Cycles",       ("MODULE/THERMAL_CYCLES", "MODULE/LONG_TERM_STABILITY_TEST"), "#5c9ccb"),
    ("Final warm",           ("MODULE/FINAL_WARM",),                                  "#3f7fb5"),
    ("Final Cold",           ("MODULE/FINAL_COLD",),                                  "#283593"),
    ("Other",                (),                                                      "#e0e0e0"),
]
HIGHLIGHT = ("Parylene",)  # strong colours + white % share labels
_CODE_TO_GROUP = {c: g for g, codes, _ in STAGE_GROUPS for c in codes}


def _history(stages) -> list[tuple[str, pd.Timestamp]]:
    try:
        return [(e["code"], pd.to_datetime(e["dateTime"], utc=True)) for e in stages]
    except TypeError:
        return []


def build_cohort(quads: pd.DataFrame, since: pd.Timestamp = RECENT_SINCE) -> pd.DataFrame:
    """One row per quad assembled since `since`: cluster, site, assembly date, days to
    completion (or censoring), event flag, and days spent per stage group before completion."""
    hist = quads["MODULE.stages"].apply(_history)
    ref = max((h[-1][1] for h in hist if h), default=pd.NaT)
    rows = []
    for idx, h in hist.items():
        init = next((t for c, t in h if c == "MODULE/INIT"), pd.NaT)
        if pd.isna(init) or init < since:
            continue
        done_t = next((t for c, t in h if c in DONE_CODES and t >= init), pd.NaT)
        event = pd.notna(done_t)
        end = done_t if event else ref
        row = {"idx": idx, "days": (end - init).total_seconds() / 86400, "event": event, "init": init}
        if event:
            # interval (previous sign-off, this sign-off] is charged to this stage,
            # up to and including the completing sign-off
            for (_, t), (c2, t2) in zip(h, h[1:]):
                if t < init:
                    continue
                if t2 > done_t:
                    break
                g = _CODE_TO_GROUP.get(c2, "Other")
                row[g] = row.get(g, 0.0) + (t2 - t).total_seconds() / 86400
                if c2 in DONE_CODES:
                    break
        rows.append(row)
    df = pd.DataFrame(rows).set_index("idx")
    df["cluster"] = quads.loc[df.index, "MODULE.cluster_code"].replace(CLUSTER_MERGE)
    df["cluster_raw"] = quads.loc[df.index, "MODULE.cluster_code"]
    df["site"] = quads.loc[df.index, "MODULE.institution_code"].fillna("unknown")
    df.attrs["ref"] = ref
    for g, *_ in STAGE_GROUPS:
        if g not in df.columns:
            df[g] = 0.0
    return df.fillna({g: 0.0 for g, *_ in STAGE_GROUPS})


def kaplan_meier(days: np.ndarray, event: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Return (t, S(t)) step points of the Kaplan-Meier survival ('not yet completed')."""
    order = np.argsort(days)
    days, event = days[order], event[order]
    t_out, s_out, s = [0.0], [1.0], 1.0
    n_at_risk = len(days)
    for t in np.unique(days):
        at_t = days == t
        d = int(event[at_t].sum())
        if d:
            s *= 1 - d / n_at_risk
            t_out.append(t)
            s_out.append(s)
        n_at_risk -= int(at_t.sum())
    t_out.append(days.max())
    s_out.append(s)
    return np.array(t_out), np.array(s_out)


def km_median(t: np.ndarray, s: np.ndarray) -> float:
    below = np.nonzero(s <= 0.5)[0]
    return float(t[below[0]]) if len(below) else np.nan


def km_at(t: np.ndarray, s: np.ndarray, x: float) -> float:
    return float(s[np.searchsorted(t, x, side="right") - 1])


def _cluster_order(df: pd.DataFrame) -> list[str]:
    counts = df["cluster"].value_counts()
    return [c for c in counts.index if counts[c] >= MIN_CLUSTER_N]


def _label(c: str) -> str:
    return SHORT.get(c, c).replace("_", " ")


def plot_km(df: pd.DataFrame) -> None:
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(15, 8.5), constrained_layout=True)
    ax.set_title(f"Quads assembled since {RECENT_SINCE:%b %Y} — time to completion", fontsize=24, pad=12)
    palette = sns.color_palette("tab10")
    groups = [(c, df[df.cluster == c]) for c in _cluster_order(df)]
    stats = []
    for i, (c, g) in enumerate(groups):
        t, s = kaplan_meier(g.days.to_numpy(), g.event.to_numpy())
        med = km_median(t, s)
        stats.append((c, len(g), med, km_at(t, s, 120), km_at(t, s, 180)))
        ax.step(t, 100 * s, where="post", color=palette[i % 10], linewidth=2.2,
                label=f"{_label(c)}: median {med:.0f} d" if np.isfinite(med) else f"{_label(c)}: median > {t.max():.0f} d")
    t, s = kaplan_meier(df.days.to_numpy(), df.event.to_numpy())
    med_all = km_median(t, s)
    ax.step(t, 100 * s, where="post", color="black", linewidth=4,
            label=f"All clusters: median {med_all:.0f} d")
    stats.append(("All clusters", len(df), med_all, km_at(t, s, 120), km_at(t, s, 180)))

    ax.axhline(50, color="#555555", linestyle="--", linewidth=1.2)
    ax.text(2, 51.5, "50% completed", color="#555555", fontsize=13)
    for x in (120, 180):
        ax.axvline(x, color="#999999", linestyle=":", linewidth=1.2)
        ax.text(x + 2, 97, f"{x} d", color="#777777", fontsize=13, va="top")
    ax.set_xlim(0, df.days.max() * 1.02)
    ax.set_ylim(0, 102)
    ax.set_xlabel("Days since assembly (first MODULE/INIT)")
    ax.set_ylabel("Not yet completed (%)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right",
            va="top", fontsize=11, color="gray")
    fig.legend(*ax.get_legend_handles_labels(), loc="outside right center",
               fontsize=LEGEND_FONTSIZE - 2, framealpha=0.9)
    fig.text(0.01, -0.02,
             "Kaplan-Meier estimate. Completed = first reached Final Cold or later, Unhappy or Graveyard. "
             "Modules not completed yet (incl. stuck) are counted as still open at the export date.",
             ha="left", va="top", fontsize=11, color="#444444")
    out = f"{PLOTS}/time_to_completion_km.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")
    print(f"\n{'cluster':<14} {'n':>5} {'KM median':>10} {'open@120d':>10} {'open@180d':>10}")
    for c, n, med, o120, o180 in stats:
        print(f"{_label(c):<14} {n:>5} {med:>9.0f}d {100*o120:>9.0f}% {100*o180:>9.0f}%")


def plot_stages(df: pd.DataFrame, group: str = "cluster", label: str = "",
                out_name: str = "time_to_completion_stages.png") -> None:
    """Bar length = median days to completion; split into stage groups by each
    group's share of the mean time; whisker from the median to the 90th percentile.
    group='cluster' (all clusters) or 'site' (assembly site, within one cluster)."""
    done = df[df.event]
    names = [g for g, *_ in STAGE_GROUPS]
    colors = {g: col for g, _, col in STAGE_GROUPS}
    rows = []
    if group == "cluster":
        keys, fmt, all_label = _cluster_order(df), _label, "All clusters"
    else:
        counts = df["site"].value_counts()
        keys, fmt, all_label = [k for k in counts.index if counts[k] >= MIN_SITE_N], str, "All sites"
    for c in keys:
        g = done[done[group] == c]
        if len(g):
            rows.append((fmt(c), g))
    rows.sort(key=lambda r: r[1].days.median())
    if group != "cluster" and len(done) == 0:
        return _placeholder(out_name, f"{label} — where the time goes", "No completed modules assembled since "
                            f"{RECENT_SINCE:%b %Y}")
    rows.append((all_label, done))

    med = np.array([r[1].days.median() for r in rows])
    p90 = np.array([r[1].days.quantile(0.9) for r in rows])
    shares = np.array([[r[1][n].mean() for n in names] for r in rows])
    shares = shares / shares.sum(axis=1, keepdims=True)

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE if group != "cluster" else (15, 9), constrained_layout=True)
    prefix = f"{label} quads" if label else "Quads"
    by = " by assembly site" if group == "site" else ""
    ax.set_title(f"{prefix} assembled since {RECENT_SINCE:%b %Y} — where the time goes{by}", fontsize=24 if not label else 21, pad=12)
    y = np.arange(len(rows))
    height = 0.5
    left = np.zeros(len(rows))
    for j, name in enumerate(names):
        width = shares[:, j] * med
        ax.barh(y, width, left=left, color=colors[name], edgecolor="white", linewidth=0.8,
                height=height, label=name, zorder=2)
        if name in HIGHLIGHT:
            for yi, l, w, sh in zip(y, left, width, shares[:, j]):
                if w > 9:
                    ax.text(l + w / 2, yi, f"{sh:.0%}", ha="center", va="center",
                            fontsize=13, color="white", fontweight="bold", zorder=3)
        left = left + width
    # 90%-completion whisker: median -> p90
    ax.errorbar(med, y, xerr=[np.zeros(len(rows)), p90 - med], fmt="none", ecolor="#333333",
                elinewidth=2, capsize=7, capthick=2, zorder=3)
    for yi, m, q, (_, g) in zip(y, med, p90, rows):
        ax.text((m + q) / 2, yi + height / 2 + 0.06,
                f"median {m:.0f} d · 90% by {q:.0f} d  (n={len(g)})",
                ha="center", va="bottom", fontsize=13, color="#333333")
    ax.set_yticks(y)
    ax.set_yticklabels([r[0] for r in rows], fontsize=17)
    ax.set_ylim(-0.6, len(rows) - 0.25)
    if len(rows) > 1:  # just under "All ...", clear of the label above the next bar
        ax.axhline(len(rows) - 1 - height / 2 - 0.08, color="#888888", linestyle=":", linewidth=1.5)
    ax.set_xlabel("Days from assembly to completion")
    ax.set_xlim(0, max(p90.max(), 1) * 1.12)
    ax.xaxis.grid(True, linestyle="--", alpha=0.5)
    ax.yaxis.grid(False)
    ax.text(0.99, 0.02, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right",
            va="bottom", fontsize=11, color="gray")
    fig.legend(*ax.get_legend_handles_labels(), loc="outside right center",
               fontsize=LEGEND_FONTSIZE - 2, framealpha=0.9)
    fig.text(0.01, -0.02,
             "Completed modules only (first reached Final Cold or later, Unhappy or Graveyard). Bar length = median days to "
             "completion, split by each stage group's share of the mean time\n(stage time = previous sign-off to its own sign-off; includes waiting/shipping);\n"
             "white % = share of time in Parylene (incl. post-parylene tests); whisker = 90th percentile. Recent cohorts favour fast modules — "
             "see the Kaplan-Meier plot for unbiased medians.",
             ha="left", va="top", fontsize=11, color="#444444", linespacing=1.4)
    out = f"{PLOTS}/{out_name}"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def _placeholder(out_name: str, title: str, message: str) -> None:
    sns.set_theme(style="white", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_axis_off()
    ax.set_title(title, fontsize=21, pad=12)
    ax.text(0.5, 0.5, message, ha="center", va="center", fontsize=22, color="gray", transform=ax.transAxes)
    fig.savefig(f"{PLOTS}/{out_name}", dpi=150, bbox_inches="tight")
    plt.close(fig)


def plot_km_by_quarter(df: pd.DataFrame, label: str, out_name: str) -> None:
    """Kaplan-Meier 'not yet completed' curves, one per assembly quarter (latest MAX_QUARTERS
    quarters with at least MIN_QUARTER_N modules), older quarters lighter."""
    q = df["init"].dt.tz_localize(None).dt.to_period("Q")
    counts = q.value_counts().sort_index()
    quarters = [p for p in counts.index if counts[p] >= MIN_QUARTER_N][-MAX_QUARTERS:]
    if not quarters:
        return _placeholder(out_name, f"{label} — time to completion by assembly quarter",
                            f"Fewer than {MIN_QUARTER_N} modules per quarter")
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} — time to completion by assembly quarter", fontsize=22, pad=12)
    cmap = plt.get_cmap("viridis_r")
    for i, p in enumerate(quarters):
        g = df[q == p]
        t, s = kaplan_meier(g.days.to_numpy(), g.event.to_numpy())
        med = km_median(t, s)
        med_txt = f"median {med:.0f} d" if np.isfinite(med) else f"median > {t.max():.0f} d"
        ax.step(t, 100 * s, where="post", linewidth=2.6, color=cmap(0.15 + 0.75 * i / max(len(quarters) - 1, 1)),
                label=f"{p.year} Q{p.quarter}: {med_txt} (n={len(g)})")
    ax.axhline(50, color="#555555", linestyle="--", linewidth=1.2)
    ax.text(2, 51.5, "50% completed", color="#555555", fontsize=13)
    for x in (120, 180):
        ax.axvline(x, color="#999999", linestyle=":", linewidth=1.2)
        ax.text(x + 2, 97, f"{x} d", color="#777777", fontsize=13, va="top")
    ax.set_xlim(0, df.days.max() * 1.02)
    ax.set_ylim(0, 102)
    ax.set_xlabel("Days since assembly (first MODULE/INIT)")
    ax.set_ylabel("Not yet completed (%)")
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color="gray")
    fig.legend(*ax.get_legend_handles_labels(), loc="outside right center", fontsize=LEGEND_FONTSIZE - 3,
               framealpha=0.9)
    fig.text(0.01, -0.02, "Kaplan-Meier estimate. Completed = first reached Final Cold or later, Unhappy or "
             "Graveyard; modules still open (incl. stuck) count as open at the export date.",
             ha="left", va="top", fontsize=11, color="#444444")
    fig.savefig(f"{PLOTS}/{out_name}", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {PLOTS}/{out_name}")


def plot_within(df: pd.DataFrame, label: str, out_name: str) -> None:
    """% of modules completed within 120 and 180 days of assembly, per assembly month.
    A month is shown for a window once every module assembled that month has had the full
    window (assembly + window <= export date)."""
    ref = df.attrs["ref"]
    month = df["init"].dt.tz_localize(None).dt.to_period("M")
    months = pd.period_range(month.min(), month.max(), freq="M") if len(df) else []
    if len(months) == 0:
        return _placeholder(out_name, f"{label} — completed within 120 / 180 days", "No modules")
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} — share completed within 120 / 180 days of assembly", fontsize=22, pad=12)
    x = np.arange(len(months))
    n = month.value_counts().reindex(months, fill_value=0).to_numpy()
    ax2 = ax.twinx()
    ax2.bar(x, n, color="#cfd8dc", width=0.75, zorder=1, label="Quads assembled")
    ax2.set_ylabel("Quads assembled", color="#757575")
    ax2.tick_params(axis="y", labelcolor="#757575")
    ax2.grid(False)
    ax2.set_ylim(0, max(n.max(), 1) * 2.2)
    ax.set_zorder(ax2.get_zorder() + 1)
    ax.patch.set_visible(False)
    for window, color in ((120, "#1f77b4"), (180, "#d62728")):
        ys = []
        for p in months:
            g = df[month == p]
            full = (ref - g["init"]).dt.days >= window
            if full.all() and len(g) >= MIN_MONTH_N:
                ys.append(100 * ((g.event & (g.days <= window))).mean())
            else:
                ys.append(np.nan)
        ax.plot(x, ys, marker="o", markersize=8, linewidth=2.5, color=color, label=f"Completed within {window} d")
    ax.set_ylim(0, 105)
    ax.yaxis.set_major_formatter(plt.FuncFormatter(lambda v, _: f"{v:.0f}%"))
    ax.set_ylabel("Completed (%)")
    labels = [p.strftime("%b\n%Y") if (i == 0 or p.month == 1) else p.strftime("%b") for i, p in enumerate(months)]
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=13)
    ax.set_xlabel("Month of assembly")
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color="gray")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    fig.legend(h1 + h2, l1 + l2, loc="outside right center", fontsize=LEGEND_FONTSIZE - 3, framealpha=0.9)
    fig.text(0.01, -0.02, f"A month is shown once all its modules have had the full window, with at least "
             f"{MIN_MONTH_N} modules. Completed = Final Cold or later, Unhappy or Graveyard.",
             ha="left", va="top", fontsize=11, color="#444444")
    fig.savefig(f"{PLOTS}/{out_name}", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {PLOTS}/{out_name}")


AGE_BINS = [  # (label, max days, colour); stuck modules get their own segment
    ("< 2 months",  60,     "#c6dbef"),
    ("2-4 months",  120,    "#6baed6"),
    ("4-6 months",  180,    "#2171b5"),
    ("> 6 months",  np.inf, "#08306b"),
]
STUCK_COLOR = "#9575cd"


def plot_open_age(quads: pd.DataFrame, ref: pd.Timestamp, label: str, out_name: str) -> None:
    """Modules still in the flow, by current stage group: stacked by age since assembly;
    stuck modules (old and idle) as a separate segment."""
    stage = quads["MODULE.currentStage_code"]
    open_ = quads[~stage.isin(DONE_CODES) & (stage != "MODULE/NOTCONSIDEREDINYIELDS")]
    init = open_["MODULE.stages"].apply(lambda st: next((t for c, t in _history(st) if c == "MODULE/INIT"), pd.NaT))
    open_ = open_[init.notna()]
    if open_.empty:
        return _placeholder(out_name, f"{label} — open modules by stage and age", "No open modules")
    age = (ref - pd.to_datetime(init[init.notna()], utc=True)).dt.days
    group = open_["MODULE.currentStage_code"].map(lambda c: _CODE_TO_GROUP.get(c, "Other"))
    order = [g for g, *_ in STAGE_GROUPS if (group == g).any()]
    seg = pd.Series("", index=open_.index)
    for name, hi, _ in reversed(AGE_BINS):
        seg[age <= hi] = name
    seg[open_[STUCK_COL]] = "Stuck"
    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} — open modules by current stage and age  (n={len(open_)})", fontsize=22, pad=12)
    x = np.arange(len(order))
    bottom = np.zeros(len(order))
    for name, color in [(n, c) for n, _, c in AGE_BINS] + [("Stuck", STUCK_COLOR)]:
        y = np.array([((group == g) & (seg == name)).sum() for g in order], dtype=float)
        ax.bar(x, y, bottom=bottom, color=color, width=0.7, edgecolor="white", label=name)
        bottom += y
    for xi, tot in zip(x, bottom):
        ax.text(xi, tot, f"{int(tot)}", ha="center", va="bottom", fontsize=13)
    ax.set_xticks(x)
    ax.set_xticklabels(order, rotation=30, ha="right", fontsize=14)
    ax.set_ylabel("Open modules")
    ax.set_ylim(0, max(bottom.max(), 1) * 1.12)
    ax.xaxis.grid(False)
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color="gray")
    h, l = ax.get_legend_handles_labels()
    fig.legend(h[::-1], l[::-1], loc="outside right center", fontsize=LEGEND_FONTSIZE - 3, framealpha=0.9,
               title="Age since assembly")
    fig.text(0.01, -0.02, "Modules not yet at Final Cold or later, Unhappy or Graveyard, by their current stage. "
             f"Stuck: assembled > {STUCK_MIN_AGE_DAYS} d ago and no stage change for > {STUCK_MIN_IDLE_DAYS} d.",
             ha="left", va="top", fontsize=11, color="#444444")
    fig.savefig(f"{PLOTS}/{out_name}", dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {PLOTS}/{out_name}")


def main() -> None:
    _, quads = load_quads()
    df = build_cohort(quads)
    hist_df = build_cohort(quads, since=HISTORY_SINCE)
    ref = hist_df.attrs["ref"]
    print(f"Quads assembled since {RECENT_SINCE:%Y-%m-%d}: {len(df)} "
          f"(completed {int(df.event.sum())}, still open {int((~df.event).sum())})")
    plot_km(df)

    # All clusters
    plot_km_by_quarter(hist_df, "All clusters", "time_to_completion_km_by_quarter.png")
    plot_stages(df)
    plot_within(hist_df, "All clusters", "time_to_completion_within.png")
    plot_open_age(quads, ref, "All clusters", "time_to_completion_open_age.png")

    # Per cluster (CERN_JAPAN separately)
    for code, short in sorted(SHORT.items()):
        label = short.replace("_", " ")
        sub_hist = hist_df[hist_df.cluster_raw == code]
        sub_hist.attrs["ref"] = ref
        plot_km_by_quarter(sub_hist, label, f"time_to_completion_km_by_quarter_{short}.png")
        plot_stages(df[df.cluster_raw == code], "site", label, f"time_to_completion_stages_by_site_{short}.png")
        plot_within(sub_hist, label, f"time_to_completion_within_{short}.png")
        plot_open_age(quads[quads["MODULE.cluster_code"] == code], ref, label,
                      f"time_to_completion_open_age_{short}.png")


if __name__ == "__main__":
    main()
