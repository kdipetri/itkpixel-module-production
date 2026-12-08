"""Flex time to completion (website Flexes page, All QC Sites → Time to Completion tab), from the flex parquet via
pcb_parquet.pcb_frame (one row per production flex at its last QC-site arrival; bare Tecnomec batches left out).

Times per flex
  QC          delivered to the QC site → QC decision (first sign-off of the final outcome: Ready / Unhappy / Graveyard)
  shipping    Ready → received at a module site (PCB_RECEPTION_MODULE_SITE / COMPLETE / first MODULE stage)
  at site     received at the module site → assembled into a module

Outputs (web/plots/pcb/):
  08_time_qc_km.png          Kaplan-Meier: share of flexes not yet decided vs. days since delivery, per QC site
  08_time_legs.png           median days per leg and QC site (flexes delivered since LEGS_SINCE)
  08_time_within.png         % decided within WITHIN days of delivery, per delivery quarter and QC site
  08_time_open_age.png       flexes at the QC sites not decided yet, by days since delivery
"""
import os

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from pcb_parquet import OUTPUT_DIR, SITE_COLOR, SITE_LABEL, SITE_ORDER, build_pcb_data, data_timestamp, pcb_frame
from itkprod.plotting import add_data_timestamp

plt.rcParams.update({'font.size': 11, 'axes.titlesize': 13, 'axes.labelsize': 11, 'savefig.dpi': 300,
                     'savefig.bbox': 'tight'})
plt.style.use('seaborn-v0_8-whitegrid')

DECIDED = ['Ready', 'Unhappy', 'Graveyard']
LEGS_SINCE = pd.Timestamp('2026-01-01')
WITHIN = 60          # days
MIN_N = 10
LEGS = [('QC (delivered → decision)', '#6a4ce2'), ('Shipping (Ready → module site)', '#c2c2c2'),
        ('At module site (received → assembled)', '#0aac23')]
AGE_BINS = [(0, 30, '< 30 d'), (30, 60, '30–60 d'), (60, 90, '60–90 d'), (90, 180, '90–180 d'), (180, 10_000, '> 180 d')]
AGE_COLORS = ['#dcebfb', '#a9cdf4', '#5f9ee8', '#2a6fc4', '#123f78']   # one hue, light = young → dark = old


def load():
    p = pcb_frame(build_pcb_data())
    p = p[(p['family'] != 'Tecnomec') & p['delivered_ts'].notna()].copy()
    decided = p['outcome'].isin(DECIDED)
    p['t_qc'] = ((p['outcome_ts'] - p['delivered_ts']).dt.total_seconds() / 86400).where(decided).clip(lower=0)
    ready = p['outcome'] == 'Ready'
    p['t_ship'] = ((p['module_site_ts'] - p['ready_ts']).dt.total_seconds() / 86400).where(ready).clip(lower=0)
    p['t_site'] = ((p['assembled_ts'] - p['module_site_ts']).dt.total_seconds() / 86400).where(ready).clip(lower=0)
    return p


def save(fig, name, date):
    add_data_timestamp(fig, date)
    fig.savefig(os.path.join(OUTPUT_DIR, name))
    plt.close(fig)


def km(durations, observed):
    """Kaplan-Meier survival S(t) (share not yet decided) at each event time."""
    d = pd.DataFrame({'t': durations, 'e': observed}).sort_values('t')
    at_risk = len(d)
    t_out, s_out, s = [0.0], [1.0], 1.0
    for t, g in d.groupby('t', sort=True):
        events = g['e'].sum()
        if events:
            s *= 1 - events / at_risk
            t_out.append(t)
            s_out.append(s)
        at_risk -= len(g)
    return np.array(t_out), np.array(s_out)


def plot_km(p, now, date):
    fig, ax = plt.subplots(figsize=(8, 5))
    for site in SITE_ORDER:
        d = p[p['site'] == site]
        if len(d) < MIN_N:
            continue
        obs = d['t_qc'].notna()
        dur = d['t_qc'].where(obs, (now - d['delivered_ts']).dt.total_seconds() / 86400)
        t, s = km(dur.values, obs.values)
        med = t[np.argmax(s <= 0.5)] if (s <= 0.5).any() else np.nan
        ax.step(t, 100 * s, where='post', color=SITE_COLOR[site], linewidth=2,
                label=f'{SITE_LABEL[site]}: median {med:.0f} d ({len(d):,} flexes, {(~obs).sum():,} open)')
    ax.axhline(50, color='#888888', linewidth=0.8, linestyle=':')
    ax.set_xlim(0, 365)
    ax.set_ylim(0, 100)
    ax.set_xlabel('Days since delivery to the QC site')
    ax.set_ylabel('% of flexes without a QC decision')
    ax.set_title('Time from delivery to QC decision (Kaplan-Meier, open flexes censored today)', loc='left',
                 fontsize=12)
    ax.legend(loc='upper right', fontsize=9, frameon=True)
    save(fig, '08_time_qc_km.png', date)


def plot_legs(p, date):
    d = p[p['delivered_ts'] >= LEGS_SINCE]
    sites = [s for s in SITE_ORDER if (d['site'] == s).sum() >= MIN_N]
    rows = [(SITE_LABEL[s], d[d['site'] == s]) for s in sites] + [('All QC sites', d)]
    fig, ax = plt.subplots(figsize=(8, 0.55 * len(rows) + 2))
    y = np.arange(len(rows))[::-1]
    for (name, g), yy in zip(rows, y):
        left = 0
        for (leg, color), col in zip(LEGS, ['t_qc', 't_ship', 't_site']):
            v = g[col].dropna()
            if len(v) < MIN_N:
                continue
            m = v.median()
            ax.barh(yy, m, left=left, color=color, height=0.65, edgecolor='white', linewidth=1.5,
                    label=leg if yy == y[0] else None)
            if m >= 8:
                ax.text(left + m / 2, yy, f'{m:.0f}', ha='center', va='center', fontsize=9,
                        color='white' if color != '#c2c2c2' else '#191919')
            left += m
        ax.text(left + 2, yy, f'{left:.0f} d', va='center', fontsize=9, color='#666666')
    ax.set_yticks(y)
    ax.set_yticklabels([r[0] for r in rows])
    ax.set_xlabel('Median days per leg (each leg: flexes that completed it)')
    ax.set_xlim(0, ax.get_xlim()[1] * 1.1)
    ax.grid(axis='y', visible=False)
    ax.set_title(f'Where the time goes: flexes delivered since {LEGS_SINCE:%b %Y}', loc='left', pad=24)
    ax.legend(ncol=3, loc='lower left', bbox_to_anchor=(0, 1.0), frameon=False, fontsize=8.5, borderaxespad=0.2)
    save(fig, '08_time_legs.png', date)


def plot_within(p, now, date):
    """Lines: % decided within WITHIN days, per delivery quarter and QC site (deliveries come in a few large
    shipments, so months are too noisy). Only flexes delivered >= WITHIN days ago; points need >= MIN_N flexes, and
    the line breaks at quarters without enough deliveries."""
    d = p[p['delivered_ts'] <= now - pd.Timedelta(days=WITHIN)].copy()
    d['q'] = d['delivered_ts'].dt.to_period('Q')
    quarters = pd.period_range(max(d['q'].min(), pd.Period('2025Q1', 'Q')), d['q'].max(), freq='Q')
    d = d[d['q'].isin(quarters)]
    d['ok'] = d['t_qc'] <= WITHIN
    sites = [s for s in SITE_ORDER if (d['site'] == s).any()]
    fig, ax = plt.subplots(figsize=(8, 5))
    x = np.arange(len(quarters))
    for site in sites:
        g = d[d['site'] == site].groupby('q')['ok'].agg(['size', 'mean']).reindex(quarters)
        v = (100 * g['mean']).where(g['size'] >= MIN_N)
        ax.plot(x, v.values, color=SITE_COLOR[site], linewidth=2, marker='o', markersize=7,
                markeredgecolor='white', markeredgewidth=1.5, label=SITE_LABEL[site])
    ax.set_xticks(x)
    ax.set_xticklabels([f'{q.year} Q{q.quarter}' for q in quarters])
    ax.set_ylim(-3, 103)
    ax.set_ylabel(f'% decided within {WITHIN} days')
    ax.set_xlabel('Quarter delivered to the QC site')
    ax.set_title(f'Flexes with a QC decision within {WITHIN} days of delivery\n(delivered ≥ {WITHIN} days ago; '
                 f'points with ≥ {MIN_N} flexes)', loc='left', fontsize=12, pad=24)
    ax.legend(ncol=len(sites), loc='lower left', bbox_to_anchor=(0, 1.0), frameon=False, fontsize=9,
              borderaxespad=0.2)
    save(fig, '08_time_within.png', date)


def plot_open_age(p, now, date):
    d = p[~p['outcome'].isin(DECIDED)].copy()
    d['age'] = (now - d['delivered_ts']).dt.total_seconds() / 86400
    sites = [s for s in SITE_ORDER if (d['site'] == s).any()]
    fig, ax = plt.subplots(figsize=(8, 0.55 * len(sites) + 2))
    y = np.arange(len(sites))[::-1]
    for site, yy in zip(sites, y):
        g = d[d['site'] == site]
        left = 0
        for (lo, hi, lab), color in zip(AGE_BINS, AGE_COLORS):
            n = ((g['age'] >= lo) & (g['age'] < hi)).sum()
            ax.barh(yy, n, left=left, color=color, height=0.65, edgecolor='white', linewidth=1.5,
                    label=lab if yy == y[0] else None)
            if n >= 0.04 * len(d):
                ax.text(left + n / 2, yy, f'{n:,}', ha='center', va='center', fontsize=9,
                        color='white' if color in AGE_COLORS[2:] else '#191919')
            left += n
        ax.text(left + len(d) * 0.01, yy, f'{left:,}', va='center', fontsize=9, color='#666666')
    ax.set_yticks(y)
    ax.set_yticklabels([SITE_LABEL[s] for s in sites])
    ax.set_xlabel('Flexes at the QC site without a QC decision')
    ax.set_xlim(0, ax.get_xlim()[1] * 1.08)
    ax.grid(axis='y', visible=False)
    ax.set_title(f'Open QC backlog by days since delivery ({len(d):,} flexes)', loc='left', pad=24)
    ax.legend(ncol=5, loc='lower left', bbox_to_anchor=(0, 1.0), frameon=False, fontsize=9, borderaxespad=0.2)
    save(fig, '08_time_open_age.png', date)


def main():
    p = load()
    date = data_timestamp()
    now = pd.Timestamp(date)
    os.makedirs(OUTPUT_DIR, exist_ok=True)
    plot_km(p, now, date)
    plot_legs(p, date)
    plot_within(p, now, date)
    plot_open_age(p, now, date)
    print(f'Median days delivered → decision {p["t_qc"].median():.0f}, Ready → module site {p["t_ship"].median():.0f}, '
          f'module site → assembled {p["t_site"].median():.0f}; plots in {OUTPUT_DIR}/08_*.png')


if __name__ == '__main__':
    main()
