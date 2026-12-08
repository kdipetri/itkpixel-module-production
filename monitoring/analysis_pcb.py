#!/usr/bin/env python3
"""
Generates all flex QC plots, tables, and printouts into web/plots/pcb/ (the website's Flexes page), and fills
the Batch Status grid of web/index.html between <!-- PCB-BATCH-GRID-START/END -->.

By default the input is built from data/df_pixel_flex.parquet (pcb_parquet.build_pcb_data; `make data`
refreshes it), so no PDB access is needed. --pdb-cache reads cache/pcb_data.json written by preprocess_pcb.py
(ITk PDB via itkdb) instead, e.g. to cross-check.

Outputs (file names are what web/index.html links):
  01_delivery_{os_plus_is,os_only,is_only}_{bar,cumul}.png   PCBs delivered to the QC sites, per month / cumulative
  02_qc_ready_{os_plus_is,os_only,is_only}_{bar,cumul}.png   PCBs reaching PCB_READY_FOR_MODULE
  03_{monthly,cumulative}_qc_{all,os,is,norbit,go}_<SITE>.png QC outcomes per site (ready / unhappy / graveyard)
  04_backlog_{os_plus_is,os_only,is_only,norbit,go}_<SITE>.png PCBs delivered but without a QC decision
  05_batch_<KEY>_status.png / _table.csv                      per populated batch: status per QC site
  01_/02_ CSV tables, 02_batch_summary_*.csv, 02_pcb_ready_summary.txt, 06_v11_bom_check.txt
QC outcome per PCB: graveyard if it has a PCB/GRAVEYARD sign-off, else unhappy if UNHAPPY, else ready if
PCB_READY_FOR_MODULE (dated by that sign-off's month); the 02_qc_ready plots count every READY sign-off.
Months before START are folded into the first month of the cumulative plots and left out of the monthly ones.
"""

import io
import json
import os
import re
import sys
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.dates
import matplotlib.patheffects as pe
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from itkprod.paths import CACHE, INDEX_HTML, PLOTS
from pcb_parquet import (OUTCOME_COLOR, SITE_COLOR, SITE_LABEL, SITE_ORDER, VENDOR_COLOR, batch_date, batch_family,
                         batch_key, batch_label, pcb_frame, safe)

CACHE_FILE = os.path.join(CACHE, 'pcb_data.json')
OUTPUT_DIR = os.path.join(PLOTS, 'pcb')   # website: web/plots/pcb/
os.makedirs(OUTPUT_DIR, exist_ok=True)
START = pd.Period('2025-01', 'M')

# ── style ────────────────────────────────────────────────────────────────────
INK, INK2, GRID, AXIS = '#191919', '#666666', '#e7e7e7', '#c2c2c2'
ASSEMBLED = 'Assembled into modules'
HALO = [pe.withStroke(linewidth=3, foreground='white')]
LINE_STYLE = {'Delivered': dict(color=INK, linewidth=1, linestyle=':', marker='o', markersize=5),
              ASSEMBLED: dict(color='#6a4ce2', linewidth=1.8, linestyle='--', marker='D', markersize=4)}
plt.rcParams.update({
    'font.size': 12, 'axes.titlesize': 14, 'axes.labelsize': 12, 'legend.fontsize': 11,
    'xtick.labelsize': 10, 'ytick.labelsize': 11, 'axes.edgecolor': AXIS, 'axes.labelcolor': INK2,
    'xtick.color': INK2, 'ytick.color': INK2, 'axes.titlecolor': INK, 'axes.spines.top': False,
    'axes.spines.right': False, 'axes.grid': True, 'axes.grid.axis': 'y', 'grid.color': GRID,
    'grid.linewidth': 0.8, 'axes.axisbelow': True, 'legend.frameon': False, 'savefig.dpi': 150,
    'savefig.bbox': 'tight', 'figure.facecolor': 'white',
})


def out(name):
    return os.path.join(OUTPUT_DIR, name)


# ── load input ────────────────────────────────────────────────────────────────

if '--pdb-cache' in sys.argv:
    if not os.path.exists(CACHE_FILE):
        raise SystemExit(f"Cache not found: {CACHE_FILE}\n"
                         "Run preprocess_pcb.py first to fetch data from the ITk PDB.")
    print(f"Loading PDB cache from {CACHE_FILE}...")
    with open(CACHE_FILE) as f:
        cache = json.load(f)
else:
    from pcb_parquet import FLEX_PARQUET, build_pcb_data, write_summaries
    print(f"Building flex QC data from {FLEX_PARQUET}...")
    cache = build_pcb_data()
    write_summaries(cache)

timestamp = cache["timestamp"]
grouped_shipments = cache["grouped_shipments"]
pcb_ready_info = cache["pcb_ready_info"]
print(f"  data extracted on: {timestamp}")
sites = [s for s in SITE_ORDER if s in grouped_shipments] + [s for s in grouped_shipments if s not in SITE_ORDER]
for i, s in enumerate(sites):
    SITE_LABEL.setdefault(s, s)
    SITE_COLOR.setdefault(s, plt.cm.tab10(i))
END = pd.Period(timestamp[:7], 'M')
MONTHS = pd.period_range(START, END, freq='M')


# ── one row per PCB (pcb_parquet.pcb_frame) ─────────────────────────────────

pcbs = pcb_frame(cache, sites)
print(f"  {len(pcbs)} PCBs at {len(sites)} QC sites, {pcbs['assembled'].notna().sum()} assembled into modules")
if '--pdb-cache' in sys.argv:
    print("  (the PDB cache has no assembly dates, failed tests or final outcomes: older rules apply)")

SELECTIONS = {   # label: (row mask, title text)
    'all': (lambda d: d, 'OS + IS'), 'os': (lambda d: d[d['type'] == 'OS'], 'OS'),
    'is': (lambda d: d[d['type'] == 'IS'], 'IS'),
}


def per_month(periods, cumulative=False):
    """Counts per month of MONTHS; for cumulative, everything before START counts in the first month."""
    p = pd.Series(periods).dropna()
    if cumulative:
        p = p.where(p >= START, START)
    c = p.value_counts().reindex(MONTHS, fill_value=0).to_numpy()
    return np.cumsum(c) if cumulative else c


# ── drawing helpers ──────────────────────────────────────────────────────────

def month_axis(ax):
    x = np.arange(len(MONTHS))
    step = 1 if len(MONTHS) <= 24 else 2
    ax.set_xticks(x[::step])
    ax.set_xticklabels([m.strftime("%b\n%Y") if (m.month == 1 or i == 0) else m.strftime("%b")
                        for i, m in enumerate(MONTHS)][::step])
    ax.set_xlim(-0.6, len(MONTHS) - 0.4)
    ax.tick_params(axis='x', length=0)


def stamp(fig):
    fig.text(0.99, 0.005, f"Data: {timestamp}", ha='right', va='bottom', fontsize=9, color=INK2)


def finish(fig, path):
    stamp(fig)
    fig.savefig(path)
    plt.close(fig)


def stacked_bar(ax, series, colors, labels=None, lines=()):
    """series: {name: monthly counts}. Segment values only where the segment is tall enough; totals on top.
    lines: (name, monthly counts) pairs drawn as lines with markers on the same axis (LINE_STYLE)."""
    x = np.arange(len(MONTHS))
    bottom = np.zeros(len(MONTHS))
    total = sum(series.values()) if series else bottom
    ymax = max([total.max(), 1] + [v.max() for _, v in lines])
    for name, vals in series.items():
        ax.bar(x, vals, 0.75, bottom=bottom, color=colors[name], edgecolor='white', linewidth=1,
               label=(labels or {}).get(name, name))
        for i, (v, b) in enumerate(zip(vals, bottom)):
            if v >= 0.07 * ymax:
                ax.text(x[i], b + v / 2, f'{int(v)}', ha='center', va='center', fontsize=8, color='white')
        bottom = bottom + vals
    for i, t in enumerate(total):
        if t > 0:
            ax.text(x[i], t + 0.01 * ymax, f'{int(t)}', ha='center', va='bottom', fontsize=8.5, color=INK)
    for name, vals in lines:
        ax.plot(x, vals, label=name, **LINE_STYLE[name])
    ax.set_ylim(0, ymax * 1.12)
    month_axis(ax)
    handles, labs = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], labs[::-1], loc='upper left')


def cumulative_stack(ax, series, colors, labels=None, lines=()):
    """Stacked areas of cumulative counts; the final value of each layer labelled at the right edge.
    lines: (name, cumulative counts) pairs drawn on top, final value labelled at the line's end."""
    x = np.arange(len(MONTHS))
    names = list(series)
    vals = [series[n] for n in names]
    ax.stackplot(x, vals, colors=[colors[n] for n in names], edgecolor='white', linewidth=1,
                 labels=[(labels or {}).get(n, n) for n in names])
    tops = np.cumsum([v[-1] for v in vals])
    total = tops[-1] if len(tops) else 0
    prev = 0
    for n, v, t in zip(names, vals, tops):
        if v[-1] >= 0.04 * max(total, 1):
            ax.text(x[-1] + 0.5, (prev + t) / 2, f'{(labels or {}).get(n, n)} {int(v[-1])}', ha='left',
                    va='center', fontsize=9, color=INK)
        prev = t
    if total:
        ax.text(x[-1], total * 1.015, f'Total {int(total)}', ha='right', va='bottom', fontsize=10,
                color=INK, fontweight='bold')
    for name, vals in lines:
        ax.plot(x, vals, label=name, **LINE_STYLE[name])
        ax.annotate(f'{name.split(" into")[0]} {int(vals[-1])}', (x[-1], vals[-1]), xytext=(-6, 6),
                    textcoords='offset points', ha='right', va='bottom', fontsize=9.5,
                    color=LINE_STYLE[name]['color'], fontweight='bold', path_effects=HALO)
    ax.set_ylim(0, max([total, 1] + [v.max() for _, v in lines]) * 1.1)
    month_axis(ax)
    handles, labs = ax.get_legend_handles_labels()
    ax.legend(handles[::-1], labs[::-1], loc='upper left')


def site_plots(d, when, title, cum_title, ylabel, stem, cum_ylabel):
    """Monthly stacked bars + cumulative stack by site for the dated column `when`."""
    monthly = {s: per_month(d.loc[d['site'] == s, when]) for s in sites}
    fig, ax = plt.subplots(figsize=(11, 5.5))
    stacked_bar(ax, monthly, SITE_COLOR, SITE_LABEL)
    ax.set_title(title)
    ax.set_ylabel(ylabel)
    finish(fig, out(f'{stem}_bar.png'))
    cum = {s: per_month(d.loc[d['site'] == s, when], cumulative=True) for s in sites}
    fig, ax = plt.subplots(figsize=(11, 5.5))
    cumulative_stack(ax, cum, SITE_COLOR, SITE_LABEL)
    ax.set_title(cum_title)
    ax.set_ylabel(cum_ylabel)
    finish(fig, out(f'{stem}_cumul.png'))


def month_table(d, when, by_type):
    """Month x (site, type) table of counts, plus a Total row, as the old CSVs."""
    idx = [m.strftime('%m-%Y') for m in MONTHS]
    cols = {}
    types = ['OS', 'IS'] if by_type else [None]
    for site in sites + ['Total']:
        ds = d if site == 'Total' else d[d['site'] == site]
        for t in types:
            cols[(site, t or '')] = per_month(ds.loc[ds['type'] == t, when] if t else ds[when])
        if by_type:
            cols[(site, 'Total')] = cols[(site, 'OS')] + cols[(site, 'IS')]
    df = pd.DataFrame(cols, index=pd.Index(idx, name='Month'))
    df.loc['Total'] = df.sum()
    return df


# ── 01 deliveries, 02 ready for module ───────────────────────────────────────

print("Generating delivery and QC-ready plots...")
for stem_type, d, what in [('os_plus_is', pcbs, 'OS + IS'), ('os_only', pcbs[pcbs['type'] == 'OS'], 'OS'),
                           ('is_only', pcbs[pcbs['type'] == 'IS'], 'IS')]:
    site_plots(d, 'delivered', f'Production {what} PCBs delivered to the flex QC sites',
               f'Cumulative production {what} PCBs delivered to the flex QC sites', 'PCBs / month',
               f'01_delivery_{stem_type}', 'PCBs delivered')
    site_plots(d, 'ready', f'{what} PCBs signed off ready for module',
               f'Cumulative {what} PCBs signed off ready for module', 'PCBs / month',
               f'02_qc_ready_{stem_type}', 'PCBs ready for module')
month_table(pcbs, 'delivered', True).to_csv(out('01_delivery_table_combined.csv'))
month_table(pcbs[pcbs['type'] == 'OS'], 'delivered', False).to_csv(out('01_delivery_table_os.csv'))
month_table(pcbs[pcbs['type'] == 'IS'], 'delivered', False).to_csv(out('01_delivery_table_is.csv'))
month_table(pcbs, 'ready', True).to_csv(out('02_qc_table_combined.csv'))
month_table(pcbs[pcbs['type'] == 'OS'], 'ready', False).to_csv(out('02_qc_table_os.csv'))
month_table(pcbs[pcbs['type'] == 'IS'], 'ready', False).to_csv(out('02_qc_table_is.csv'))


# ── batch summary tables ─────────────────────────────────────────────────────

def batch_table(d, with_types):
    rows = []
    for batch, db in sorted(d.groupby('batch'), key=lambda kv: kv[0]):
        for site, ds in list(db.groupby('site')) + [('Total', db)]:
            n = len(ds)
            c = ds['outcome'].value_counts()
            r = {'Batch': batch, 'Site': site, 'Total': n}
            if with_types:
                r.update({'OS': int((ds['type'] == 'OS').sum()), 'IS': int((ds['type'] == 'IS').sum())})
            r['Ready'] = int(c.get('Ready', 0))
            if with_types:
                r.update({'Ready OS': int(((ds['outcome'] == 'Ready') & (ds['type'] == 'OS')).sum()),
                          'Ready IS': int(((ds['outcome'] == 'Ready') & (ds['type'] == 'IS')).sum())})
            for k, lab in [('Unhappy', 'unhappy'), ('Graveyard', 'graveyard'), ('Not decided yet', 'yet')]:
                r[f'Not ready ({lab})'] = int(c.get(k, 0))
            r['Assembled'] = int(ds['assembled'].notna().sum())
            for k in ['ready', 'unhappy', 'graveyard', 'yet']:
                num = r['Ready'] if k == 'ready' else r[f'Not ready ({k})']
                r[f'% {"ready" if k == "ready" else f"not ready ({k})"}'] = f'{100 * num / n:.0f}%' if n else 'N/A'
            rows.append(r)
    return pd.DataFrame(rows).set_index(['Batch', 'Site'])


batch_table(pcbs, True).to_csv(out('02_batch_summary_all.csv'))
batch_table(pcbs[pcbs['type'] == 'OS'], False).to_csv(out('02_batch_summary_os.csv'))
batch_table(pcbs[pcbs['type'] == 'IS'], False).to_csv(out('02_batch_summary_is.csv'))


# ── 03 QC outcomes per site, 04 backlog ──────────────────────────────────────

print("Generating per-site QC outcome and backlog plots...")
for pattern in ('03_*_qc_*.png', '04_backlog_*.png'):     # sites without IS / old Norbit-GO rows: no stale files
    for f in Path(OUTPUT_DIR).glob(pattern):
        f.unlink()
OUTCOMES = ['Ready', 'Unhappy', 'Graveyard']
BACKLOG_STEM = {'all': 'os_plus_is', 'os': 'os_only', 'is': 'is_only'}
for label, (sel, what) in SELECTIONS.items():
    d_sel = sel(pcbs)
    for site in sites:
        d = d_sel[d_sel['site'] == site]
        if d.empty:          # e.g. IS flexes: Oklahoma only
            continue
        name = SITE_LABEL[site]
        monthly = {o: per_month(d.loc[d['outcome'] == o, 'decided']) for o in OUTCOMES}
        fig, ax = plt.subplots(figsize=(11, 5))
        stacked_bar(ax, monthly, OUTCOME_COLOR, lines=[('Delivered', per_month(d['delivered']))])
        ax.set_title(f'{name}: QC decisions per month ({what})')
        ax.set_ylabel('PCBs / month')
        finish(fig, out(f'03_monthly_qc_{label}_{safe(site)}.png'))

        cum = {o: per_month(d.loc[d['outcome'] == o, 'decided'], cumulative=True) for o in OUTCOMES}
        delivered = per_month(d['delivered'], cumulative=True)
        decided = sum(cum.values())
        # Ready split as on the Batch Status plots: a ready flex moves to 'Ready, assembled' when it is assembled
        ready_asm = np.minimum(per_month(d.loc[d['outcome'] == 'Ready', 'assembled'], cumulative=True), cum['Ready'])
        stack = {'Ready, assembled': ready_asm, 'Ready, not assembled': cum['Ready'] - ready_asm,
                 'Unhappy': cum['Unhappy'], 'Graveyard': cum['Graveyard']}
        x = np.arange(len(MONTHS))
        fig, ax = plt.subplots(figsize=(11, 5))
        cumulative_stack(ax, stack, OUTCOME_COLOR)
        ax.fill_between(x, decided, delivered, color=OUTCOME_COLOR['Not decided yet'], alpha=0.45,
                        linewidth=0, label='Backlog (no decision yet)')
        ax.plot(x, delivered, color=INK, linewidth=2, label='Delivered')
        for t in ax.texts:
            if t.get_text().startswith('Total'):
                t.remove()
        ax.text(x[-1], delivered[-1] * 1.015, f'Delivered {int(delivered[-1])}', ha='right', va='bottom',
                fontsize=10, color=INK, fontweight='bold')
        ax.set_ylim(0, max(delivered.max(), 1) * 1.12)
        handles, labs = ax.get_legend_handles_labels()
        order = ['Delivered', 'Backlog (no decision yet)', 'Graveyard', 'Unhappy', 'Ready, not assembled',
                 'Ready, assembled']
        ax.legend([handles[labs.index(o)] for o in order], order, loc='upper left')
        ax.set_title(f'{name}: cumulative QC decisions ({what})')
        ax.set_ylabel('PCBs')
        finish(fig, out(f'03_cumulative_qc_{label}_{safe(site)}.png'))

        backlog = np.maximum(delivered - decided, 0)
        fig, ax = plt.subplots(figsize=(11, 4))
        ax.plot(x, backlog, color=SITE_COLOR[site], linewidth=2, marker='o', markersize=4)
        ax.fill_between(x, 0, backlog, color=SITE_COLOR[site], alpha=0.12, linewidth=0)
        if backlog.max() > 0:
            i_max = int(np.argmax(backlog))
            ax.annotate(f'peak {int(backlog[i_max])}', (x[i_max], backlog[i_max]), xytext=(0, 6),
                        textcoords='offset points', ha='center', fontsize=9, color=INK2)
        ax.annotate(f'now {int(backlog[-1])}', (x[-1], backlog[-1]), xytext=(4, 6), textcoords='offset points',
                    ha='right', fontsize=10, color=INK, fontweight='bold')
        ax.set_ylim(0, max(backlog.max(), 1) * 1.2)
        month_axis(ax)
        ax.set_title(f'{name}: PCBs delivered without a QC decision ({what})')
        ax.set_ylabel('PCBs')
        finish(fig, out(f'04_backlog_{BACKLOG_STEM[label]}_{safe(site)}.png'))


# per site, by vendor (Norbit incl. NA and the Chile N4+N5 batch, GO, HR): decisions, yield, backlog
VENDORS = ['Norbit', 'GO', 'HR']
for site in sites:
    d = pcbs[(pcbs['site'] == site) & pcbs['family'].isin(VENDORS)]
    name = SITE_LABEL[site]
    vend = [v for v in VENDORS if (d['family'] == v).any()]
    lab = {}
    for v in vend:
        dv = d[d['family'] == v]
        dec = int(dv['decided'].notna().sum())
        yld = f', yield {100 * (dv["outcome"] == "Ready").sum() / dec:.0f}%' if dec else ''
        lab[v] = f'{v} ({len(dv)} delivered{yld})'
    monthly = {v: per_month(d.loc[d['family'] == v, 'decided']) for v in vend}
    fig, ax = plt.subplots(figsize=(11, 5))
    stacked_bar(ax, monthly, VENDOR_COLOR, lab, lines=[('Delivered', per_month(d['delivered']))])
    ax.set_title(f'{name}: QC decisions per month, by flex vendor')
    ax.set_ylabel('PCBs / month')
    finish(fig, out(f'03_monthly_qc_vendor_{safe(site)}.png'))

    cum = {v: per_month(d.loc[d['family'] == v, 'decided'], cumulative=True) for v in vend}
    fig, ax = plt.subplots(figsize=(11, 5))
    cumulative_stack(ax, cum, VENDOR_COLOR, {v: v for v in vend})
    handles, labs = ax.get_legend_handles_labels()
    ax.legend(handles, [lab[v] for v in labs], loc='upper left')
    ax.set_title(f'{name}: cumulative QC decisions, by flex vendor')
    ax.set_ylabel('PCBs decided')
    finish(fig, out(f'03_cumulative_qc_vendor_{safe(site)}.png'))

    x = np.arange(len(MONTHS))
    fig, ax = plt.subplots(figsize=(11, 4))
    top = 1
    for v in vend:
        dv = d[d['family'] == v]
        bl = np.maximum(per_month(dv['delivered'], cumulative=True) - per_month(dv['decided'], cumulative=True), 0)
        top = max(top, bl.max())
        ax.plot(x, bl, color=VENDOR_COLOR[v], linewidth=2, marker='o', markersize=4, label=f'{v} (now {int(bl[-1])})')
    ax.set_ylim(0, top * 1.2)
    month_axis(ax)
    ax.legend(loc='upper left')
    ax.set_title(f'{name}: PCBs delivered without a QC decision, by flex vendor')
    ax.set_ylabel('PCBs')
    finish(fig, out(f'04_backlog_vendor_{safe(site)}.png'))


# ── 05 batch status ──────────────────────────────────────────────────────────

print("Generating batch status plots and tables...")
for f in Path(OUTPUT_DIR).glob('05_batch_*'):
    f.unlink()
STATUS = ['Ready, assembled', 'Ready, not assembled', 'Not decided yet', 'Unhappy', 'Graveyard']
pcbs['status'] = np.where(pcbs['outcome'] != 'Ready', pcbs['outcome'],
                          np.where(pcbs['assembled'].notna(), 'Ready, assembled', 'Ready, not assembled'))
# bare Tecnomec PCBs in transit to Norbit are not populated batches: left off the Batch Status page
batches = (pcbs[pcbs['family'] != 'Tecnomec'].groupby('batch')
           .agg(raw=('batch_raw', 'first'), n=('pid', 'size')).reset_index())
batches['date'] = batches['raw'].map(batch_date)
batches = batches.sort_values(['date', 'batch'], ascending=[False, True], na_position='last')
grid = []
for b in batches.itertuples():
    d = pcbs[pcbs['batch'] == b.batch]
    tab = (d.groupby(['site', 'status']).size().unstack(fill_value=0)
           .reindex(columns=STATUS, fill_value=0))
    tab = tab.reindex([s for s in sites if s in tab.index])
    tab['Total'] = tab[STATUS].sum(axis=1)
    tab['Ready'] = tab['Ready, assembled'] + tab['Ready, not assembled']
    tab['Assembled (any status)'] = d.groupby('site')['assembled'].count().reindex(tab.index, fill_value=0)
    decided = tab['Total'] - tab['Not decided yet']
    tab['% decided'] = (100 * decided / tab['Total']).round(0)
    tab['QC yield %'] = (100 * tab['Ready'] / decided.where(decided > 0)).round(0)
    tab.to_csv(out(f'05_batch_{safe(b.batch)}_table.csv'))

    fig, ax = plt.subplots(figsize=(11, 0.7 * len(tab) + 2.2))
    y = np.arange(len(tab))[::-1]
    left = np.zeros(len(tab))
    tmax = max(tab['Total'].max(), 1)
    for s in STATUS:
        v = tab[s].to_numpy()
        ax.barh(y, v, 0.6, left=left, color=OUTCOME_COLOR[s], edgecolor='white', linewidth=1, label=s)
        for yi, vi, li in zip(y, v, left):
            if vi >= 0.06 * tmax:
                ax.text(li + vi / 2, yi, f'{int(vi)}', ha='center', va='center', fontsize=9,
                        color=INK if s == 'Not decided yet' else 'white')
        left += v
    for yi, (site, r) in zip(y, tab.iterrows()):
        yld = '' if pd.isna(r['QC yield %']) else f", yield {r['QC yield %']:.0f}%"
        ax.text(r['Total'] + 0.01 * tmax, yi,
                f"{int(r['Total'])}  ({r['% decided']:.0f}% decided{yld}, {int(r['Assembled (any status)'])} assembled)",
                ha='left', va='center', fontsize=9.5, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels([SITE_LABEL[s] for s in tab.index])
    ax.set_xlim(0, tmax * 1.75)
    ax.grid(axis='y', visible=False)
    ax.grid(axis='x', visible=True)
    ax.set_xlabel('PCBs')
    ax.set_title(f'Batch {batch_label(b.batch, b.date)}: {int(b.n)} PCBs')
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.16), ncol=len(STATUS), fontsize=10,
              handlelength=1.2, columnspacing=1.2)
    finish(fig, out(f'05_batch_{safe(b.batch)}_status.png'))
    tot_dec = int(decided.sum())
    yld = f', yield {100 * tab["Ready"].sum() / tot_dec:.0f}%' if tot_dec else ''
    grid.append(f'        <div class="grid-item"><div class="label">{batch_label(b.batch, b.date)}: {int(b.n)} PCBs, '
                f'{100 * tot_dec / b.n:.0f}% decided{yld}, {int(d["assembled"].notna().sum())} assembled</div>'
                f'<img src="plots/pcb/05_batch_{safe(b.batch)}_status.png" alt="Batch {b.batch}"></div>')

if INDEX_HTML.exists():
    html = INDEX_HTML.read_text()
    pat = re.compile(r'<!-- PCB-BATCH-GRID-START -->.*?<!-- PCB-BATCH-GRID-END -->', re.S)
    if pat.search(html):
        html = pat.sub(lambda _: '<!-- PCB-BATCH-GRID-START -->\n' + '\n'.join(grid)
                       + '\n        <!-- PCB-BATCH-GRID-END -->', html)
        INDEX_HTML.write_text(html)
        print(f"  {len(grid)} batches written to the Batch Status grid of {INDEX_HTML}")
    else:
        print(f"  no PCB-BATCH-GRID markers in {INDEX_HTML}; grid not updated")


# ── 06 V1.1 BOM check ────────────────────────────────────────────────────────

print("Generating V1.1 BOM check...")
v11_bom_versions = {'10', '11', '12'}
buf = io.StringIO()
print(f"Data extracted on: {timestamp}\n", file=buf)
print("PCBs with V1.1 BOM version:", file=buf)
print("-" * 140, file=buf)
found_any = False
for flex_qc_site, info in pcb_ready_info.items():
    site_v11 = [(v['serial_number'], v['bom_version_label'], batch_key(v['populated_batch']), v['qc_done'],
                 v['qc_month'], v['current_location_code'], v['current_stage_code'])
                for v in info.values() if v.get('bom_version') in v11_bom_versions]
    if site_v11:
        found_any = True
        print(f"\n{flex_qc_site}: {len(site_v11)} V1.1 BOM PCBs", file=buf)
        print(f"  {'Serial':<16} {'BOM':<10} {'Batch':<12} {'QC done':<10} {'QC month':<10} {'Location':<20} {'Stage'}",
              file=buf)
        for serial, bom, batch, qc_done, qc_month, loc, stage in sorted(site_v11):
            qc_str = qc_month if qc_done else 'not yet'
            print(f"  {str(serial):<16} {str(bom):<10} {batch:<12} {str(qc_done):<10} "
                  f"{qc_str:<10} {loc or 'N/A':<20} {stage or 'N/A'}", file=buf)
if not found_any:
    print("None found — all PCBs in the final selection have V2 BOM.", file=buf)
with open(out('06_v11_bom_check.txt'), 'w') as f:
    f.write(buf.getvalue())

print(f"\nDone. All outputs written to: {OUTPUT_DIR}")
