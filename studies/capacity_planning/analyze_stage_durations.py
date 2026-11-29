"""Deeper look at time-to-completion: per-transition stage durations for quad modules.

Timestamps are the FIRST entry into each stage (rework loops make "latest" inflate
the tails). Negative durations (stage B entered before stage A) are counted as a
data-quality flag and excluded from the statistics. Transitions under one hour are
kept but reported separately: they usually mean bulk sign-off in the DB rather than
real processing time.

Outputs (plots/durations/):
  quarterly_<CLUSTER>.png           median ± IQR per stage vs. quarter the stage was completed
  batch_<CLUSTER>.png               median ± IQR per stage vs. bare-module batch
  recent_cluster_comparison.png     clusters side by side, transitions whose end stage was signed off
                                    in the last 90 days (recent60_*: last 60 days)
  recent_median_heatmap.png         same cohort as a cluster x transition heatmap
  [recent_]q75_heatmap.png          as the median heatmaps, but the 75th percentile
  median_heatmap.png                all-time median days per cluster x transition
  fast_signoff_heatmap.png          fraction of transitions < 1 h
  obwp_split.png                    UNMASKING → THERMAL_CYCLES with / without OBWP
  completion_quarterly_ALL.png      INIT → FINAL_COLD by quarter of completion, all clusters
  completion_quarterly_by_cluster.png  same, one coloured series per cluster
All plots except obwp_split are also made for the grouped SHORT_TRANSITIONS with a
'_short' suffix (e.g. quarterly_short_<CLUSTER>.png),
and output/stage_durations_summary.csv, output/stage_durations_recent[60]_summary.csv.
"""
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from matplotlib.colors import LogNorm

from itkprod.clusters import apply_cern_japan_cluster
from itkprod.components import filter_components, load_data
from itkprod.plotting import shorten_batch_name, add_data_timestamp
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

plt.style.use("seaborn-v0_8-whitegrid")
plt.rcParams.update({"savefig.dpi": 200, "savefig.bbox": "tight", "font.size": 11})

OUT_DIR = f"{OUTPUT}/durations"
# 'recent' windows: file prefix -> days. The end stage must be signed off inside the window.
RECENT_WINDOWS = {'recent': 90, 'recent60': 60}
FIRST_QUARTER = pd.Period("2025Q1", "Q")  # earlier quarters have too few modules

CLUSTERS = [
    "PIXEL_MODULE_JAPAN", "PIXEL_MODULE_CERN_JAPAN", "PIXEL_MODULE_FRANCE",
    "PIXEL_MODULE_GERMANY_BMBF", "PIXEL_MODULE_GERMANY_MPI", "PIXEL_MODULE_UK",
    "PIXEL_MODULE_USA", "PIXEL_MODULE_ITALY", "PIXEL_MODULE_CERN",
]

OBWP = 'MODULE/WIREBOND_PROTECTION'
TRANSITIONS = [
    ('MODULE/INIT',               'MODULE/ASSEMBLY'),
    ('MODULE/ASSEMBLY',           'MODULE/WIREBONDING'),
    ('MODULE/WIREBONDING',        'MODULE/INITIAL_WARM'),
    ('MODULE/INITIAL_WARM',       'MODULE/PARYLENE_MASKING'),
    ('MODULE/PARYLENE_MASKING',   'MODULE/PARYLENE_COATING'),
    ('MODULE/PARYLENE_COATING',   'MODULE/PARYLENE_UNMASKING'),
    ('MODULE/PARYLENE_UNMASKING', OBWP),
    (OBWP,                        'MODULE/THERMAL_CYCLES'),
    ('MODULE/PARYLENE_UNMASKING', 'MODULE/THERMAL_CYCLES'),
    ('MODULE/THERMAL_CYCLES',     'MODULE/FINAL_WARM'),
    ('MODULE/FINAL_WARM',         'MODULE/FINAL_COLD'),
    ('MODULE/INIT',               'MODULE/FINAL_COLD'),  # total, robust to bulk sign-off
]
# Grouped transitions: fewer boundaries, so less sensitive to bulk sign-off
SHORT_TRANSITIONS = [
    ('MODULE/INIT',               'MODULE/WIREBONDING'),
    ('MODULE/WIREBONDING',        'MODULE/INITIAL_WARM'),
    ('MODULE/INITIAL_WARM',       'MODULE/PARYLENE_UNMASKING'),
    ('MODULE/PARYLENE_UNMASKING', 'MODULE/FINAL_COLD'),
    ('MODULE/INIT',               'MODULE/FINAL_COLD'),
]
ALL_TRANSITIONS = list(dict.fromkeys(TRANSITIONS + SHORT_TRANSITIONS))
TRANSITION_SETS = {'': TRANSITIONS, '_short': SHORT_TRANSITIONS}
STAGES = sorted({s for pair in ALL_TRANSITIONS for s in pair})
SHORT = {
    'MODULE/INIT': 'INIT', 'MODULE/ASSEMBLY': 'ASSEMBLY', 'MODULE/WIREBONDING': 'WB',
    'MODULE/INITIAL_WARM': 'INIT WARM', 'MODULE/PARYLENE_MASKING': 'MASK',
    'MODULE/PARYLENE_COATING': 'COAT', 'MODULE/PARYLENE_UNMASKING': 'UNMASK',
    OBWP: 'OBWP', 'MODULE/THERMAL_CYCLES': 'TC', 'MODULE/FINAL_WARM': 'FINAL WARM',
    'MODULE/FINAL_COLD': 'FINAL COLD',
}
ONE_HOUR = 1 / 24
INK, INK_MUTED = '#1f1f1e', '#6b6a66'
BLUE, ORANGE = '#2a78d6', '#e8710a'
HEATMAP_CMAP = plt.get_cmap('YlGnBu')


def _label(pair):
    return f"{SHORT[pair[0]]} → {SHORT[pair[1]]}"


def _cluster_name(c):
    return 'All clusters' if c == 'ALL' else c.replace('PIXEL_MODULE_', '').replace('_', ' ')


def _first_entry_times(stages):
    out = {}
    for s in stages:
        code, t = s.get('code'), s.get('dateTime')
        if code in STAGES and t and (code not in out or t < out[code]):
            out[code] = t
    return out


def build_duration_table(df, bm_df, data_date):
    """Long table: one row per module x transition with duration in days."""
    T = pd.DataFrame([_first_entry_times(st) for st in df['MODULE.stages']], index=df.index)
    T = T.reindex(columns=STAGES).apply(pd.to_datetime, utc=True)
    rows = []
    for a, b in ALL_TRANSITIONS:
        dt = (T[b] - T[a]).dt.total_seconds() / 86400
        ok = dt.notna()
        rows.append(pd.DataFrame({
            'serialNumber': df.loc[ok, 'MODULE.serialNumber'],
            'cluster':      df.loc[ok, 'MODULE.cluster_code'],
            'has_obwp':     T.loc[ok, OBWP].notna(),
            'transition':   _label((a, b)),
            'start':        T.loc[ok, a],
            'end':          T.loc[ok, b],
            'bm_sn':        df.loc[ok, 'BARE_MODULE_0.serialNumber'],
            'days':         dt[ok],
        }))
    long_df = pd.concat(rows, ignore_index=True)

    batches = bm_df[['BARE_MODULE.serialNumber', 'BARE_MODULE.batch_number', 'BARE_MODULE.cts']].rename(
        columns={'BARE_MODULE.serialNumber': 'bm_sn', 'BARE_MODULE.batch_number': 'batch',
                 'BARE_MODULE.cts': 'batch_cts'})
    return long_df.merge(batches, on='bm_sn', how='left')


def summarize(long_df):
    def stats(g):
        d = g['days']
        pos = d[d >= 0]
        return pd.Series({
            'n':             len(pos),
            'median_days':   pos.median(),
            'q25_days':      pos.quantile(0.25),
            'q75_days':      pos.quantile(0.75),
            'p90_days':      pos.quantile(0.90),
            'mean_days':     pos.mean(),
            'frac_under_1h': (pos < ONE_HOUR).mean() if len(pos) else np.nan,
            'n_negative':    int((d < 0).sum()),
        })
    order = [_label(p) for p in ALL_TRANSITIONS]
    per = long_df.groupby(['cluster', 'transition']).apply(stats, include_groups=False).reset_index()
    tot = long_df.assign(cluster='ALL').groupby(['cluster', 'transition']).apply(stats, include_groups=False).reset_index()
    out = pd.concat([per, tot], ignore_index=True)
    out['transition'] = pd.Categorical(out['transition'], order, ordered=True)
    out['cluster'] = pd.Categorical(out['cluster'], CLUSTERS + ['ALL'], ordered=True)
    return out.sort_values(['cluster', 'transition'])


def _heatmap(summary, value, path, title, fmt, norm, cbar_label, data_date, min_n=10,
             transitions=TRANSITIONS):
    cols = [_label(p) for p in transitions]
    piv = summary.pivot(index='cluster', columns='transition', values=value).reindex(columns=cols)
    n   = summary.pivot(index='cluster', columns='transition', values='n').reindex(columns=cols)
    piv = piv.where(n >= min_n)
    fig, ax = plt.subplots(figsize=(max(8, 1.55 * len(cols) + 3.6), 0.8 * len(piv) + 3.5))
    data = np.ma.masked_invalid(piv.values.astype(float))
    im = ax.imshow(data, cmap=HEATMAP_CMAP, norm=norm, aspect='auto')
    # hatched background marks cells with too few modules
    ax.set_facecolor('white')
    ax.patch.set_hatch('//')
    ax.patch.set_edgecolor('#d9d9d9')
    ax.grid(False)
    for i in range(piv.shape[0]):
        for j in range(piv.shape[1]):
            v, k = piv.iat[i, j], n.iat[i, j]
            if np.isnan(v):
                continue
            rgba = im.cmap(im.norm(v))
            lum = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]
            ax.text(j, i - 0.12, fmt(v), ha='center', va='center', fontsize=18, fontweight='bold',
                    color='white' if lum < 0.5 else INK)
            ax.text(j, i + 0.3, f"n={int(k)}", ha='center', va='center', fontsize=12,
                    color='white' if lum < 0.5 else INK)
    # separator before the all-cluster row
    ax.axhline(len(CLUSTERS) - 0.5, color='white', linewidth=4)
    ax.set_xticks(range(piv.shape[1]))
    ax.set_xticklabels(piv.columns, rotation=30, ha='right', fontsize=16)
    ax.set_yticks(range(piv.shape[0]))
    ax.set_yticklabels([_cluster_name(c) for c in piv.index], fontsize=17)
    ax.set_title(title, loc='left', fontsize=20, color=INK, pad=12)
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
    cb.set_label(cbar_label, fontsize=16)
    cb.ax.tick_params(labelsize=14)
    add_data_timestamp(fig, data_date)
    fig.savefig(path)
    plt.close(fig)


def _errorbar_grid(groups, order, xlabels, title, path, data_date, min_n=5, ylabel='days',
                   transitions=TRANSITIONS, totals=None):
    """One panel per transition; median ± IQR per group, in the plot_duration style.

    groups: {transition label: {group key: Series of days}}
    The last transition is treated as the total and gets a tinted background.
    totals: optional {group key: n modules}; adds bars on a right-hand axis showing the
    fraction of each group's modules that are counted in the panel.
    """
    ncols = 4 if len(transitions) > 6 else 3
    nrows = -(-len(transitions) // ncols)
    panel_w = max(5, 0.16 * len(order))
    fig, axes = plt.subplots(nrows, ncols, figsize=(panel_w * ncols, 4.4 * nrows), sharex=True,
                             squeeze=False)
    for ax in axes.flat[len(transitions):]:
        ax.axis('off')
    x = np.arange(len(order))
    ax2 = None
    for ax, pair in zip(axes.flat, transitions):
        lbl = _label(pair)
        med, lo, hi, ns = [], [], [], []
        for key in order:
            d = groups.get(lbl, {}).get(key, pd.Series(dtype=float))
            ns.append(len(d))
            if len(d) >= min_n:
                m = d.median()
                med.append(m)
                lo.append(m - d.quantile(0.25))
                hi.append(d.quantile(0.75) - m)
            else:
                med.append(np.nan); lo.append(np.nan); hi.append(np.nan)
        if totals is not None:
            frac = [k / totals[key] if totals.get(key) else 0 for key, k in zip(order, ns)]
            ax2 = ax.twinx()
            ax2.bar(x, frac, alpha=0.25, color='steelblue', width=0.6, zorder=1)
            ax2.set_ylim(0, 1)
            ax2.grid(False)
            ax2.tick_params(axis='y', labelcolor='steelblue', color='steelblue', labelsize=9)
            ax2.spines['right'].set_color('steelblue')
            ax2.spines['right'].set_linestyle('--')
            ax2.set_ylabel('Fraction counted', color='steelblue', fontsize=10)
            ax.set_zorder(ax2.get_zorder() + 1)
            ax.patch.set_visible(False)
        ax.errorbar(x, med, yerr=[lo, hi], fmt='o', capsize=4, markersize=6, color=BLUE, zorder=2)
        top = np.nanmax(np.array(med) + np.array(hi)) if np.isfinite(med).any() else 1
        for xi, (m, k) in enumerate(zip(med, ns)):
            if np.isfinite(m) and len(order) <= 30:
                ax.text(xi, top * 1.04, str(k), ha='center', va='bottom', fontsize=7, color=INK_MUTED)
        ax.set_ylim(0, top * 1.15)
        ax.set_title(lbl, loc='left', fontsize=13, color=INK)
        ax.set_ylabel(ylabel)
        ax.set_xticks(x)
        ax.set_xticklabels(xlabels, rotation=60 if len(order) > 6 else 30, ha='right', fontsize=9)
        ax.tick_params(axis='x', labelbottom=True)
    # tint the total panel; with a twin axis the main patch is hidden, so tint the twin
    (ax2 if totals is not None else axes.flat[len(transitions) - 1]).set_facecolor('#f4f8fe')
    note = ("Marker: median, bars: 25–75%.  " +
            ("Grey numbers: n modules.  " if len(order) <= 30 else "") +
            f"Groups with n < {min_n} omitted.  Durations use first entry into each stage.")
    if totals is not None:
        note += "\nShaded bars (right axis): fraction of the batch's modules counted in the panel."
    fig.text(0.01, 1.0 + (0.045 if totals is not None else 0.025), title,
             ha='left', va='bottom', fontsize=18, color=INK)
    fig.text(0.01, 1.0, note, ha='left', va='bottom', fontsize=12, color=INK_MUTED)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(path)
    plt.close(fig)


def _groups(df, key):
    return {lbl: dict(tuple(g.groupby(key, observed=True)['days']))
            for lbl, g in df.groupby('transition')}


def plot_quarterly(long_df, cluster, data_date, transitions=TRANSITIONS, suffix=''):
    """Time per stage vs. the quarter in which the transition finished (stage B entered)."""
    pos = long_df[long_df['days'] >= 0]
    if cluster != 'ALL':
        pos = pos[pos['cluster'] == cluster]
    if pos.empty:
        return
    pos = pos.assign(quarter=pos['end'].dt.tz_localize(None).dt.to_period('Q'))
    pos = pos[pos['quarter'] >= FIRST_QUARTER]
    if pos.empty:
        return
    order = sorted(pos['quarter'].unique())
    _errorbar_grid(_groups(pos, 'quarter'), order, [str(q) for q in order],
                   f"{_cluster_name(cluster)} — time per stage by quarter the stage was completed",
                   f"{OUT_DIR}/quarterly{suffix}_{cluster}.png", data_date, transitions=transitions)


# Categorical cluster colours (fixed order) + marker shapes as secondary encoding
CLUSTER_COLORS = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948']
CLUSTER_MARKERS = ['o', 's', 'D', '^', 'v', 'P', 'X', 'h']
TOTAL = ('MODULE/INIT', 'MODULE/FINAL_COLD')


def _completion_by_quarter(long_df):
    pos = long_df[(long_df['transition'] == _label(TOTAL)) & (long_df['days'] >= 0)]
    pos = pos.assign(quarter=pos['end'].dt.tz_localize(None).dt.to_period('Q'))
    return pos[pos['quarter'] >= FIRST_QUARTER]


def _quarter_axis(ax, order, data_date):
    current = pd.Period(data_date, 'Q')
    ax.set_xticks(range(len(order)))
    ax.set_xticklabels([f"{q}\n(so far)" if q == current else str(q) for q in order], fontsize=13)
    ax.set_xlabel('Quarter the module reached FINAL COLD', fontsize=14)
    ax.set_ylabel('INIT → FINAL COLD (days)', fontsize=14)
    ax.tick_params(axis='y', labelsize=13)


def plot_completion_quarterly(long_df, data_date, min_n=5):
    """INIT → FINAL COLD vs. quarter of completion: all clusters, and one series per cluster."""
    pos = _completion_by_quarter(long_df)
    order = sorted(pos['quarter'].unique())
    x = np.arange(len(order))
    note = (f"Marker: median, bars: 25–75%.  Quarter of first FINAL COLD sign-off.  "
            f"Points with n < {min_n} omitted.  Durations use first entry into each stage.")

    # 1) all clusters
    g = pos.groupby('quarter')['days']
    med, q25, q75, n = (g.median().reindex(order), g.quantile(.25).reindex(order),
                        g.quantile(.75).reindex(order), g.size().reindex(order))
    fig, ax = plt.subplots(figsize=(11, 6.5))
    ax.errorbar(x, med, yerr=[med - q25, q75 - med], fmt='o-', capsize=5, markersize=9,
                linewidth=2, color=BLUE)
    for xi, (m, hi, k) in enumerate(zip(med, q75, n)):
        ax.text(xi, hi + 3, f"{m:.0f} d", ha='center', va='bottom', fontsize=13, color=INK)
        ax.text(xi, hi + 3, f"n={k}\n\n", ha='center', va='bottom', fontsize=10, color=INK_MUTED,
                linespacing=1.1)
    _quarter_axis(ax, order, data_date)
    ax.set_ylim(0, q75.max() * 1.22)
    fig.text(0.01, 1.04, "Time to completion (INIT → FINAL COLD) — all clusters",
             ha='left', va='bottom', fontsize=18, color=INK)
    fig.text(0.01, 1.0, note, ha='left', va='bottom', fontsize=11, color=INK_MUTED)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/completion_quarterly_ALL.png")
    plt.close(fig)

    # 2) one series per cluster (CERN-Japan left out, as in the rate plots)
    clusters = [c for c in CLUSTERS if c != 'PIXEL_MODULE_CERN_JAPAN']
    width = 0.7
    offsets = np.linspace(-width / 2, width / 2, len(clusters))
    fig, ax = plt.subplots(figsize=(15, 7.5))
    ends = []
    for c, off, color, marker in zip(clusters, offsets, CLUSTER_COLORS, CLUSTER_MARKERS):
        g = pos[pos['cluster'] == c].groupby('quarter')['days']
        k = g.size().reindex(order, fill_value=0)
        med = g.median().reindex(order).where(k >= min_n)
        lo = (med - g.quantile(.25).reindex(order)).where(k >= min_n)
        hi = (g.quantile(.75).reindex(order) - med).where(k >= min_n)
        ax.errorbar(x + off, med, yerr=[lo, hi], fmt=marker, linestyle='-', capsize=2.5,
                    markersize=8, linewidth=1.6, elinewidth=1.1, color=color,
                    markeredgecolor='white', markeredgewidth=0.8, label=_cluster_name(c))
        last = med.last_valid_index()
        if last is not None:
            ends.append((med[last], x[order.index(last)] + off, _cluster_name(c), color))
    for xi in x[:-1]:
        ax.axvline(xi + 0.5, color='#e2e1dc', linewidth=1, zorder=0)
    ax.grid(axis='x', visible=False)
    _quarter_axis(ax, order, data_date)
    ax.set_xlim(-0.6, len(order) - 0.4 + 1.2)
    ax.set_ylim(bottom=0)
    # end labels, nudged apart so they don't overlap; a dotted leader joins each to its point
    gap = 0.045 * ax.get_ylim()[1]
    ends.sort()
    ys = [e[0] for e in ends]
    for i in range(1, len(ys)):
        ys[i] = max(ys[i], ys[i - 1] + gap)
    shift = max(0, ys[-1] - ax.get_ylim()[1] * 0.97) if ys else 0
    label_x = x[-1] + width / 2 + 0.3
    for (y0, x0, name, color), y in zip(ends, ys):
        y -= shift
        ax.plot([x0, label_x - 0.18, label_x - 0.05], [y0, y0, y], color=color, linewidth=0.9,
                linestyle=':')
        ax.text(label_x, y, name, va='center', ha='left', fontsize=12, color=INK)
    ax.legend(loc='upper left', fontsize=12, frameon=True, ncol=2)
    fig.text(0.01, 1.04, "Time to completion (INIT → FINAL COLD) — by cluster",
             ha='left', va='bottom', fontsize=18, color=INK)
    fig.text(0.01, 1.0, note + "  Labels at right: latest median.  CERN-Japan omitted.",
             ha='left', va='bottom', fontsize=11, color=INK_MUTED)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/completion_quarterly_by_cluster.png")
    plt.close(fig)


def module_batches(df, bm_df):
    """One row per module with its cluster and bare-module batch (via BARE_MODULE_0)."""
    bm = bm_df[['BARE_MODULE.serialNumber', 'BARE_MODULE.batch_number', 'BARE_MODULE.cts']].rename(
        columns={'BARE_MODULE.serialNumber': 'bm_sn', 'BARE_MODULE.batch_number': 'batch',
                 'BARE_MODULE.cts': 'batch_cts'})
    mods = df[['MODULE.serialNumber', 'MODULE.cluster_code', 'BARE_MODULE_0.serialNumber']].rename(
        columns={'MODULE.cluster_code': 'cluster', 'BARE_MODULE_0.serialNumber': 'bm_sn'})
    return mods.merge(bm, on='bm_sn', how='inner').dropna(subset=['batch'])


def plot_by_batch(long_df, mod_batches, cluster, data_date, transitions=TRANSITIONS, suffix=''):
    pos = long_df[(long_df['days'] >= 0) & long_df['batch'].notna()]
    mods = mod_batches
    if cluster != 'ALL':
        pos = pos[pos['cluster'] == cluster]
        mods = mods[mods['cluster'] == cluster]
    if mods.empty:
        return
    totals = mods.groupby('batch').size().to_dict()
    order = list(mods.groupby('batch')['batch_cts'].min().sort_values().index)
    _errorbar_grid(_groups(pos, 'batch'), order, [shorten_batch_name(b) for b in order],
                   f"{_cluster_name(cluster)} — time per stage by bare-module batch",
                   f"{OUT_DIR}/batch{suffix}_{cluster}.png", data_date, transitions=transitions,
                   totals=totals)


def _recent(long_df, data_date, days):
    """Transitions whose end stage was first signed off in the last `days` days."""
    return long_df[long_df['end'] >= pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)]


def plot_recent_cluster_comparison(recent_df, data_date, days, prefix, transitions=TRANSITIONS,
                                   suffix=''):
    """Compare clusters using transitions whose end stage was signed off in the last `days` days."""
    recent = recent_df[recent_df['days'] >= 0]
    order = CLUSTERS + ['ALL']
    groups = _groups(recent, 'cluster')
    for lbl, g in recent.groupby('transition'):
        groups.setdefault(lbl, {})['ALL'] = g['days']
    _errorbar_grid(groups, order, [_cluster_name(c) for c in order],
                   f"Time per stage by cluster — end stage signed off in the last {days} days",
                   f"{OUT_DIR}/{prefix}_cluster_comparison{suffix}.png", data_date,
                   transitions=transitions)


def plot_obwp_split(long_df, path, data_date):
    lbl = _label(('MODULE/PARYLENE_UNMASKING', 'MODULE/THERMAL_CYCLES'))
    sub = long_df[(long_df['transition'] == lbl) & (long_df['days'] >= 0)]
    rows = CLUSTERS + ['ALL']
    fig, ax = plt.subplots(figsize=(9, 7))
    for k, (flag, color, name) in enumerate([(True, ORANGE, 'with OBWP'), (False, BLUE, 'without OBWP')]):
        data, pos_y = [], []
        for i, c in enumerate(rows):
            d = sub[sub['has_obwp'] == flag]
            d = d['days'] if c == 'ALL' else d.loc[d['cluster'] == c, 'days']
            if len(d) >= 10:
                data.append(d.clip(lower=ONE_HOUR).values)
                pos_y.append(i + 1 + (k - 0.5) * 0.38)
                ax.text(380, pos_y[-1], f"{len(d)}", ha='right', va='center', fontsize=8, color=INK_MUTED)
        if data:
            ax.boxplot(data, positions=pos_y, vert=False, whis=(10, 90), showfliers=False,
                       widths=0.32, patch_artist=True,
                       boxprops=dict(facecolor=color, alpha=0.35, edgecolor=color),
                       medianprops=dict(color=color, linewidth=2.5),
                       whiskerprops=dict(color=color), capprops=dict(color=color))
        ax.plot([], [], color=color, linewidth=6, alpha=0.6, label=name)
    ax.set_yticks(range(1, len(rows) + 1))
    ax.set_yticklabels([_cluster_name(c) for c in rows])
    ax.invert_yaxis()
    ax.set_xscale('log')
    ax.set_xlim(ONE_HOUR * 0.8, 400)
    ax.set_xticks([1 / 24, 1, 7, 30, 100, 365])
    ax.set_xticklabels(['1h', '1d', '1w', '1m', '100d', '1y'])
    ax.set_title('UNMASK → TC: modules with vs. without wirebond protection', loc='left',
                 fontsize=13, color=INK)
    ax.legend(loc='lower right', frameon=True)
    add_data_timestamp(fig, data_date)
    fig.savefig(path)
    plt.close(fig)


def main():
    module_df, bm_df, flex_df, data_date = load_data()
    module_df, bm_df, flex_df = filter_components(module_df, bm_df, flex_df)
    module_df, bm_df = apply_cern_japan_cluster(module_df, bm_df)
    quad_df = module_df[module_df['MODULE.type_code'].str.contains('QUAD', na=False)]

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    long_df = build_duration_table(quad_df, bm_df, data_date)
    mod_batches = module_batches(quad_df, bm_df)

    summary = summarize(long_df)
    summary.to_csv(f"{OUTPUT}/stage_durations_summary.csv", index=False, float_format='%.3f')
    recent_dfs = {prefix: _recent(long_df, data_date, days) for prefix, days in RECENT_WINDOWS.items()}
    recent_summaries = {prefix: summarize(d) for prefix, d in recent_dfs.items()}
    for prefix, rs in recent_summaries.items():
        rs.to_csv(f"{OUTPUT}/stage_durations_{prefix}_summary.csv", index=False, float_format='%.3f')

    fmt_days = lambda v: f"{v:.1f}" if v >= 1 else f"{v * 24:.0f}h"
    for suffix, transitions in TRANSITION_SETS.items():
        _heatmap(summary, 'median_days', f"{OUT_DIR}/median_heatmap{suffix}.png",
                 'Median days between stages (all modules, first entry), quad modules',
                 fmt_days, LogNorm(vmin=0.1, vmax=100), 'median days (log)', data_date,
                 transitions=transitions)
        _heatmap(summary, 'q75_days', f"{OUT_DIR}/q75_heatmap{suffix}.png",
                 'Upper quartile (75%) days between stages (all modules, first entry), quad modules',
                 fmt_days, LogNorm(vmin=0.1, vmax=200), '75th percentile days (log)', data_date,
                 transitions=transitions)
        for prefix, days in RECENT_WINDOWS.items():
            rs = recent_summaries[prefix]
            plot_recent_cluster_comparison(recent_dfs[prefix], data_date, days, prefix,
                                           transitions=transitions, suffix=suffix)
            _heatmap(rs, 'median_days', f"{OUT_DIR}/{prefix}_median_heatmap{suffix}.png",
                     f'Median days between stages — end stage signed off in the last {days} days',
                     fmt_days, LogNorm(vmin=0.1, vmax=100), 'median days (log)', data_date,
                     transitions=transitions)
            _heatmap(rs, 'q75_days', f"{OUT_DIR}/{prefix}_q75_heatmap{suffix}.png",
                     f'Upper quartile (75%) days between stages — end stage signed off in the last {days} days',
                     fmt_days, LogNorm(vmin=0.1, vmax=200), '75th percentile days (log)', data_date,
                     transitions=transitions)
        _heatmap(summary, 'frac_under_1h', f"{OUT_DIR}/fast_signoff_heatmap{suffix}.png",
                 'Fraction of transitions signed off within 1 hour (likely bulk DB entry)',
                 lambda v: f"{v:.0%}", plt.Normalize(0, 1), 'fraction < 1 h', data_date,
                 transitions=transitions)
        for cluster in CLUSTERS + ['ALL']:
            plot_quarterly(long_df, cluster, data_date, transitions=transitions, suffix=suffix)
            plot_by_batch(long_df, mod_batches, cluster, data_date, transitions=transitions,
                          suffix=suffix)
    plot_obwp_split(long_df, f"{OUT_DIR}/obwp_split.png", data_date)
    plot_completion_quarterly(long_df, data_date)

    cols = ['transition', 'n', 'median_days', 'q25_days', 'q75_days', 'p90_days', 'frac_under_1h', 'n_negative']
    print("\nAll clusters, all time:")
    print(summary[summary['cluster'] == 'ALL'][cols].to_string(index=False))
    for prefix, days in RECENT_WINDOWS.items():
        rs = recent_summaries[prefix]
        print(f"\nAll clusters, end stage signed off in last {days} days:")
        print(rs[rs['cluster'] == 'ALL'][cols].to_string(index=False))


if __name__ == "__main__":
    main()
