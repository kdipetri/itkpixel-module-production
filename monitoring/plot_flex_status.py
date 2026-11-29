"""Cumulative status of L2 (outer-system) flex production outside Japan: populated, QC-ed, received, assembled."""
import re

import matplotlib.pyplot as plt
import pandas as pd
import pyarrow.parquet as pq

from plot_throughput import _legend_with_counts, _plot_targets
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
# N4 + N5 flexes re-registered in Chile under one batch with no date in its name: use N5's date
BATCH_DATES = {'Dummybatch_N4+N5_Chile': '2026-01-08'}
EXTRA_BATCHES = {'GO0_Pixel_Populated_PCB_GO_OS_20241101'}   # OS batch, counted with production
TO_ASSEMBLE = 9441
ORDERED = 11900   # NCAB + Tecnomec bare flexes ordered
OUT = f'{PLOTS}/flex_status_L2.png'

RECEIVED = {'PCB_RECEPTION_MODULE_SITE', 'COMPLETE'}
FAILED = {'UNHAPPY', 'PCB/GRAVEYARD'}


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


def _batch_date(name):
    if name in BATCH_DATES:
        return pd.Timestamp(BATCH_DATES[name])
    m = re.search(r'_(20\d{6})(?:_\d)?$', str(name))
    return pd.Timestamp(m.group(1)) if m else pd.NaT


def load_flexes():
    cols = ['PCB.serialNumber', 'PCB.type_code', 'PCB.PCB_BOM_VERSION', 'PCB.PCB_DESIGN_VERSION',
            'PCB.PCB_MANUFACTURER', 'PCB.populated_batch_number', 'PCB.stages', 'PCB.hasParent_MODULE']
    f = pq.read_table(f'{DATA}/df_pixel_flex.parquet', columns=cols).to_pandas()
    f['batch'] = f['PCB.populated_batch_number'].fillna('').astype(str).str.strip()
    # L2 production flexes: OS quad PCB, BOM 22 / design 4, NCAB or Tecnomec, from a production populated batch
    f = f[(f['PCB.type_code'] == 'QUAD_PCB') & (f['PCB.PCB_BOM_VERSION'] == '22')
          & (f['PCB.PCB_DESIGN_VERSION'] == '4') & f['PCB.PCB_MANUFACTURER'].isin(MANUFACTURERS)
          & (f['batch'].str.contains('_Production_20') | f['batch'].isin(BATCH_DATES.keys() | EXTRA_BATCHES))
          & ~f['batch'].str.contains('InTransit', case=False)].copy()

    mods = pq.read_table(f'{DATA}/df_pixel_modules.parquet', columns=['MODULE.serialNumber', 'MODULE.cts']).to_pandas()
    mod_cts = pd.to_datetime(mods.set_index('MODULE.serialNumber')['MODULE.cts'], utc=True).dt.tz_localize(None)

    st = f['PCB.stages']
    assembled = f['PCB.hasParent_MODULE'].map(mod_cts)
    assembled = assembled.fillna(st.apply(_first, pred=lambda c: c.startswith('MODULE/')).where(
        f['PCB.hasParent_MODULE'].notna()))
    received = st.apply(_first, pred=lambda c: c in RECEIVED or c.startswith('MODULE/'))
    qced = st.apply(_first, pred=lambda c: c == 'PCB_READY_FOR_MODULE')
    populated = f['batch'].map(_batch_date)
    # a flex that reached a later step has passed the earlier ones: never count it later than that
    received = pd.concat([received, assembled], axis=1).min(axis=1)
    qced = pd.concat([qced, received], axis=1).min(axis=1)
    qc_total = pd.concat([qced, st.apply(_qc_failed)], axis=1).min(axis=1)
    populated = pd.concat([populated, qc_total], axis=1).min(axis=1)
    return pd.DataFrame({'Populated': populated.values, 'QC-ed (total)': qc_total.values,
                         'QC-ed (good)': qced.values,
                         'Received at module site': received.values, 'Assembled into module': assembled.values},
                        index=f['PCB.serialNumber'].values)


def main():
    df = load_flexes()
    data_date = pq.read_schema(f'{DATA}/df_pixel_flex.parquet').metadata.get(b'timestamp', b'').decode()[:10] or None

    # same look as cumulative_pipeline.png: weekly lines, legend with a count column, grey target lines
    fig, ax = plt.subplots(figsize=(8, 5))
    lines = [('Populated', 'C4', '-'), ('QC-ed (total)', 'C3', '-'), ('QC-ed (good)', 'C1', '-'),
             ('Received at module site', 'C2', '-'), ('Assembled into module', 'C0', '-')]
    counts = []
    for col, color, ls in lines:
        t = df[col].dropna()
        weekly = pd.Series(1, index=t).resample('W').sum().cumsum()
        ax.plot(weekly.index, weekly.values, label=col, color=color, linestyle=ls, linewidth=2)
        counts.append(len(t))
        print(f'{col:26s} {len(t):6,d}')
    ax.set_xlabel('Month')
    ax.set_ylabel('# Flexes')
    _legend_with_counts(ax, counts, fontsize=11, loc='upper left')
    ax.tick_params(axis='x', rotation=45)
    _plot_targets(ax, [(ORDERED, 'ordered'), (TO_ASSEMBLE, 'to assemble')])
    ax.text(0.05, 1.02, 'OS Flexes (Technomec-Norbit + NCAB-GO)', transform=ax.transAxes, fontsize=16)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(OUT)
    plt.close(fig)
    print(f'Saved {OUT}')


if __name__ == '__main__':
    main()
