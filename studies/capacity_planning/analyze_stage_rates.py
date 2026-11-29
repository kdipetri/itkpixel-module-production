"""Monthly sign-off rates: number of quad modules entering each stage per month.

Companion to analyze_stage_durations.py. A module is counted once per stage, in the
month of its FIRST entry into that stage (same timestamps as the duration plots), so
only the stage being signed off matters - the previous stage is not required.

PARYLENE_UNMASKING follows the monthly_modules convention: Japan always uses the
FINAL_WARM date (unmasking stopped being recorded from Apr 2026), other clusters fall
back to FINAL_WARM when unmasking is missing.

Stages: INIT, WIREBONDING, INITIAL_WARM, PARYLENE_MASKING, PARYLENE_UNMASKING, and
COMPLETED = first of FINAL_COLD or GRAVEYARD (a module leaving the pipeline either way).
COMPLETED is drawn stacked: FINAL_COLD part + GRAVEYARD part.

Outputs (plots/rates/):
  monthly_<CLUSTER>.png          one cluster, one panel per stage: monthly bars + 3-month mean
  by_stage_<STAGE>.png           one stage, one panel per cluster (same style)
  cluster_heatmap.png            cluster x month counts for each stage
  batch_<CLUSTER>.png            bare-module batch x month counts for each stage
  recent_rates.png               cluster x stage, modules / month over the last 90 days
  recent60_rates.png             same over the last 60 days
  exit_rate_by_cluster[_3mo].png modules leaving the pipeline per month (FINAL COLD, UNHAPPY or
                                 GRAVEYARD, whichever comes first), one line per cluster;
                                 _3mo = trailing 3-month mean
and output/stage_rates_monthly.csv, output/stage_rates_recent[60].csv.
"""
import os

import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
import numpy as np
import pandas as pd

from analyze_stage_durations import (
    BLUE, CLUSTER_COLORS, CLUSTER_MARKERS, CLUSTERS, INK, INK_MUTED, ORANGE, RECENT_WINDOWS, SHORT,
    _cluster_name,
)
from itkprod.clusters import apply_cern_japan_cluster
from itkprod.components import filter_components, load_data
from itkprod.plotting import shorten_batch_name, add_data_timestamp
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

OUT_DIR = f"{OUTPUT}/rates"
UNMASK, FINAL_WARM = 'MODULE/PARYLENE_UNMASKING', 'MODULE/FINAL_WARM'
FINAL_COLD, GRAVEYARD = 'MODULE/FINAL_COLD', 'MODULE/GRAVEYARD'
COMPLETED = 'COMPLETED'
COMPLETED_GY = 'COMPLETED/GRAVEYARD'  # subset of COMPLETED reached via GRAVEYARD
STAGES = ['MODULE/INIT', 'MODULE/WIREBONDING', 'MODULE/INITIAL_WARM', 'MODULE/PARYLENE_MASKING',
          UNMASK, COMPLETED]
LABELS = {**SHORT, COMPLETED: 'COMPLETED', 'MODULE/PARYLENE_MASKING': 'MASK'}


def _first_entry_times(stages):
    out = {}
    for s in stages:
        code, t = s.get('code'), s.get('dateTime')
        if code in STAGES + [FINAL_WARM, FINAL_COLD, GRAVEYARD] and t and (code not in out or t < out[code]):
            out[code] = t
    return out


def build_signoff_table(df, bm_df):
    """Long table: one row per module x stage with the first sign-off timestamp."""
    rows = []
    for (_, mod), st in zip(df.iterrows(), df['MODULE.stages']):
        t = _first_entry_times(st)
        fw = t.get(FINAL_WARM)
        if mod['MODULE.cluster_code'] == 'PIXEL_MODULE_JAPAN':
            t[UNMASK] = fw
        elif UNMASK not in t and fw:
            t[UNMASK] = fw
        fc, gy = t.get(FINAL_COLD), t.get(GRAVEYARD)
        if fc or gy:
            t[COMPLETED] = min(x for x in (fc, gy) if x)
            if t[COMPLETED] == gy:
                t[COMPLETED_GY] = gy
        for stage in STAGES + [COMPLETED_GY]:
            if t.get(stage):
                rows.append((mod['MODULE.serialNumber'], mod['MODULE.cluster_code'], stage, t[stage]))
    out = pd.DataFrame(rows, columns=['serialNumber', 'cluster', 'stage', 'time'])
    out['time'] = pd.to_datetime(out['time'], utc=True)
    out['month'] = out['time'].dt.tz_localize(None).dt.to_period('M')
    return out.merge(module_batches(df, bm_df)[['serialNumber', 'batch', 'batch_cts']],
                     on='serialNumber', how='left')


def module_batches(df, bm_df):
    """One row per module with its cluster and bare-module batch (via BARE_MODULE_0)."""
    bm = bm_df[['BARE_MODULE.serialNumber', 'BARE_MODULE.batch_number', 'BARE_MODULE.cts']].rename(
        columns={'BARE_MODULE.serialNumber': 'bm_sn', 'BARE_MODULE.batch_number': 'batch',
                 'BARE_MODULE.cts': 'batch_cts'})
    mods = df[['MODULE.serialNumber', 'MODULE.cluster_code', 'BARE_MODULE_0.serialNumber']].rename(
        columns={'MODULE.serialNumber': 'serialNumber', 'MODULE.cluster_code': 'cluster',
                 'BARE_MODULE_0.serialNumber': 'bm_sn'})
    return mods.merge(bm, on='bm_sn', how='inner').dropna(subset=['batch'])


def monthly_counts(signoffs, data_date):
    """cluster x stage x month counts, zero-filled over the full month range."""
    last = pd.Period(data_date, 'M')
    months = pd.period_range(signoffs['month'].min(), last, freq='M')
    counts = signoffs.groupby(['cluster', 'stage', 'month']).size()
    total = signoffs.assign(cluster='ALL').groupby(['cluster', 'stage', 'month']).size()
    idx = pd.MultiIndex.from_product([CLUSTERS + ['ALL'], STAGES + [COMPLETED_GY], months],
                                     names=['cluster', 'stage', 'month'])
    return pd.concat([counts, total]).reindex(idx, fill_value=0).rename('n').reset_index()


def _month_ticks(ax, months):
    """Tick every month, label only quarter starts (plus the first month) to avoid overlap."""
    ax.set_xticks(range(len(months)))
    ax.set_xticklabels([
        m.strftime('%b\n%Y') if (m.month == 1 or i == 0) else (m.strftime('%b') if m.month in (4, 7, 10) else '')
        for i, m in enumerate(months)], fontsize=11)


def _is_partial(data_date):
    return pd.Timestamp(data_date).day < 28  # last month still in progress


def _rate_panel(ax, n, months, partial, title, gy=None):
    """Monthly bars (last bar faded if the month is in progress) + 3-month running mean.

    gy: optional graveyard part of n, stacked on top in orange (for COMPLETED).
    """
    x = np.arange(len(months))
    alphas = [1.0] * len(months)
    if partial:
        alphas[-1] = 0.35
    base = n - gy if gy is not None else n
    for xi, (v, a) in enumerate(zip(base.values, alphas)):
        ax.bar(xi, v, width=0.8, color=BLUE, alpha=a, label='FINAL COLD' if gy is not None and xi == 0 else None)
    if gy is not None:
        for xi, (b, v, a) in enumerate(zip(base.values, gy.values, alphas)):
            ax.bar(xi, v, bottom=b, width=0.8, color=ORANGE, alpha=a,
                   label=f'GRAVEYARD (total {int(gy.sum())})' if xi == 0 else None)
    roll = n.rolling(3, min_periods=3).mean()
    if partial:
        roll.iloc[-1] = np.nan
    ax.plot(x, roll.values, color=INK, linewidth=1.5, label='3-month mean')
    ax.set_title(f"{title}   (total {int(n.sum())})", loc='left', fontsize=13, color=INK)
    ax.set_ylabel('modules / month')
    _month_ticks(ax, months)
    ax.tick_params(axis='x', labelbottom=True)


def _rate_grid(series, titles, months, title, path, data_date, sharey, unmask_note=True,
               graveyard=None):
    """graveyard: optional list parallel to series with the GRAVEYARD part (or None) per panel."""
    partial = _is_partial(data_date)
    graveyard = graveyard or [None] * len(series)
    ncols = 4 if len(series) > 6 else 3
    nrows = -(-len(series) // ncols)
    panel_w = max(5, 0.22 * len(months))
    fig, axes = plt.subplots(nrows, ncols, figsize=(panel_w * ncols, 3.8 * nrows),
                             sharex=True, sharey=sharey, squeeze=False)
    for ax in axes.flat[len(series):]:
        ax.axis('off')
    top = max(n.max() for n in series)
    for ax, n, t, gy in zip(axes.flat, series, titles, graveyard):
        _rate_panel(ax, n, months, partial, t, gy)
        # headroom so the legend doesn't sit on the tallest bar
        ax.set_ylim(0, 1.35 * max(top if sharey else n.max(), 1))
        if gy is not None:
            ax.legend(loc='upper left', fontsize=9, frameon=True)
    axes.flat[0].legend(loc='upper left', fontsize=9, frameon=True)
    fig.text(0.01, 1.045, title, ha='left', va='bottom', fontsize=18, color=INK)
    note = "Counted in the month of first entry into the stage.  Line: 3-month running mean."
    if partial:
        note += f"  Faded bar: {pd.Timestamp(data_date):%b %Y} so far (data to {data_date})."
    note += "\nCOMPLETED: first of FINAL COLD or GRAVEYARD sign-off."
    if unmask_note:
        note += "  UNMASK uses FINAL WARM for Japan, and as a fallback when unmasking is not recorded."
    fig.text(0.01, 1.0, note, ha='left', va='bottom', fontsize=11, color=INK_MUTED)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(path)
    plt.close(fig)


def _active_months(sub):
    nonzero = sub.loc[sub['n'] > 0, 'month']
    return pd.period_range(nonzero.min(), sub['month'].max(), freq='M')


def plot_cluster_rates(counts, cluster, data_date, stages=STAGES):
    """One cluster, one panel per stage (shared y so stages compare directly)."""
    sub = counts[counts['cluster'] == cluster]
    if sub['n'].sum() == 0:
        return
    months = _active_months(sub)
    get = lambda st: sub[sub['stage'] == st].set_index('month')['n'].reindex(months, fill_value=0)
    series = [get(st) for st in stages]
    graveyard = [get(COMPLETED_GY) if st == COMPLETED else None for st in stages]
    _rate_grid(series, [LABELS[st] for st in stages], months,
               f"{_cluster_name(cluster)} — modules signing off each stage per month",
               f"{OUT_DIR}/monthly_{cluster}.png", data_date, sharey=True, graveyard=graveyard)


def plot_stage_rates(counts, stage, data_date):
    """One stage, one panel per cluster (own y axis: cluster sizes differ a lot)."""
    sub = counts[(counts['stage'] == stage) & (counts['cluster'] != 'ALL')]
    months = _active_months(sub)
    get = lambda st, c: (counts[(counts['stage'] == st) & (counts['cluster'] == c)]
                         .set_index('month')['n'].reindex(months, fill_value=0))
    # CERN-Japan left out for now: few sign-offs, and 8 panels fit a 4 x 2 grid
    clusters = [c for c in CLUSTERS if c != 'PIXEL_MODULE_CERN_JAPAN']
    series = [get(stage, c) for c in clusters]
    graveyard = [get(COMPLETED_GY, c) for c in clusters] if stage == COMPLETED else None
    _rate_grid(series, [_cluster_name(c) for c in clusters], months,
               f"{LABELS[stage]} — modules signing off per month, by cluster",
               f"{OUT_DIR}/by_stage_{stage.replace('MODULE/', '')}.png", data_date, sharey=False,
               unmask_note=(stage == UNMASK), graveyard=graveyard)


# YlGnBu without its near-white end, so small counts stand out from empty (white) cells
HEATMAP_CMAP = LinearSegmentedColormap.from_list(
    'YlGnBu_trunc', plt.get_cmap('YlGnBu')(np.linspace(0.15, 1, 256)))


def plot_batch_heatmap(signoffs, mod_batches, cluster, data_date, stages=STAGES):
    """Batch x month sign-off counts, one panel per stage. Row labels show signed-off / batch size."""
    sub, mods = signoffs.dropna(subset=['batch']), mod_batches
    if cluster != 'ALL':
        sub, mods = sub[sub['cluster'] == cluster], mods[mods['cluster'] == cluster]
    if mods.empty:
        return
    order = list(mods.groupby('batch')['batch_cts'].min().sort_values().index)
    size = mods.groupby('batch').size()
    months = pd.period_range(sub['month'].min(), pd.Period(data_date, 'M'), freq='M')
    counts = sub[sub['stage'].isin(stages)].groupby(['stage', 'batch', 'month']).size()
    vmax = counts.max()
    panel_w = 0.17 * len(months) + 1.0  # + room for the signed-off / size column
    fig, axes = plt.subplots(1, len(stages), figsize=(panel_w * len(stages) + 3.5, 0.38 * len(order) + 3),
                             sharey=True, squeeze=False, gridspec_kw={'wspace': 0.25})
    for ax, stage in zip(axes[0], stages):
        piv = (counts.get(stage, pd.Series(dtype=int)).unstack('month')
               .reindex(index=order, columns=months).fillna(0).astype(int))
        im = ax.imshow(np.ma.masked_equal(piv.values, 0), cmap=HEATMAP_CMAP, vmin=1, vmax=vmax, aspect='auto')
        ax.set_facecolor('white')
        ax.grid(False)
        ax.set_title(LABELS[stage], loc='left', fontsize=16, color=INK)
        _month_ticks(ax, months)
        # signed-off / batch size, right of each panel
        done = piv.sum(axis=1)
        for i, b in enumerate(order):
            ax.text(len(months) - 0.3, i, f" {done[b]}/{size[b]}", va='center', ha='left',
                    fontsize=10, color=INK_MUTED, clip_on=False)
    axes[0, 0].set_yticks(range(len(order)))
    axes[0, 0].set_yticklabels([shorten_batch_name(b) for b in order], fontsize=12)
    cb = fig.colorbar(im, ax=axes[0].tolist(), fraction=0.015, pad=0.04)
    cb.set_label('modules / month', fontsize=14)
    cb.ax.tick_params(labelsize=12)
    fig.text(0.01, 1.0, f"{_cluster_name(cluster)} — sign-offs per month by bare-module batch",
             ha='left', va='bottom', fontsize=18, color=INK)
    fig.text(0.01, 0.99, "Cell: modules from the batch signing off the stage that month.  "
                         "Grey numbers: signed off / modules from the batch in this cluster.  "
                         "UNMASK uses FINAL WARM for Japan and as a fallback.",
             ha='left', va='top', fontsize=13, color=INK_MUTED)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/batch_{cluster}.png")
    plt.close(fig)


def plot_cluster_heatmap(counts, path, data_date, stages=STAGES):
    sub = counts[counts['cluster'] != 'ALL']
    nonzero = sub.loc[sub['n'] > 0, 'month']
    months = pd.period_range(nonzero.min(), sub['month'].max(), freq='M')
    fig, axes = plt.subplots(len(stages), 1, figsize=(max(12, 0.7 * len(months) + 3), 4.6 * len(stages)),
                             squeeze=False, gridspec_kw={'hspace': 0.45})
    vmax = sub[sub['stage'].isin(stages)]['n'].max()
    for ax, stage in zip(axes[:, 0], stages):
        piv = (sub[sub['stage'] == stage]
               .pivot(index='cluster', columns='month', values='n')
               .reindex(index=CLUSTERS, columns=months, fill_value=0))
        im = ax.imshow(np.ma.masked_equal(piv.values, 0), cmap=HEATMAP_CMAP, vmin=1, vmax=vmax, aspect='auto')
        ax.set_facecolor('white')
        ax.grid(False)
        for i in range(piv.shape[0]):
            for j in range(piv.shape[1]):
                v = piv.iat[i, j]
                if v == 0:
                    continue
                rgba = im.cmap(im.norm(v))
                lum = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2]
                ax.text(j, i, str(v), ha='center', va='center', fontsize=11,
                        color='white' if lum < 0.5 else INK)
        ax.set_yticks(range(len(CLUSTERS)))
        ax.set_yticklabels([_cluster_name(c) for c in CLUSTERS], fontsize=13)
        _month_ticks(ax, months)
        ax.set_title(f"{LABELS[stage]} sign-offs per month", loc='left', fontsize=17, color=INK)
    cb = fig.colorbar(im, ax=axes[:, 0].tolist(), fraction=0.02, pad=0.01)
    cb.set_label('modules / month', fontsize=14)
    cb.ax.tick_params(labelsize=12)
    add_data_timestamp(fig, data_date)
    fig.savefig(path)
    plt.close(fig)


DAYS_PER_MONTH = 365.25 / 12


def recent_rates(signoffs, data_date, days):
    """Modules / month per cluster x stage over the last `days` days (count / days x 30.4).

    Also returns the raw counts and, for COMPLETED, how many came via GRAVEYARD.
    """
    sub = signoffs[signoffs['time'] >= pd.Timestamp(data_date, tz='UTC') - pd.Timedelta(days=days)]
    counts = pd.concat([sub.assign(cluster='ALL'), sub]).groupby(['cluster', 'stage']).size()
    counts = counts.unstack('stage').reindex(index=CLUSTERS + ['ALL'],
                                             columns=STAGES + [COMPLETED_GY]).fillna(0).astype(int)
    gy = counts.pop(COMPLETED_GY)
    return counts / days * DAYS_PER_MONTH, counts, gy


def plot_recent_rates(rates, counts, gy, days, path, data_date):
    """Cluster x stage heatmap of modules / month, in the style of the duration heatmaps."""
    rates = rates[rates.index != 'PIXEL_MODULE_CERN_JAPAN']
    counts, gy = counts.loc[rates.index], gy.loc[rates.index]
    clusters = [c for c in rates.index if c != 'ALL']
    fig, ax = plt.subplots(figsize=(1.75 * len(STAGES) + 3.6, 0.8 * len(rates) + 3.5))
    # colour by the cluster rows only; the all-cluster row is a different scale
    vmax = rates.loc[clusters].values.max()
    shown = rates.values.copy()
    shown[-1] = np.nan
    im = ax.imshow(np.ma.masked_invalid(shown), cmap=HEATMAP_CMAP, vmin=0, vmax=vmax, aspect='auto')
    ax.set_facecolor('#eef3f8')
    ax.grid(False)
    for i, c in enumerate(rates.index):
        for j, st in enumerate(STAGES):
            v, k = rates.iat[i, j], counts.iat[i, j]
            if c == 'ALL':
                color, sub_color = INK, INK
            else:
                rgba = im.cmap(im.norm(v))
                dark = 0.299 * rgba[0] + 0.587 * rgba[1] + 0.114 * rgba[2] < 0.5
                color = sub_color = 'white' if dark else INK
            ax.text(j, i - 0.12, f"{v:.0f}", ha='center', va='center', fontsize=18,
                    fontweight='bold', color=color)
            note = f"n={k}" + (f", {gy[c]} GY" if st == COMPLETED and gy[c] else '')
            ax.text(j, i + 0.3, note, ha='center', va='center', fontsize=12, color=sub_color)
    ax.axhline(len(clusters) - 0.5, color='white', linewidth=4)
    ax.set_xticks(range(len(STAGES)))
    ax.set_xticklabels([LABELS[s] for s in STAGES], fontsize=16)
    ax.set_yticks(range(len(rates)))
    ax.set_yticklabels([_cluster_name(c) for c in rates.index], fontsize=17)
    ax.set_title(f"Modules signing off per month — last {days} days", loc='left',
                 fontsize=20, color=INK, pad=34)
    ax.text(0, 1.015, f"Cell: sign-offs in the window / {days} days × 30.4.  n: sign-offs in the window.  "
                      "COMPLETED = FINAL COLD + GRAVEYARD (GY).  UNMASK uses FINAL WARM for Japan "
                      "and as a fallback.  CERN-Japan omitted.",
            transform=ax.transAxes, ha='left', va='bottom', fontsize=12, color=INK_MUTED)
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.01)
    cb.set_label('modules / month', fontsize=16)
    cb.ax.tick_params(labelsize=14)
    add_data_timestamp(fig, data_date)
    fig.savefig(path)
    plt.close(fig)


EXIT_STAGES = [FINAL_COLD, 'MODULE/UNHAPPY', GRAVEYARD]


def exit_months(df):
    """Per module: cluster, month and stage of its first FINAL_COLD / UNHAPPY / GRAVEYARD entry."""
    rows = []
    for cluster, st in zip(df['MODULE.cluster_code'], df['MODULE.stages']):
        hits = [(s['dateTime'], s['code']) for s in st if s.get('code') in EXIT_STAGES and s.get('dateTime')]
        if hits:
            rows.append((cluster, *min(hits)))
    out = pd.DataFrame(rows, columns=['cluster', 'time', 'stage'])
    out['month'] = pd.to_datetime(out['time'], utc=True).dt.tz_localize(None).dt.to_period('M')
    return out


def plot_exit_rate_by_cluster(exits, data_date, first_month=pd.Period('2025-01', 'M'), rolling=1):
    """One line per cluster (CERN-Japan omitted): modules leaving the pipeline per month.

    rolling > 1 plots a trailing rolling mean over that many months instead of raw counts.
    """
    clusters = [c for c in CLUSTERS if c != 'PIXEL_MODULE_CERN_JAPAN']
    last = pd.Period(data_date, 'M') - (1 if _is_partial(data_date) else 0)
    months = pd.period_range(first_month, last, freq='M')
    n = (exits[exits['cluster'].isin(clusters)].groupby(['month', 'cluster']).size()
         .unstack('cluster').reindex(index=months, columns=clusters).fillna(0).astype(int))

    y = n.rolling(rolling, min_periods=rolling).mean() if rolling > 1 else n

    fig, ax = plt.subplots(figsize=(13, 6.5))
    x = np.arange(len(months))
    ends = []
    for c, color, marker in zip(clusters, CLUSTER_COLORS, CLUSTER_MARKERS):
        ax.plot(x, y[c], color=color, lw=2, marker=marker, ms=7, mec='white', mew=1,
                label=f"{_cluster_name(c)} ({n[c].sum()})")
        ends.append([y[c].iloc[-1], y[c].iloc[-1], _cluster_name(c)])
    top = max(np.nanmax(y.values), 1) * 1.1
    # end labels, nudged apart so they don't overlap
    ends.sort()
    gap = 0.045 * top
    for i in range(1, len(ends)):
        ends[i][1] = max(ends[i][1], ends[i - 1][1] + gap)
    for y, ly, name in ends:
        ax.annotate(name, (x[-1], y), xytext=(x[-1] + 0.45, ly), va='center', fontsize=11, color=INK,
                    arrowprops=dict(arrowstyle='-', color=INK_MUTED, lw=0.6, ls=':'))
    ax.set_xlim(-0.5, len(months) + 1.8)
    ax.set_ylim(0, max(top, ends[-1][1] + gap))
    _month_ticks(ax, months)
    ax.tick_params(axis='y', labelsize=12)
    ax.set_ylabel('Modules per month' + (f' ({rolling}-month mean)' if rolling > 1 else ''),
                  fontsize=14, color=INK)
    ax.set_title('Quad modules completed per month, by cluster'
                 + (f' - trailing {rolling}-month mean' if rolling > 1 else '') + '\n'
                 'first of FINAL COLD, UNHAPPY or GRAVEYARD sign-off', fontsize=16, color=INK)
    ax.legend(loc='upper left', fontsize=11, ncol=2, frameon=False, title='Cluster (total)',
              title_fontsize=11)
    ax.grid(axis='x', visible=False)
    for side in ('top', 'right'):
        ax.spines[side].set_visible(False)
    note = "Each module counted once, in the month of its first exit sign-off."
    if rolling > 1:
        note += f" Each point averages that month and the {rolling - 1} before it."
    if _is_partial(data_date):
        note += f" {pd.Period(data_date, 'M').strftime('%b %Y')} (in progress) not shown."
    fig.text(0.01, 0.01, note, fontsize=9, color=INK_MUTED, ha='left', va='bottom')
    add_data_timestamp(fig, data_date)
    suffix = f'_{rolling}mo' if rolling > 1 else ''
    fig.savefig(f"{OUT_DIR}/exit_rate_by_cluster{suffix}.png")
    plt.close(fig)
    return n


def main():
    module_df, bm_df, flex_df, data_date = load_data()
    module_df, bm_df, flex_df = filter_components(module_df, bm_df, flex_df)
    module_df, bm_df = apply_cern_japan_cluster(module_df, bm_df)
    quad_df = module_df[module_df['MODULE.type_code'].str.contains('QUAD', na=False)]

    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    signoffs = build_signoff_table(quad_df, bm_df)
    mod_batches = module_batches(quad_df, bm_df)
    counts = monthly_counts(signoffs, data_date)
    counts.assign(month=counts['month'].astype(str)).to_csv(f"{OUTPUT}/stage_rates_monthly.csv", index=False)

    for cluster in CLUSTERS + ['ALL']:
        plot_cluster_rates(counts, cluster, data_date)
        plot_batch_heatmap(signoffs, mod_batches, cluster, data_date)
    for stage in STAGES:
        plot_stage_rates(counts, stage, data_date)
    plot_cluster_heatmap(counts, f"{OUT_DIR}/cluster_heatmap.png", data_date)
    for prefix, days in RECENT_WINDOWS.items():
        rates, n, gy = recent_rates(signoffs, data_date, days)
        plot_recent_rates(rates, n, gy, days, f"{OUT_DIR}/{prefix}_rates.png", data_date)
        (rates.round(1).rename(columns=LABELS).add_suffix('_per_month')
         .join(n.rename(columns=LABELS).add_suffix('_n')).join(gy.rename('COMPLETED_graveyard_n'))
         .rename(index=_cluster_name).to_csv(f"{OUTPUT}/stage_rates_{prefix}.csv"))
        print(f"\nModules / month over the last {days} days:")
        print(rates.rename(columns=LABELS).rename(index=_cluster_name).round(0).to_string())

    exits = exit_months(quad_df)
    exit_n = plot_exit_rate_by_cluster(exits, data_date)
    plot_exit_rate_by_cluster(exits, data_date, rolling=3)
    exit_n.rename(columns=_cluster_name).rename_axis('month').to_csv(f"{OUTPUT}/exit_rate_monthly.csv")
    print("\nModules leaving the pipeline per month (FINAL COLD / UNHAPPY / GRAVEYARD):")
    print(exit_n.rename(columns=_cluster_name).tail(12).to_string())

    last3 = counts[counts['month'] >= pd.Period(data_date, 'M') - 3]
    last3 = last3[last3['month'] < pd.Period(data_date, 'M')]
    print("Mean modules / month over the last 3 complete months:")
    print(last3.groupby(['cluster', 'stage'])['n'].mean().unstack('stage')
          .reindex(index=CLUSTERS + ['ALL'], columns=STAGES).round(1)
          .rename(columns=LABELS).to_string())


if __name__ == "__main__":
    main()
