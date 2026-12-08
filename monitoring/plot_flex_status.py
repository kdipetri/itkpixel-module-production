"""Number of Flexes (website Flexes page, first tab): flex production steps vs. time, in the style of the quad
'Number of Modules' plots (cumulative_pipeline / monthly_modules).

Steps per flex: Populated (batch date) / Delivered to QC site / QC-ed (total) / QC-ed (good) /
Received at module site / Assembled into module. A flex that reached a later step counts as having passed the
earlier ones by then (populated <= QC-ed total <= QC-ed good <= received <= assembled).

Flexes
  OS (L2): QUAD_PCB, BOM 22 / design 4, NCAB or Tecnomec, production populated batches (+ GO0, the Chile N4+N5
           dummy batch); HR / Yamashita (Japan) batches are left out
  IS (L1): design 5 / BOM 21 (the Norbit 'NA' batch, all at Oklahoma)
QC site and delivery date come from pcb_parquet (last QC-site arrival).

Outputs (web/plots/):
  flex_status_L2.png, flex_status_L1.png, flex_status_all.png       cumulative, with ordered / to-assemble targets
  flex_status_{L2,L1,all}_monthly.png                               per month (grouped histogram)
  pcb/flex_status_all_<SITE>.png, pcb/flex_status_all_<SITE>_monthly.png    per QC site
"""
import re

import matplotlib.pyplot as plt
import pandas as pd
import pyarrow.parquet as pq

from plot_throughput import _legend_with_counts, _plot_targets
from pcb_parquet import SITE_LABEL, SITE_ORDER, batch_date, build_pcb_data
from itkprod.plotting import add_data_timestamp
from itkprod.paths import DATA, PLOTS

plt.rcParams.update({
    "font.size": 14,
    "axes.titlesize": 16,
    "axes.labelsize": 16,
    "legend.fontsize": 14,
    "xtick.labelsize": 14,
    "ytick.labelsize": 14,
    "savefig.dpi": 300,
    "savefig.bbox": "tight",
})
plt.style.use("seaborn-v0_8-whitegrid")

MANUFACTURERS = {'NCAB', 'Tecnomec'}
EXTRA_BATCHES = {'GO0_Pixel_Populated_PCB_GO_OS_20241101', 'Dummybatch_N4+N5_Chile'}   # counted with production
# Targets from the user: OS = NCAB + Tecnomec bare order (2026-11-19), IS (2026-12-07); 'all' = the sums
TARGETS = {'OS': {'ordered': 11900, 'to assemble': 9441}, 'IS': {'ordered': 500, 'to assemble': 370}}
RECEIVED = {'PCB_RECEPTION_MODULE_SITE', 'COMPLETE'}
FAILED = {'UNHAPPY', 'PCB/GRAVEYARD'}
STEPS = [('Populated', 'C4'), ('Delivered to QC site', 'C5'), ('QC-ed (total)', 'C3'), ('QC-ed (good)', 'C1'),
         ('Received at module site', 'C2'), ('Assembled into module', 'C0')]
# cumulative plots: no Populated line (user, 2026-12-07); Delivered takes its purple
CUMULATIVE_STEPS = [('Delivered to QC site', 'C4')] + [x for x in STEPS if x[0] not in ('Populated', 'Delivered to QC site')]
# monthly plots (user, 2026-12-08): delivered / QC-ed total / QC-ed good / received at module site, same colours
MONTHLY_STEPS = [x for x in CUMULATIVE_STEPS if x[0] != 'Assembled into module']
VIEWS = [('L2', ['OS'], 'OS Flexes (Technomec-Norbit + NCAB-GO)'), ('L1', ['IS'], 'IS Flexes (NCAB-Norbit)'),
         ('all', ['OS', 'IS'], 'All Flexes (OS + IS)')]


def _first(stages, pred):
    t = [x['dateTime'] for x in stages if pred(x['code'])]
    return pd.Timestamp(min(t)).tz_localize(None) if t else pd.NaT


def _qc_failed(stages):
    """First UNHAPPY / PCB/GRAVEYARD after the flex entered PCB_QC, if it was not READY_FOR_MODULE before that."""
    in_qc = False
    for x in sorted(stages, key=lambda x: x['dateTime']):
        if x['code'] == 'PCB_READY_FOR_MODULE':
            return pd.NaT
        in_qc |= x['code'] == 'PCB_QC'
        if in_qc and x['code'] in FAILED:
            return pd.Timestamp(x['dateTime']).tz_localize(None)
    return pd.NaT


def load_flexes():
    cols = ['PCB.id', 'PCB.serialNumber', 'PCB.type_code', 'PCB.PCB_BOM_VERSION', 'PCB.PCB_DESIGN_VERSION',
            'PCB.PCB_MANUFACTURER', 'PCB.populated_batch_number', 'PCB.stages', 'PCB.hasParent_MODULE']
    f = pq.read_table(f'{DATA}/df_pixel_flex.parquet', columns=cols).to_pandas()
    f['batch'] = f['PCB.populated_batch_number'].fillna('').astype(str).str.strip()
    production = f['batch'].str.contains('_Production_') | f['batch'].isin(EXTRA_BATCHES)
    os_ = ((f['PCB.type_code'] == 'QUAD_PCB') & (f['PCB.PCB_BOM_VERSION'] == '22') & (f['PCB.PCB_DESIGN_VERSION'] == '4')
           & f['PCB.PCB_MANUFACTURER'].isin(MANUFACTURERS))
    is_ = (f['PCB.PCB_DESIGN_VERSION'] == '5') & (f['PCB.PCB_BOM_VERSION'] == '21')
    f = f[(os_ | is_) & production & ~f['batch'].str.contains('InTransit', case=False)].copy()
    f['type'] = (os_[f.index]).map({True: 'OS', False: 'IS'})

    mods = pq.read_table(f'{DATA}/df_pixel_modules.parquet', columns=['MODULE.serialNumber', 'MODULE.cts']).to_pandas()
    mod_cts = pd.to_datetime(mods.set_index('MODULE.serialNumber')['MODULE.cts'], utc=True).dt.tz_localize(None)

    # QC site and delivery date: last QC-site arrival (pcb_parquet)
    data = build_pcb_data()
    site = {pid: (s, v['dates'].get('delivered')) for s, i in data['pcb_ready_info'].items() for pid, v in i.items()}
    f['qc_site'] = f['PCB.id'].map(lambda p: site.get(p, (None, None))[0])
    delivered = pd.to_datetime(f['PCB.id'].map(lambda p: site.get(p, (None, None))[1]), format='ISO8601')

    st = f['PCB.stages']
    assembled = f['PCB.hasParent_MODULE'].map(mod_cts)
    assembled = assembled.fillna(st.apply(_first, pred=lambda c: c.startswith('MODULE/')).where(
        f['PCB.hasParent_MODULE'].notna()))
    received = st.apply(_first, pred=lambda c: c in RECEIVED or c.startswith('MODULE/'))
    qced = st.apply(_first, pred=lambda c: c == 'PCB_READY_FOR_MODULE')
    populated = f['batch'].map(batch_date)
    # a flex that reached a later step has passed the earlier ones: never count it later than that
    received = pd.concat([received, assembled], axis=1).min(axis=1)
    qced = pd.concat([qced, received], axis=1).min(axis=1)
    qc_total = pd.concat([qced, st.apply(_qc_failed)], axis=1).min(axis=1)
    populated = pd.concat([populated, delivered, qc_total], axis=1).min(axis=1)
    return pd.DataFrame({'type': f['type'].values, 'qc_site': f['qc_site'].values,
                         'Populated': populated.values, 'Delivered to QC site': delivered.values,
                         'QC-ed (total)': qc_total.values, 'QC-ed (good)': qced.values,
                         'Received at module site': received.values, 'Assembled into module': assembled.values},
                        index=f['PCB.serialNumber'].values)


def plot_cumulative(df, label, path, data_date, targets=None):
    """Same look as cumulative_pipeline.png: weekly lines on one axis, legend with a count column, grey targets."""
    fig, ax = plt.subplots(figsize=(8, 5))
    first = min(df[c].min() for c, _ in CUMULATIVE_STEPS if df[c].notna().any())
    weeks = pd.date_range(first.normalize() - pd.Timedelta(days=7), pd.Timestamp(data_date) + pd.Timedelta(days=6),
                          freq='W')
    counts = []
    for col, color in CUMULATIVE_STEPS:
        t = df[col].dropna()
        if t.empty:
            continue
        # one weekly axis for all steps: a batch delivered in one shipment is a step from 0, not a lone point
        weekly = pd.Series(1, index=t).resample('W').sum().reindex(weeks, fill_value=0).cumsum()
        ax.plot(weekly.index, weekly.values, label=col, color=color, linewidth=2)
        counts.append(len(t))
    ax.set_xlabel('Month')
    ax.set_ylabel('# Flexes')
    _legend_with_counts(ax, counts, fontsize=11, loc='upper left')
    ax.tick_params(axis='x', rotation=45)
    if targets:
        _plot_targets(ax, targets)
    ax.text(0.05, 1.02, label, transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(path)
    plt.close(fig)


def plot_monthly(df, label, path, data_date):
    """Same look as monthly_modules.png: grouped histogram per month, legend with a count column."""
    steps = [(c, col) for c, col in MONTHLY_STEPS if df[c].notna().any()]
    norm = [df[c].dropna().dt.month + 12 * (df[c].dropna().dt.year - 2024) for c, _ in steps]
    lo, hi = min(n.min() for n in norm), max(n.max() for n in norm)
    lo = max(lo, 13)   # from Jan 2025
    bins = [f'{(m - 1) % 12 + 1:2}/{2024 + (m - 1) // 12}' for m in range(lo, hi + 1)]
    fig = plt.figure(figsize=(8, 5))
    plt.hist([n[n >= lo] for n in norm], bins=len(bins), range=(lo, hi + 1), histtype='bar',
             label=[c for c, _ in steps], color=[col for _, col in steps], stacked=False)
    plt.xticks(ticks=range(lo, hi + 1), labels=bins, rotation=45)
    _legend_with_counts(plt.gca(), [len(n) for n in norm], columnspacing=-2.0, fontsize=11)
    plt.xlabel('Month')
    plt.ylabel('# Flexes / Month')
    fig.tight_layout()
    plt.text(0.05, 1.02, label, transform=plt.gca().transAxes, fontsize=16)
    add_data_timestamp(fig, data_date)
    plt.savefig(path)
    plt.close(fig)


def main():
    df = load_flexes()
    data_date = pq.read_schema(f'{DATA}/df_pixel_flex.parquet').metadata.get(b'timestamp', b'').decode()[:10] or None
    for key, types, label in VIEWS:
        d = df[df['type'].isin(types)]
        targets = [(sum(TARGETS[t][k] for t in types), k) for k in ('ordered', 'to assemble')]
        plot_cumulative(d, label, f'{PLOTS}/flex_status_{key}.png', data_date, targets)
        plot_monthly(d, label, f'{PLOTS}/flex_status_{key}_monthly.png', data_date)
        print(f'{label}: ' + ', '.join(f'{c} {d[c].notna().sum():,}' for c, _ in STEPS))
    for site in SITE_ORDER:
        d = df[df['qc_site'] == site]
        if d.empty:
            continue
        label = f'{SITE_LABEL.get(site, site)} — Flexes QC-ed here'
        plot_cumulative(d, label, f'{PLOTS}/pcb/flex_status_all_{site}.png', data_date)
        plot_monthly(d, label, f'{PLOTS}/pcb/flex_status_all_{site}_monthly.png', data_date)
    print(f'Saved {PLOTS}/flex_status_*.png and {PLOTS}/pcb/flex_status_all_<SITE>*.png')


if __name__ == '__main__':
    main()
