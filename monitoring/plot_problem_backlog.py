"""Backlog of problem quad modules: Unhappy (after completing the flow, or pulled
early) and Stuck.

Categories (from each module's stage history; a stage timestamp is a sign-off):
  Unhappy - completed flow : currently Unhappy, with a FINAL_COLD sign-off before
                             entering Unhappy
  Unhappy - pulled early   : currently Unhappy, no FINAL_COLD sign-off before it
  Stuck                    : not completed (not FC-or-later / Unhappy / Graveyard),
                             assembled > STUCK_MIN_AGE_DAYS ago and no stage change
                             for > STUCK_MIN_IDLE_DAYS (same rule as itkprod.grading.add_stuck_flag)

  1. web/plots/problem_backlog_over_time.png   — stacked area of the three categories
     over time since BACKLOG_SINCE (state reconstructed weekly from the history),
     with cumulative assembled quads for scale.
  2. web/plots/problem_backlog_by_cluster.png  — current backlog per cluster, with % of
     the cluster's assembled quads and median days waiting.
  1b. web/plots/problem_backlog_monthly.png   — same, as stacked bars at each month end.
  3. web/plots/problem_backlog_{stuck,uh_early}_by_month.png — heatmaps (stage x month):
     stuck modules by the stage they sit at vs. the month they became stuck, and
     Unhappy-early modules by their last sign-off before Unhappy vs. the month moved.
  3b. web/plots/problem_backlog_stages_1d.png — stacked bars per stage (pipeline order):
     stuck at that stage + Unhappy by last sign-off before Unhappy.

Per cluster (suffix _<CLUSTER>, e.g. problem_backlog_over_time_UK.png): the same plots
restricted to that cluster's modules, with the by-cluster plot broken down by site instead (site = where the module currently is, MODULE.currentLocation_code).
CERN_JAPAN gets its own plots here; in the all-cluster plots it is shown under Japan.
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
    FC_UG_COLORS,
    LEGEND_FONTSIZE,
    LOADED_STAGE_PREFIXES,
    SHORT,
    STUCK_MIN_AGE_DAYS,
    STUCK_MIN_IDLE_DAYS,
    data_date_str,
    load_quads,
)
from itkprod.paths import PLOTS
from itkprod.plotting import HEATMAP_CMAP


BACKLOG_SINCE = pd.Timestamp("2025-01-01", tz="UTC")
CLUSTER_MERGE = {"PIXEL_MODULE_CERN_JAPAN": "PIXEL_MODULE_JAPAN"}

# Module kind in titles and notes; plot_triplet_monitoring.py sets "Triplets" (and its own SHORT / PLOTS).
KIND = "Quads"
CATS = [  # (key, label, colour) — stacking order bottom -> top
    ("uh_complete", "Unhappy - completed flow", FC_UG_COLORS["unhappy_complete"]),
    ("uh_early",    "Unhappy - pulled early",   FC_UG_COLORS["unhappy_incomplete"]),
    ("stuck",       "Stuck",                    FC_UG_COLORS["stuck"]),
]
STAGE_ORDER = [
    "MODULE/INIT", "MODULE/ASSEMBLY", "MODULE/WIREBONDING", "MODULE/INITIAL_WARM",
    "MODULE/INITIAL_COLD", "MODULE/PARYLENE_MASKING", "MODULE/PARYLENE_COATING",
    "MODULE/PARYLENE_UNMASKING", "MODULE/WIREBOND_PROTECTION", "MODULE/POST_PARYLENE_WARM",
    "MODULE/POST_PARYLENE_COLD", "MODULE/THERMAL_CYCLES", "MODULE/LONG_TERM_STABILITY_TEST",
    "MODULE/FINAL_WARM", "MODULE/QC_CROSSCHECK",
]


def _norm(code: str) -> str:
    """Map post-loading codes onto module codes (as itkprod.grading.normalize_stage_codes)."""
    if code.startswith(LOADED_STAGE_PREFIXES):
        suffix = code.rsplit("/", 1)[-1]
        return f"MODULE/{suffix}" if suffix in ("UNHAPPY", "GRAVEYARD") else "MODULE/LOADED"
    return code


def _history(stages) -> list[tuple[str, pd.Timestamp]]:
    try:
        return [(_norm(e["code"]), pd.to_datetime(e["dateTime"], utc=True)) for e in stages]
    except TypeError:
        return []


def _label(c: str) -> str:
    return SHORT.get(c, c).replace("_", " ")


def build(quads: pd.DataFrame) -> tuple[pd.DataFrame, list, pd.Timestamp]:
    hist = quads["MODULE.stages"].apply(_history)
    ref = max((h[-1][1] for h in hist if h), default=pd.NaT)
    info = pd.DataFrame(index=quads.index)
    info["cluster"] = quads["MODULE.cluster_code"].replace(CLUSTER_MERGE)
    info["cluster_raw"] = quads["MODULE.cluster_code"]
    info["site"] = quads["MODULE.currentLocation_code"].fillna("unknown")
    info["init"] = [next((t for c, t in h if c == "MODULE/INIT"), pd.NaT) for h in hist]
    return info, list(hist.items()), ref


def state_at(h: list[tuple[str, pd.Timestamp]], init: pd.Timestamp, t: pd.Timestamp) -> str | None:
    """Backlog category of a module at time t (None if not a problem module)."""
    if pd.isna(init) or init > t:
        return None
    prev = [(c, ts) for c, ts in h if ts <= t]
    if not prev:
        return None
    code, ts = prev[-1]
    if code == "MODULE/UNHAPPY":
        had_fc = any(c == "MODULE/FINAL_COLD" for c, _ in prev[:-1])
        return "uh_complete" if had_fc else "uh_early"
    done = code in FC_STAGES or code in ("MODULE/GRAVEYARD", "MODULE/NOTCONSIDEREDINYIELDS")
    if (not done and (t - init).days > STUCK_MIN_AGE_DAYS
            and (t - ts).days > STUCK_MIN_IDLE_DAYS):
        return "stuck"
    return None


def plot_over_time(info: pd.DataFrame, hist: list, ref: pd.Timestamp,
                   label: str = "All Clusters", suffix: str = "") -> None:
    dates = pd.date_range(BACKLOG_SINCE, ref, freq="7D", tz="UTC")
    counts = {k: np.zeros(len(dates)) for k, *_ in CATS}
    for idx, h in hist:
        init = info.at[idx, "init"]
        for i, t in enumerate(dates):
            s = state_at(h, init, t)
            if s:
                counts[s][i] += 1
    assembled = np.array([(info["init"] <= t).sum() for t in dates])

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(16, 8), constrained_layout=True)
    ax.set_title(f"{label} - {KIND}: open problem modules over time", fontsize=24, pad=12)
    x = dates.tz_localize(None)
    ax.stackplot(x, *[counts[k] for k, *_ in CATS], labels=[l for _, l, _ in CATS],
                 colors=[c for *_, c in CATS], alpha=0.85)
    total = sum(counts.values())
    ax.plot(x, total, color="#333333", linewidth=1.5)
    ax.text(x[-1], total[-1], f"  {int(total[-1])}", va="center", fontsize=14, color="#333333")
    ax.set_ylabel("Modules")
    ax.set_xlim(x[0], x[-1])
    ax.set_ylim(0, max(total.max(), 1) * 1.15)
    ax2 = ax.twinx()
    ax2.plot(x, assembled, color="#9e9e9e", linestyle="--", linewidth=2, label=f"{KIND} assembled (cumulative)")
    ax2.set_ylabel(f"{KIND} assembled", color="#757575")
    ax2.tick_params(axis="y", labelcolor="#757575")
    ax2.set_ylim(0, max(assembled.max(), 1) * 1.1)
    ax2.grid(False)
    ax.text(0.01, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="left", va="top",
            fontsize=11, color="gray")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    fig.legend(h1[::-1] + h2, l1[::-1] + l2, loc="outside right center",
               fontsize=LEGEND_FONTSIZE - 2, framealpha=0.9)
    fig.text(0.01, -0.02,
             "State reconstructed weekly from stage sign-offs. Unhappy - completed flow: had a Final Cold sign-off before "
             "Unhappy; pulled early: no Final Cold sign-off.\nStuck: not completed, assembled > "
             f"{STUCK_MIN_AGE_DAYS} d earlier and no stage change for > {STUCK_MIN_IDLE_DAYS} d (as of each date). "
             "Modules leave the backlog when moved to Graveyard, reworked or completed.",
             ha="left", va="top", fontsize=11, color="#444444", linespacing=1.4)
    out = f"{PLOTS}/problem_backlog_over_time{suffix}.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}  (latest: " + ", ".join(f"{l} {int(counts[k][-1])}" for k, l, _ in CATS) + ")")


def current_backlog(info: pd.DataFrame, hist: list, ref: pd.Timestamp) -> pd.DataFrame:
    rows = []
    for idx, h in hist:
        s = state_at(h, info.at[idx, "init"], ref)
        if not s:
            continue
        last_code, last_t = h[-1]
        if s == "stuck":
            stage, waiting = last_code, (ref - last_t).days
            # became stuck when both the age and the idle threshold were passed
            since = max(info.at[idx, "init"] + pd.Timedelta(days=STUCK_MIN_AGE_DAYS),
                        last_t + pd.Timedelta(days=STUCK_MIN_IDLE_DAYS))
        else:  # Unhappy: waiting since the Unhappy sign-off; stage = sign-off before it
            stage = h[-2][0] if len(h) > 1 else None
            waiting = (ref - last_t).days
            since = last_t
        rows.append({"idx": idx, "cat": s, "stage": stage, "waiting": waiting, "since": since,
                     "cluster": info.at[idx, "cluster"], "site": info.at[idx, "site"]})
    cols = ["idx", "cat", "stage", "waiting", "since", "cluster", "site"]
    return pd.DataFrame(rows, columns=cols).set_index("idx")


def plot_by_group(info: pd.DataFrame, cur: pd.DataFrame, group: str = "cluster",
                  label: str = "All Clusters", suffix: str = "") -> None:
    """Current backlog per cluster (group='cluster') or per site (group='site')."""
    if cur.empty:
        return
    n_assembled = info.dropna(subset=["init"]).groupby(group).size()
    tab = cur.groupby([group, "cat"]).size().unstack(fill_value=0).reindex(columns=[k for k, *_ in CATS], fill_value=0)
    tab = tab.loc[tab.sum(axis=1).sort_values().index]
    tab.loc["ALL"] = tab.sum()
    wait = cur.groupby(group).waiting.median()
    wait.loc["ALL"] = cur.waiting.median()
    n_assembled.loc["ALL"] = n_assembled.sum()
    of_what = "of assembled" if group == "cluster" else f"of {KIND.lower()} there"
    all_label = "All clusters" if group == "cluster" else "All sites"

    sns.set_theme(style="whitegrid", context="talk")
    height = 8 if group == "cluster" else max(4.5, 0.75 * len(tab) + 2)
    fig, ax = plt.subplots(figsize=(15, height), constrained_layout=True)
    title = "current problem backlog" + ("" if group == "cluster" else " by site")
    ax.set_title(f"{label} - {KIND}: {title}", fontsize=24, pad=12)
    y = np.arange(len(tab))
    left = np.zeros(len(tab))
    for k, lbl, col in CATS:
        ax.barh(y, tab[k], left=left, color=col, alpha=0.9, height=0.6, label=lbl, edgecolor="white")
        for yi, l, v in zip(y, left, tab[k]):
            if v >= 0.06 * tab.sum(axis=1).max():
                ax.text(l + v / 2, yi, f"{int(v)}", ha="center", va="center", fontsize=13, color="#222222")
        left = left + tab[k].to_numpy()
    for yi, c, tot in zip(y, tab.index, left):
        ax.text(tot + left.max() * 0.01, yi,
                f"{int(tot)}  ({100 * tot / n_assembled[c]:.0f}% {of_what}) · median waiting {wait[c]:.0f} d",
                va="center", fontsize=13, color="#333333")
    ax.set_yticks(y)
    ax.set_yticklabels([all_label if c == "ALL" else _label(c) for c in tab.index], fontsize=17)
    ax.axhline(len(tab) - 1.5, color="#888888", linestyle=":", linewidth=1.5)
    ax.set_xlim(0, left.max() * 1.75)
    ax.set_xlabel("Modules")
    ax.yaxis.grid(False)
    ax.text(0.99, 0.02, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="bottom",
            fontsize=11, color="gray")
    ax.legend(loc="lower right", bbox_to_anchor=(1, 0.06), fontsize=LEGEND_FONTSIZE - 2, framealpha=0.9)
    note = (f"% of all {KIND.lower()} assembled in the cluster."
            + (" CERN_JAPAN shown under Japan." if CLUSTER_MERGE else "") if group == "cluster" else
            f"Site = where the module is now. % of the cluster's {KIND.lower()} currently at that site.")
    fig.text(0.01, -0.02,
             "Waiting = days since the Unhappy sign-off (Unhappy) or since the last stage change (Stuck). " + note,
             ha="left", va="top", fontsize=11, color="#444444")
    out = f"{PLOTS}/problem_backlog_by_{group}{suffix}.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")
    print(tab.assign(waiting_median=wait.round(0)).rename(index=lambda c: "All" if c == "ALL" else _label(c)).to_string())


HEATMAPS = {  # cat -> (file stem, title, y meaning, x meaning)
    "stuck":    ("stuck_by_month", "stuck modules",
                 "Stage the module is stuck at", "Month the module became stuck"),
    "uh_early": ("uh_early_by_month", "pulled to Unhappy early",
                 "Last sign-off before Unhappy", "Month moved to Unhappy"),
}


def plot_stage_vs_month(cur: pd.DataFrame, cat: str, ref: pd.Timestamp,
                        label: str = "All Clusters", suffix: str = "") -> None:
    """Heatmap: stage (pipeline order) x month the module entered this backlog category
    (became stuck / moved to Unhappy without a Final Cold sign-off)."""
    stem, what, ylab, xlab = HEATMAPS[cat]
    sub = cur[(cur.cat == cat) & cur.stage.notna()]
    out = f"{PLOTS}/problem_backlog_{stem}{suffix}.png"
    if sub.empty:  # placeholder, so the website shows a message instead of a broken image
        sns.set_theme(style="white", context="talk")
        fig, ax = plt.subplots(figsize=(16, 10), constrained_layout=True)
        ax.set_axis_off()
        ax.set_title(f"{label} - {KIND}: {what} by stage and month  (n=0)", fontsize=22, pad=12)
        ax.text(0.5, 0.5, f"No {what} in the current backlog", ha="center", va="center",
                fontsize=24, color="gray", transform=ax.transAxes)
        fig.text(0.99, 0.01, f"Data: {data_date_str()}", ha="right", va="bottom", fontsize=11, color="gray")
        fig.savefig(out, dpi=150, bbox_inches="tight")
        plt.close(fig)
        return
    month = pd.to_datetime(sub.since, utc=True).dt.tz_localize(None).dt.to_period("M")
    months = pd.period_range(month.min(), ref.tz_localize(None).to_period("M"), freq="M")
    # Every flow stage before Final Cold, in pipeline order (empty rows included), so the
    # all-cluster and per-cluster heatmaps have the same rows; other stages found appended.
    stages = list(STAGE_ORDER) + sorted(set(sub.stage) - set(STAGE_ORDER))
    m = pd.crosstab(sub.stage, month).reindex(index=stages, columns=months, fill_value=0)
    data = m.to_numpy(dtype=float)

    sns.set_theme(style="white", context="talk")
    # Fixed size so the stuck and Unhappy-early heatmaps line up side by side on the website
    fig, ax = plt.subplots(figsize=(16, 10), constrained_layout=True)
    vmax = max(data.max(), 1)
    ax.imshow(np.where(data > 0, data, np.nan), aspect="auto", cmap=HEATMAP_CMAP, vmin=0, vmax=vmax)
    for i in range(data.shape[0]):
        for j in range(data.shape[1]):
            if data[i, j]:
                ax.text(j, i, int(data[i, j]), ha="center", va="center", fontsize=12,
                        color="white" if data[i, j] > 0.6 * vmax else "black")
    for i, n in enumerate(data.sum(axis=1)):  # row totals
        ax.text(data.shape[1] - 0.3, i, f"{int(n)}", ha="left", va="center", fontsize=13, fontweight="bold")
    for j, n in enumerate(data.sum(axis=0)):  # column totals
        if n:
            ax.text(j, -0.75, f"{int(n)}", ha="center", va="bottom", fontsize=12, color="dimgray")
    ax.text(data.shape[1] - 0.3, -0.75, f"{int(data.sum())}", ha="left", va="bottom", fontsize=13,
            color="dimgray", fontweight="bold")
    ax.set_xticks(range(len(months)))
    ax.set_xticklabels([p.strftime("%b\n%Y") if (k == 0 or p.month == 1) else p.strftime("%b") for k, p in enumerate(months)],
                       fontsize=13)
    ax.set_yticks(range(len(stages)))
    ax.set_yticklabels([st.replace("MODULE/", "") for st in stages], fontsize=14)
    ax.set_xticks(np.arange(len(months) + 1) - 0.5, minor=True)
    ax.set_yticks(np.arange(len(stages) + 1) - 0.5, minor=True)
    ax.grid(which="minor", color="white", linewidth=2)
    ax.tick_params(which="minor", length=0)
    ax.set_xlim(-0.5, len(months) + 0.2)
    ax.set_ylim(len(stages) - 0.5, -1.4)
    ax.set_xlabel(xlab)
    ax.set_ylabel(ylab)
    ax.set_title(f"{label} - {KIND}: {what} by stage and month  (n={len(sub)})", fontsize=22, pad=12)
    fig.text(0.99, -0.02, f"Data: {data_date_str()}", ha="right", va="top", fontsize=11, color="gray")
    note = ("Current backlog only. Became stuck = the later of assembly + "
            f"{STUCK_MIN_AGE_DAYS} d and last stage change + {STUCK_MIN_IDLE_DAYS} d."
            if cat == "stuck" else
            "Current backlog only: modules now Unhappy that had no Final Cold sign-off before Unhappy.")
    fig.text(0.01, -0.02, note + " Top row: modules per month; right: per stage.",
             ha="left", va="top", fontsize=12, color="#444444")
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def plot_monthly(info: pd.DataFrame, hist: list, ref: pd.Timestamp,
                 label: str = "All Clusters", suffix: str = "") -> None:
    """Monthly version of plot_over_time: backlog at the end of each month as stacked bars."""
    ends = pd.date_range(BACKLOG_SINCE, ref, freq="ME", tz="UTC")
    if len(ends) == 0 or ends[-1] < ref:
        ends = ends.append(pd.DatetimeIndex([ref]))
    counts = {k: np.zeros(len(ends)) for k, *_ in CATS}
    for idx, h in hist:
        init = info.at[idx, "init"]
        for i, t in enumerate(ends):
            st = state_at(h, init, t)
            if st:
                counts[st][i] += 1
    assembled = np.array([(info["init"] <= t).sum() for t in ends])
    labels = [f"{t:%b}\n{t:%Y}" if (i == 0 or t.month == 1) else f"{t:%b}" for i, t in enumerate(ends)]
    labels[-1] = "now"

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(14, 8), constrained_layout=True)
    ax.set_title(f"{label} - {KIND}: open problem modules at month end", fontsize=24, pad=12)
    x = np.arange(len(ends))
    bottom = np.zeros(len(ends))
    for k, lbl, col in CATS:
        ax.bar(x, counts[k], bottom=bottom, color=col, alpha=0.9, width=0.75, label=lbl, edgecolor="white")
        bottom = bottom + counts[k]
    for xi, tot in zip(x, bottom):
        if tot:
            ax.text(xi, tot + bottom.max() * 0.01, f"{int(tot)}", ha="center", va="bottom", fontsize=12)
    ax.set_xticks(x)
    ax.set_xticklabels(labels, fontsize=13)
    ax.set_ylabel("Modules")
    ax.set_ylim(0, max(bottom.max(), 1) * 1.15)
    ax.xaxis.grid(False)
    ax2 = ax.twinx()
    ax2.plot(x, assembled, color="#9e9e9e", linestyle="--", linewidth=2, marker="o", markersize=5,
             label=f"{KIND} assembled (cumulative)")
    ax2.set_ylabel(f"{KIND} assembled", color="#757575")
    ax2.tick_params(axis="y", labelcolor="#757575")
    ax2.set_ylim(0, max(assembled.max(), 1) * 1.1)
    ax2.grid(False)
    ax.text(0.01, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="left", va="top",
            fontsize=11, color="gray")
    h1, l1 = ax.get_legend_handles_labels()
    h2, l2 = ax2.get_legend_handles_labels()
    ax.legend(h1[::-1] + h2, l1[::-1] + l2, loc="upper left", bbox_to_anchor=(0, 0.93),
              fontsize=LEGEND_FONTSIZE - 2, framealpha=0.9)
    fig.text(0.01, -0.02,
             "State at the end of each month (last bar: export date), reconstructed from stage sign-offs. "
             "Unhappy - completed flow: had a Final Cold sign-off before Unhappy; pulled early: no Final Cold sign-off.\n"
             f"Stuck: not completed, assembled > {STUCK_MIN_AGE_DAYS} d earlier and no stage change for > "
             f"{STUCK_MIN_IDLE_DAYS} d (as of each date). Modules leave the backlog when moved to Graveyard, reworked or completed.",
             ha="left", va="top", fontsize=11, color="#444444", linespacing=1.4)
    out = f"{PLOTS}/problem_backlog_monthly{suffix}.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


POST_FC_ORDER = ["MODULE/FINAL_COLD", "MODULE/FINAL_METROLOGY", "MODULE/QC_STATUS",
                 "MODULE/COMPLETE", "MODULE/RECEPTION", "MODULE/TAB_CUTTING", "MODULE/LOADED"]


# Columns merged for the 1D stage plot (key -> column it is counted under).
STAGE_1D_MERGE = {
    "MODULE/INITIAL_COLD": "MODULE/INITIAL_WARM",
    "MODULE/POST_PARYLENE_COLD": "MODULE/POST_PARYLENE",
    "MODULE/POST_PARYLENE_WARM": "MODULE/POST_PARYLENE",
    "MODULE/QC_CROSSCHECK": "MODULE/FINAL_WARM",
    **{st: "MODULE/FINAL_COLD" for st in POST_FC_ORDER if st != "MODULE/FINAL_COLD"},
}


def plot_stage_1d(cur: pd.DataFrame, label: str = "All Clusters", suffix: str = "") -> None:
    """Stacked bars per stage: stuck modules at that stage, and Unhappy modules by their
    last sign-off before Unhappy."""
    cur = cur.assign(stage=cur.stage.map(lambda st: STAGE_1D_MERGE.get(st, st)))
    cur = cur[cur.stage != "MODULE/GRAVEYARD"]  # revived-from-Graveyard modules: not a flow stage
    if cur.empty:
        return
    order = [st for st in STAGE_ORDER + POST_FC_ORDER if st not in STAGE_1D_MERGE]
    # merged Post-parylene warm + cold column (not a stage itself) goes after Wirebond protection
    order.insert(order.index("MODULE/WIREBOND_PROTECTION") + 1, "MODULE/POST_PARYLENE")
    stages = [st for st in order if st in set(cur.stage)]
    stages += sorted(set(cur.stage.dropna()) - set(stages))
    tab = pd.crosstab(cur.stage, cur.cat).reindex(index=stages, columns=[k for k, *_ in CATS], fill_value=0)

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(13, 8), constrained_layout=True)
    ax.set_title(f"{label} - {KIND}: where problem modules leave the flow", fontsize=24, pad=12)
    x = np.arange(len(stages))
    bottom = np.zeros(len(stages))
    for k, lbl, col in CATS[::-1]:  # stuck at the bottom: it's 'at' the stage
        ax.bar(x, tab[k], bottom=bottom, color=col, alpha=0.9, width=0.75, label=lbl, edgecolor="white")
        bottom = bottom + tab[k].to_numpy()
    for xi, tot in zip(x, bottom):
        if tot:
            ax.text(xi, tot + bottom.max() * 0.01, f"{int(tot)}", ha="center", va="bottom", fontsize=13)
    pretty = [st.replace("MODULE/", "").replace("_", " ").title()
              .replace("Lts", "LTS").replace("Qc ", "QC ") for st in stages]
    ax.set_xticks(x)
    ax.set_xticklabels(pretty, rotation=40, ha="right", fontsize=14)
    ax.set_ylabel("Modules")
    ax.set_ylim(0, max(bottom.max(), 1) * 1.12)
    ax.xaxis.grid(False)
    ax.text(0.99, 0.97, f"Data: {data_date_str()}", transform=ax.transAxes, ha="right", va="top",
            fontsize=11, color="gray")
    handles, labels = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], labels[::-1], loc="upper right", bbox_to_anchor=(1, 0.93),
              fontsize=LEGEND_FONTSIZE - 2, framealpha=0.9)
    fig.text(0.01, -0.02,
             "Current backlog, stages in pipeline order. Stuck: the stage the module is sitting at. "
             "Unhappy: the last sign-off before the module was moved to Unhappy.\n"
             "Merged: Initial Cold into Initial Warm; Post Parylene Warm/Cold into Post Parylene; QC Crosscheck into Final Warm;\n"
             "Final Cold and every later stage (Final Metrology, QC Status, Complete, Reception, ...) into Final Cold.",
             ha="left", va="top", fontsize=11, color="#444444")
    out = f"{PLOTS}/problem_backlog_stages_1d{suffix}.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def main() -> None:
    _, quads = load_quads()
    info, hist, ref = build(quads)
    print(f"Reference date (latest stage change): {ref:%Y-%m-%d}")
    plot_over_time(info, hist, ref)
    plot_monthly(info, hist, ref)
    cur = current_backlog(info, hist, ref)
    plot_by_group(info, cur, "cluster")
    for cat in HEATMAPS:
        plot_stage_vs_month(cur, cat, ref)
    plot_stage_1d(cur)

    # Per cluster (CERN_JAPAN separately), broken down by current site
    for code in sorted(info["cluster_raw"].dropna().unique()):
        if code not in SHORT:
            continue
        keep = info.index[info["cluster_raw"] == code]
        sub_info = info.loc[keep]
        keep_set = set(keep)
        sub_hist = [(i, h) for i, h in hist if i in keep_set]
        sub_cur = cur.loc[cur.index.intersection(keep)]
        label, suffix = _label(code), f"_{SHORT[code]}"
        print(f"\n--- {label} ---")
        plot_over_time(sub_info, sub_hist, ref, label, suffix)
        plot_monthly(sub_info, sub_hist, ref, label, suffix)
        plot_by_group(sub_info, sub_cur, "site", label, suffix)
        for cat in HEATMAPS:
            plot_stage_vs_month(sub_cur, cat, ref, label, suffix)
        plot_stage_1d(sub_cur, label, suffix)


if __name__ == "__main__":
    main()
