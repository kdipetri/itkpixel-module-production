"""Time from assembly to completion for recently assembled quads, by cluster.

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

Output:
  output/yield/time_to_completion_km.png
  output/yield/time_to_completion_stages.png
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
    UG_STAGES,
    data_date_str,
    load_quads,
)
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/yield/<this folder>/

RECENT_SINCE = pd.Timestamp("2026-01-01", tz="UTC")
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


def build_cohort(quads: pd.DataFrame) -> pd.DataFrame:
    """One row per recent quad: cluster, days to completion (or censoring), event flag,
    and days spent per stage group before completion."""
    hist = quads["MODULE.stages"].apply(_history)
    ref = max((h[-1][1] for h in hist if h), default=pd.NaT)
    rows = []
    for idx, h in hist.items():
        init = next((t for c, t in h if c == "MODULE/INIT"), pd.NaT)
        if pd.isna(init) or init < RECENT_SINCE:
            continue
        done_t = next((t for c, t in h if c in DONE_CODES and t >= init), pd.NaT)
        event = pd.notna(done_t)
        end = done_t if event else ref
        row = {"idx": idx, "days": (end - init).total_seconds() / 86400, "event": event}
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
    out = f"{OUTPUT}/time_to_completion_km.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")
    print(f"\n{'cluster':<14} {'n':>5} {'KM median':>10} {'open@120d':>10} {'open@180d':>10}")
    for c, n, med, o120, o180 in stats:
        print(f"{_label(c):<14} {n:>5} {med:>9.0f}d {100*o120:>9.0f}% {100*o180:>9.0f}%")


def plot_stages(df: pd.DataFrame) -> None:
    """Bar length = median days to completion; split into stage groups by each
    group's share of the mean time; whisker from the median to the 90th percentile."""
    done = df[df.event]
    names = [g for g, *_ in STAGE_GROUPS]
    colors = {g: col for g, _, col in STAGE_GROUPS}
    rows = []
    for c in _cluster_order(df):
        g = done[done.cluster == c]
        if len(g):
            rows.append((_label(c), g))
    rows.sort(key=lambda r: r[1].days.median())
    rows.append(("All clusters", done))

    med = np.array([r[1].days.median() for r in rows])
    p90 = np.array([r[1].days.quantile(0.9) for r in rows])
    shares = np.array([[r[1][n].mean() for n in names] for r in rows])
    shares = shares / shares.sum(axis=1, keepdims=True)

    sns.set_theme(style="whitegrid", context="talk")
    fig, ax = plt.subplots(figsize=(15, 9), constrained_layout=True)
    ax.set_title(f"Quads assembled since {RECENT_SINCE:%b %Y} — where the time goes", fontsize=24, pad=12)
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
    ax.axhline(len(rows) - 1 - height / 2 - 0.08, color="#888888", linestyle=":", linewidth=1.5)  # just under "All clusters", clear of the label above the next bar
    ax.set_xlabel("Days from assembly to completion")
    ax.set_xlim(0, p90.max() * 1.12)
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
    out = f"{OUTPUT}/time_to_completion_stages.png"
    fig.savefig(out, dpi=150, bbox_inches="tight")
    plt.close(fig)
    print(f"Saved: {out}")


def main() -> None:
    _, quads = load_quads()
    df = build_cohort(quads)
    print(f"Quads assembled since {RECENT_SINCE:%Y-%m-%d}: {len(df)} "
          f"(completed {int(df.event.sum())}, still open {int((~df.event).sum())})")
    plot_km(df)
    plot_stages(df)


if __name__ == "__main__":
    main()
