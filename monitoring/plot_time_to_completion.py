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
     time_to_completion_by_site_visited_C.png  time spent per site visited, incl. shipping (per cluster)
     (also made, not on the website: time_to_completion_by_route_C.png, one bar per route)
  BL time_to_completion_within[_C].png         % completed within 120 / 180 days vs assembly month
  BR time_to_completion_open_age[_C].png       open modules: age by current stage, stuck separate

Output also: web/plots/time_to_completion_km.png (KM per cluster, not on the website).
"""

from __future__ import annotations

import collections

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

# Module kind in titles and notes; plot_triplet_monitoring.py sets "Triplets" (and its own SHORT / PLOTS).
KIND = "Quads"

# Stage groups in pipeline order -> colour (bottlenecks highlighted, rest muted).
# A stage-history timestamp is that stage's sign-off, so the time charged to a
# stage runs from the previous sign-off to its own (e.g. Final Cold = Final Warm
# sign-off -> Final Cold sign-off). "Initial Warm" also includes the (short,
# optional) INITIAL_COLD stage; "Thermal Cycles" includes the long-term stability test.
STAGE_GROUPS: list[tuple[str, tuple[str, ...], str]] = [
    ("Assembly",             ("MODULE/INIT", "MODULE/ASSEMBLY"),                      "#cfd8dc"),
    ("Wirebonding",          ("MODULE/WIREBONDING",),                                 "#b0bec5"),
    ("Initial Warm",         ("MODULE/INITIAL_WARM", "MODULE/INITIAL_COLD"),          "#90a4ae"),
    ("Parylene masking",     ("MODULE/PARYLENE_MASKING",),                            "#ff8a65"),
    ("Parylene coating",     ("MODULE/PARYLENE_COATING",),                            "#e64a19"),
    ("Parylene unmasking",   ("MODULE/PARYLENE_UNMASKING",),                          "#bf360c"),
    ("Post-parylene tests",  ("MODULE/POST_PARYLENE_WARM", "MODULE/POST_PARYLENE_COLD"), "#7f2a0e"),
    ("Wirebond protection",  ("MODULE/WIREBOND_PROTECTION",),                         "#a5c8e1"),
    ("Thermal Cycles",       ("MODULE/THERMAL_CYCLES", "MODULE/LONG_TERM_STABILITY_TEST"), "#5c9ccb"),
    ("Final warm",           ("MODULE/FINAL_WARM",),                                  "#3f7fb5"),
    ("Final Cold",           ("MODULE/FINAL_COLD",),                                  "#283593"),
    ("Other",                (),                                                      "#e0e0e0"),
]
# Parylene groups: shades of red; their combined share is labelled in white on the bar.
HIGHLIGHT = ("Parylene masking", "Parylene coating", "Parylene unmasking", "Post-parylene tests")
# Time between the last sign-off at one site and the arrival at the next (shipping, plus
# waiting before shipping / before the arrival is registered). Only in the site/route plots.
SHIPPING = ("Shipping", "#9e9e9e")
_CODE_TO_GROUP = {c: g for g, codes, _ in STAGE_GROUPS for c in codes}


def _history(stages) -> list[tuple[str, pd.Timestamp]]:
    try:
        return [(e["code"], pd.to_datetime(e["dateTime"], utc=True)) for e in stages]
    except TypeError:
        return []


def _days(a: pd.Timestamp, b: pd.Timestamp) -> float:
    return (b - a).total_seconds() / 86400


def _legs(h, init, done_t, home, locations) -> list[tuple[str, dict]]:
    """Split a completed module's time (assembly -> completion) by where it was.

    Returns [(site, {stage group or 'Shipping': days}), ...] in time order, starting at the
    assembly site. MODULE.locations entries are arrivals at an institution; each interval
    (previous sign-off, sign-off] is charged to the stage of the closing sign-off at the site
    where the module was, except the part from the last sign-off at a site to the first
    arrival elsewhere, which is 'Shipping' (charged to the destination site). A stay at a
    site without sign-offs (e.g. APS for parylene) is charged to that site and the stage
    signed off next."""
    try:
        arrivals = sorted((pd.to_datetime(e["dateTime"], utc=True), e.get("institution"))
                          for e in (locations if locations is not None else []) if e.get("institution"))
    except (TypeError, ValueError):
        arrivals = []
    arrivals = [(t, i) for t, i in arrivals if init < t <= done_t]
    legs = [[home if isinstance(home, str) else "unknown", collections.Counter()]]
    ai = 0
    for (_, t), (c2, t2) in zip(h, h[1:]):
        if t < init:
            continue
        if t2 > done_t:
            break
        start = t
        group = _CODE_TO_GROUP.get(c2, "Other")
        moved = False
        while ai < len(arrivals) and arrivals[ai][0] <= t2:
            ta, inst = arrivals[ai]
            ai += 1
            if inst == legs[-1][0]:
                continue
            if ta > start:
                if not moved:  # last sign-off at the old site -> arrival: shipping (into the new site)
                    shipping = _days(start, ta)
                else:          # stay at a site with no sign-off there (e.g. APS): the stage worked on
                    legs[-1][1][group] += _days(start, ta)
                    shipping = 0.0
                start = ta
            else:
                shipping = 0.0
            legs.append([inst, collections.Counter()])
            if shipping:
                legs[-1][1]["Shipping"] += shipping
            moved = True
        legs[-1][1][group] += _days(start, t2)
        if c2 in DONE_CODES:
            break
    return [(site, dict(d)) for site, d in legs]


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
            row["legs"] = _legs(h, init, done_t, quads.at[idx, "MODULE.institution_code"],
                                quads.at[idx, "MODULE.locations"])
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
    ax.set_title(f"{KIND} assembled since {RECENT_SINCE:%b %Y} — time to completion", fontsize=24, pad=12)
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


def _breakdown_plot(rows: list[tuple[str, pd.Series, dict, int]], names: list[str], title: str,
                    out_name: str, note: str, figsize=FIGSIZE, xlabel: str = "Days from assembly to completion",
                    out_dir=None) -> None:
    """Horizontal bars, one per row = (label, per-module days, {group: mean days}, n).
    Bar length = median days; split by each group's share of the mean; whisker to p90."""
    colors = dict([(g, col) for g, _, col in STAGE_GROUPS] + [SHIPPING])
    med = np.array([r[1].median() for r in rows])
    p90 = np.array([r[1].quantile(0.9) for r in rows])
    shares = np.array([[r[2].get(n, 0.0) for n in names] for r in rows])
    shares = shares / np.where(shares.sum(axis=1, keepdims=True) > 0, shares.sum(axis=1, keepdims=True), 1)

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=figsize, constrained_layout=True)
    ax.set_title(title, fontsize=21, pad=12)
    y = np.arange(len(rows))
    height = 0.5
    left = np.zeros(len(rows))
    par_left, par_width = np.full(len(rows), np.nan), np.zeros(len(rows))
    for j, name in enumerate(names):
        width = shares[:, j] * med
        ax.barh(y, width, left=left, color=colors[name], edgecolor="white", linewidth=0.8, height=height,
                label=name, zorder=2, hatch="//" if name == SHIPPING[0] else None)
        if name in HIGHLIGHT:
            par_left = np.where(np.isnan(par_left), left, par_left)
            par_width += width
        left = left + width
    par_share = par_width / np.where(med > 0, med, 1)
    for yi, l, w, sh in zip(y, par_left, par_width, par_share):
        if w > 0.06 * max(p90.max(), 1):
            ax.text(l + w / 2, yi, f"{sh:.0%}", ha="center", va="center", fontsize=13, color="white",
                    fontweight="bold", zorder=3)
    ax.errorbar(med, y, xerr=[np.zeros(len(rows)), p90 - med], fmt="none", ecolor="#333333",
                elinewidth=2, capsize=7, capthick=2, zorder=3)
    for yi, m, q, r in zip(y, med, p90, rows):
        ax.text((m + q) / 2, yi + height / 2 + 0.06, f"median {m:.0f} d · 90% by {q:.0f} d  (n={r[3]})",
                ha="center", va="bottom", fontsize=12, color="#333333")
    ax.set_yticks(y)
    ax.set_yticklabels([r[0] for r in rows], fontsize=15)
    ax.set_ylim(-0.6, len(rows) - 0.25)
    if len(rows) > 1:  # just under the 'All ...' row, clear of the label above the next bar
        ax.axhline(len(rows) - 1 - height / 2 - 0.08, color="#888888", linestyle=":", linewidth=1.5)
    ax.set_xlabel(xlabel)
    ax.set_xlim(0, max(p90.max(), 1) * 1.12)
    ax.xaxis.grid(True, linestyle="--", alpha=0.5)
    ax.yaxis.grid(False)
    ax.text(0.99, 0.02, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="bottom",
            fontsize=11, color="gray")
    handles, labels = ax.get_legend_handles_labels()
    keep = [k for k, n in enumerate(labels) if shares[:, names.index(n)].sum() > 0]
    fig.legend([handles[k] for k in keep], [labels[k] for k in keep], loc="outside right center",
               fontsize=LEGEND_FONTSIZE - 3, framealpha=0.9)
    fig.text(0.01, -0.02, note, ha="left", va="top", fontsize=11, color="#444444", linespacing=1.4)
    out = f"{out_dir or PLOTS}/{out_name}"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


STAGE_NOTE = ("Bar length = median days, split by each stage group's share of the mean time (stage time = previous "
              "sign-off to its own sign-off; includes waiting);\nreds = parylene steps, white % = their combined share; "
              "whisker = 90th percentile.")


def plot_stages(df: pd.DataFrame, group: str = "cluster", label: str = "",
                out_name: str = "time_to_completion_stages.png") -> None:
    """Where the time goes, one bar per cluster (group='cluster') or per assembly site
    (group='site', within one cluster), for completed modules."""
    done = df[df.event]
    names = [g for g, *_ in STAGE_GROUPS]
    if group == "cluster":
        keys, fmt, all_label = _cluster_order(df), _label, "All clusters"
    else:
        counts = df["site"].value_counts()
        keys, fmt, all_label = [k for k in counts.index if counts[k] >= MIN_SITE_N], str, "All sites"
    if len(done) == 0:
        return _placeholder(out_name, f"{label} — where the time goes",
                            f"No completed modules assembled since {RECENT_SINCE:%b %Y}")
    rows = [(fmt(c), g.days, {n: g[n].mean() for n in names}, len(g))
            for c in keys if len(g := done[done[group] == c])]
    rows.sort(key=lambda r: r[1].median())
    rows.append((all_label, done.days, {n: done[n].mean() for n in names}, len(done)))
    prefix = f"{label} {KIND.lower()}" if label else KIND
    by = " by assembly site" if group == "site" else ""
    _breakdown_plot(rows, names, f"{prefix} assembled since {RECENT_SINCE:%b %Y} — where the time goes{by}",
                    out_name, "Completed modules only (first reached Final Cold or later, Unhappy or Graveyard). "
                    + STAGE_NOTE, figsize=FIGSIZE if group != "cluster" else (15, 9))


def plot_by_site_visited(df: pd.DataFrame, label: str, out_name: str, title: str | None = None,
                         out_dir=None, min_site_n: int | None = None) -> None:
    """Where the time goes, charged to the site where the module was: one bar per site
    (median days spent there by the modules that were there), incl. shipping into it.
    title / out_dir / min_site_n override the website defaults (used by studies/cluster_report)."""
    done = df[df.event]
    if len(done) == 0:
        return _placeholder(out_name, f"{label} — time spent per site",
                            f"No completed modules assembled since {RECENT_SINCE:%b %Y}")
    names = [SHIPPING[0]] + [g for g, *_ in STAGE_GROUPS]  # shipping into the site comes first
    per_site = collections.defaultdict(list)  # site -> [{group: days} per module]
    for legs in done["legs"]:
        at = collections.defaultdict(collections.Counter)
        for site, d in legs:
            at[site].update(d)
        for site, d in at.items():
            per_site[site].append(d)
    rows = []
    for site, mods in per_site.items():
        if len(mods) < (MIN_SITE_N if min_site_n is None else min_site_n):
            continue
        tot = pd.Series([sum(d.values()) for d in mods])
        rows.append((site, tot, {n: np.mean([d.get(n, 0.0) for d in mods]) for n in names}, len(mods)))
    rows.sort(key=lambda r: r[1].median())
    allmods = [collections.Counter() for _ in done["legs"]]
    for c, legs in zip(allmods, done["legs"]):
        for _, d in legs:
            c.update(d)
    rows.append(("All sites (whole flow)", done.days, {n: np.mean([c.get(n, 0.0) for c in allmods]) for n in names},
                 len(done)))
    _breakdown_plot(rows, names, title or f"{label} {KIND.lower()} assembled since {RECENT_SINCE:%b %Y} — time spent per site",
                    out_name, "Completed modules; each site row = modules that spent time there, bar = median days "
                    "there (incl. 'Shipping' = last sign-off at the previous site -> arrival here; at sites without sign-offs, e.g. APS, "
                    "time = the stage signed off next).\n" + STAGE_NOTE,
                    xlabel="Days", out_dir=out_dir)


MIN_ROUTE_N = 10


def _route(legs) -> str:
    return " → ".join(site for site, _ in legs)


def plot_by_route(df: pd.DataFrame, label: str, out_name: str) -> None:
    """One bar per route (sequence of sites), split into consecutive legs (site stay; shipping
    into the next site) and within a leg by stage group. Bar length = median days to completion,
    legs/groups scaled by their share of the mean time."""
    done = df[df.event]
    if len(done) == 0:
        return _placeholder(out_name, f"{label} — where the time goes by route",
                            f"No completed modules assembled since {RECENT_SINCE:%b %Y}")
    names = [SHIPPING[0]] + [g for g, *_ in STAGE_GROUPS]  # shipping into the site comes first
    colors = dict([(g, col) for g, _, col in STAGE_GROUPS] + [SHIPPING])
    routes = done["legs"].map(_route)
    counts = routes.value_counts()
    main = [r for r in counts.index if counts[r] >= MIN_ROUTE_N]
    rows = []  # (label, days, [(site, {group: mean days})], n, sites)
    for r in main:
        sel = done[routes == r]
        n_legs = len(sel["legs"].iloc[0])
        legs = []
        for k in range(n_legs):
            legs.append((sel["legs"].iloc[0][k][0],
                         {n: np.mean([lg[k][1].get(n, 0.0) for lg in sel["legs"]]) for n in names}))
        rows.append((r, sel.days, legs, len(sel)))
    rows.sort(key=lambda x: x[1].median())
    other = done[~routes.isin(main)]
    if len(other):  # no common leg structure: a single combined leg
        tot = collections.Counter()
        for lg in other["legs"]:
            for _, d in lg:
                tot.update(d)
        rows.insert(0, (f"Other routes ({other['legs'].map(_route).nunique()})", other.days,
                        [("", {n: tot.get(n, 0.0) / len(other) for n in names})], len(other)))

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=FIGSIZE, constrained_layout=True)
    ax.set_title(f"{label} {KIND.lower()} assembled since {RECENT_SINCE:%b %Y} — where the time goes by route", fontsize=21, pad=12)
    height = 0.5
    p90max = max(r[1].quantile(0.9) for r in rows)
    for yi, (rlabel, days, legs, n) in enumerate(rows):
        med, p90 = days.median(), days.quantile(0.9)
        total = sum(sum(d.values()) for _, d in legs) or 1
        x = 0.0
        for k, (site, d) in enumerate(legs):
            leg_start = x
            for name in names:
                w = d.get(name, 0.0) / total * med
                if w > 0:
                    ax.barh(yi, w, left=x, color=colors[name], edgecolor="white", linewidth=0.6, height=height,
                            hatch="//" if name == SHIPPING[0] else None, zorder=2)
                    x += w
            if k > 0:  # leg boundary
                ax.plot([leg_start, leg_start], [yi - height / 2 - 0.08, yi + height / 2 + 0.08], color="black",
                        linewidth=2, zorder=4)
            if site and x - leg_start > 0.07 * p90max:
                ax.text((leg_start + x) / 2, yi - height / 2 - 0.05, site, ha="center", va="top", fontsize=10,
                        color="#333333")
        ax.errorbar([med], [yi], xerr=[[0], [p90 - med]], fmt="none", ecolor="#333333", elinewidth=2, capsize=7,
                    capthick=2, zorder=3)
        ax.text((med + p90) / 2, yi + height / 2 + 0.06, f"median {med:.0f} d · 90% by {p90:.0f} d  (n={n})",
                ha="center", va="bottom", fontsize=12, color="#333333")
    ax.set_yticks(range(len(rows)))
    ax.set_yticklabels([r[0] for r in rows], fontsize=13)
    ax.set_ylim(-0.7, len(rows) - 0.25)
    ax.set_xlim(0, max(p90max, 1) * 1.12)
    ax.set_xlabel("Days from assembly to completion")
    ax.xaxis.grid(True, linestyle="--", alpha=0.5)
    ax.yaxis.grid(False)
    ax.text(0.99, 0.02, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="bottom",
            fontsize=11, color="gray")
    used = {name for _, _, legs, _ in rows for _, d in legs for name, v in d.items() if v > 0}
    from matplotlib.patches import Patch
    handles = [Patch(facecolor=colors[nm], hatch="//" if nm == SHIPPING[0] else None, edgecolor="white", label=nm)
               for nm in names if nm in used]
    fig.legend(handles=handles, loc="outside right center", fontsize=LEGEND_FONTSIZE - 3, framealpha=0.9)
    fig.text(0.01, -0.02, f"Completed modules; routes with ≥ {MIN_ROUTE_N} modules (route = assembly site, then each "
             "site the module arrived at). Black ticks = arrival at the next site; site names under the bar.\n"
             "'Shipping' = last sign-off at one site -> arrival at the next; time at a site without sign-offs (e.g. APS) = the stage signed off next. "
             + STAGE_NOTE.replace(", white % = their combined share", ""),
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
    ax2.bar(x, n, color="#cfd8dc", width=0.75, zorder=1, label=f"{KIND} assembled")
    ax2.set_ylabel(f"{KIND} assembled", color="#757575")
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
    print(f"{KIND} assembled since {RECENT_SINCE:%Y-%m-%d}: {len(df)} "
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
        plot_by_site_visited(df[df.cluster_raw == code], label, f"time_to_completion_by_site_visited_{short}.png")
        plot_by_route(df[df.cluster_raw == code], label, f"time_to_completion_by_route_{short}.png")
        plot_within(sub_hist, label, f"time_to_completion_within_{short}.png")
        plot_open_age(quads[quads["MODULE.cluster_code"] == code], ref, label,
                      f"time_to_completion_open_age_{short}.png")


if __name__ == "__main__":
    main()
