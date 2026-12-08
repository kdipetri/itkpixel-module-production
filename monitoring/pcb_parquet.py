#!/usr/bin/env python3
"""Flex QC data for analysis_pcb.py, built from data/df_pixel_flex.parquet (no PDB / itkdb access).

Produces the same structure preprocess_pcb.py fetched from the ITk PDB:
  grouped_shipments  {site: {'MM-YYYY': [{'pcb_count', 'pcb_ids'}, ...]}}   deliveries to the flex QC sites
  pcb_ready_info     {site: {pcb_id: {...}}}                                per-PCB QC outcome at its QC site

Mapping from the PDB version:
  shipment received at a QC site  -> PCB.locations entry at that institution (dateTime = arrival, shipment id)
  production PCB                  -> has a populated batch (PCB.populated_batch_number) and design version 4 / 5
  stage month                     -> first entry of the stage code in PCB.stages (PCB_READY_FOR_MODULE,
                                     UNHAPPY, PCB/GRAVEYARD), as get_stage_info did
  dedup                           -> each PCB counts once, at the QC site of its last QC-site arrival
  assembled flexes                -> arrivals after the flex's first MODULE/* stage are ignored (the flex then
                                     travels inside its module; the PDB version only counted PCB shipment items)
  assembled into a module         -> first MODULE/* stage (else the parent MODULE.cts); includes flexes later
                                     removed from their module
  final QC outcome                -> final_outcome(): graveyard wins; an UNHAPPY followed by READY / module-site
                                     reception / COMPLETE / MODULE/* is cleared (Ready); else Unhappy; no UNHAPPY:
                                     Ready at the first progress stage
  EDI + GL                        -> 'UK'; the three GL shipments excluded in the PDB version stay excluded

Run directly to write cache/pcb_data.json (same format as preprocess_pcb.py):
  python3 monitoring/pcb_parquet.py [--cutoff 2026-10-06]
"""
import argparse
import io
import json
import os
import re
from collections import defaultdict

import numpy as np
import pandas as pd
import pyarrow.parquet as pq

from itkprod.paths import CACHE, DATA, PLOTS

FLEX_PARQUET = DATA / 'df_pixel_flex.parquet'
CACHE_FILE = CACHE / 'pcb_data.json'
OUTPUT_DIR = os.path.join(PLOTS, 'pcb')

QC_SITES = ['INFN_LECCE', 'SIEGEN', 'OKLAHOMA', 'EDI', 'GL', 'PUC']
SITE_GROUP = {'EDI': 'UK', 'GL': 'UK'}
SITE_ORDER = ['INFN_LECCE', 'SIEGEN', 'OKLAHOMA', 'PUC', 'UK']      # key order of the PDB cache
# plot labels and colours shared by the flex plots (analysis_pcb, plot_flex_status, plot_flex_yield, plot_flex_time)
SITE_LABEL = {'INFN_LECCE': 'INFN Lecce', 'SIEGEN': 'Siegen', 'OKLAHOMA': 'Oklahoma', 'PUC': 'PUC (Chile)', 'UK': 'UK'}
SITE_COLOR = {'INFN_LECCE': '#257de0', 'SIEGEN': '#f47230', 'OKLAHOMA': '#00b894', 'PUC': '#f2a600', 'UK': '#ee7fac'}
OUTCOME_COLOR = {'Ready': '#0aac23', 'Unhappy': '#fbb315', 'Graveyard': '#dc3c3d', 'Not decided yet': '#c2c2c2',
                 'Ready, assembled': '#006c10', 'Ready, not assembled': '#0aac23'}
VENDOR_COLOR = {'Norbit': '#257de0', 'GO': '#f47230', 'HR': '#6a4ce2'}
EXCLUDED_SHIPMENTS = {'6894b7e4b16897606cd863b3', '68405a72d71df4c27766e77a', '6882024fab2d5c9bc1d08fba'}  # GL
PRODUCTION_DESIGN_VERSIONS = {'4', '5'}
BOM_VERSION_MAP = {'10': 'V1.1 L0', '11': 'V1.1 L1', '12': 'V1.1 L2',
                   '20': 'V2 L0', '21': 'V2 L1', '22': 'V2 L2'}
COLS = ['PCB.id', 'PCB.serialNumber', 'PCB.stages', 'PCB.locations', 'PCB.populated_batch_number',
        'PCB.PCB_DESIGN_VERSION', 'PCB.PCB_BOM_VERSION', 'PCB.currentStage_code', 'PCB.currentLocation_code',
        'PCB.currentLocation_name', 'PCB.hasParent_MODULE', 'PCB.flags']
# tests whose failure can stop a flex at reception / population / QC / module-site reception (latest run per type)
QC_TESTS = ['PCB_POPULATION.VISUAL_INSPECTION', 'PCB_RECEPTION.VISUAL_INSPECTION', 'PCB_RECEPTION.LAYER_THICKNESS',
            'PCB_RECEPTION.METROLOGY', 'PCB_RECEPTION.DOWEL_TOLERANCE_CHECK', 'PCB_QC.HV_LV_TEST',
            'PCB_QC.QUICK_TAB_CUTTING_INSPECTION', 'PCB_QC.DOWEL_TOLERANCE_CHECK',
            'PCB_RECEPTION_MODULE_SITE.VISUAL_INSPECTION', 'PCB_RECEPTION_MODULE_SITE.METROLOGY',
            'PCB_RECEPTION_MODULE_SITE.MASS']
TEST_COLS = [f'PCB.{t}.passed' for t in QC_TESTS]
# after an UNHAPPY, any of these means the flex was cleared and moved on
PROGRESS = {'PCB_READY_FOR_MODULE', 'PCB_RECEPTION_MODULE_SITE', 'COMPLETE'}
MODULE_SITE = {'PCB_RECEPTION_MODULE_SITE', 'COMPLETE'}


def final_outcome(seq):
    """(outcome, date) from the time-ordered [(ts, code)] stage list. Graveyard (first PCB/GRAVEYARD) wins; else after
    the last UNHAPPY, a READY / module-site reception / COMPLETE / MODULE/* stage means the flex was cleared (Ready,
    dated then); otherwise Unhappy (dated at the first UNHAPPY after the last READY). No UNHAPPY: Ready at the first
    progress stage (a later step implies QC passed), else (None, None)."""
    prog = lambda c: c in PROGRESS or c.startswith('MODULE/')
    gy = [t for t, c in seq if c == 'PCB/GRAVEYARD']
    if gy:
        return 'Graveyard', gy[0]
    uh = [t for t, c in seq if c == 'UNHAPPY']
    if uh:
        later = [t for t, c in seq if t > uh[-1] and prog(c)]
        if later:
            return 'Ready', later[0]
        rd = [t for t, c in seq if c == 'PCB_READY_FOR_MODULE' and t < uh[-1]]
        return 'Unhappy', min(t for t in uh if not rd or t > rd[-1])
    p = [t for t, c in seq if prog(c)]
    return ('Ready', p[0]) if p else (None, None)
MODULE_PARQUET = DATA / 'df_pixel_modules.parquet'


def _ts(s):
    return pd.Timestamp(s).tz_convert(None) if pd.Timestamp(s).tzinfo else pd.Timestamp(s)


def _str(x):
    return None if x is None or (isinstance(x, float) and pd.isna(x)) else str(x)


def data_timestamp(path=FLEX_PARQUET):
    md = pq.read_schema(path).metadata or {}
    ts = md.get(b'timestamp')
    return ts.decode()[:10] if ts else pd.Timestamp(os.path.getmtime(path), unit='s').strftime('%Y-%m-%d')


# ── batches ──────────────────────────────────────────────────────────────────

def batch_key(name):
    """Short batch key: N10a, GO2, HR1, NA, N4+N5 Chile, Tecnomec 349 (also used in file names)."""
    n = (name or '').strip()
    if not n:
        return 'UNKNOWN'
    m = re.match(r'(GO\d+[a-z]?|N\d+[a-z]?|HR\d+|NA)_', n)
    if m:
        return m.group(1)
    m = re.search(r'Tecnomec_Production_(\d+)', n)
    if m:
        return f'Tecnomec {m.group(1)}'
    if n.startswith('Dummybatch'):
        return 'N4+N5 Chile'
    return n


def batch_family(key):
    if re.match(r'N(\d|A$|4\+)', key):
        return 'Norbit'
    for fam in ('GO', 'HR', 'Tecnomec'):
        if key.startswith(fam):
            return fam
    return 'Other'


def batch_date(name):
    """Population date from the batch name (YYYYMMDD, or DDMMYYYY for NA); the Chile dummy batch uses N5's."""
    n = (name or '').strip()
    if n.startswith('Dummybatch'):
        return pd.Timestamp('2026-01-08')
    m = re.search(r'(20\d{2})(\d{2})(\d{2})$', n)
    if m and int(m.group(2)) <= 12:
        return pd.Timestamp(f'{m.group(1)}-{m.group(2)}-{m.group(3)}')
    m = re.search(r'(\d{2})(\d{2})(20\d{2})$', n)
    if m:
        return pd.Timestamp(f'{m.group(3)}-{m.group(2)}-{m.group(1)}')
    return pd.NaT


def batch_label(key, date):
    fam = batch_family(key)
    if key.startswith('Tecnomec'):
        return f'{key} (bare, in transit to Norbit)'
    when = f", populated {date.strftime('%d %b %Y')}" if pd.notna(date) else ''
    if key == 'NA':
        return f'NA (Norbit, no batch number{when})'
    return f'{key} ({fam}{when})'


def safe(s):
    return re.sub(r'[^A-Za-z0-9_-]', '_', s)


# ── one row per PCB ──────────────────────────────────────────────────────────

def _period(m):
    return pd.Period(pd.to_datetime(m, format='%m-%Y'), 'M') if m else pd.NaT


OUTCOMES = ['Ready', 'Unhappy', 'Graveyard']


def pcb_frame(data, sites=None):
    """One row per PCB at its QC site: site, pid, serial, type, batch / family, monthly Periods (delivered, ready,
    unhappy, graveyard, assembled, decided = month of the final outcome), exact *_ts dates, final QC outcome
    (Ready / Unhappy / Graveyard / Not decided yet), failed_tests, flags."""
    rows = []
    for site in sites or list(data['grouped_shipments']):
        info_site = data['pcb_ready_info'].get(site, {})
        for month, shipments in data['grouped_shipments'][site].items():
            for sh in shipments:
                for pid in sh['pcb_ids']:
                    v = info_site.get(pid)
                    if v is None:
                        continue
                    rows.append(dict(
                        site=site, pid=pid, serial=v['serial_number'], delivered=_period(month), type=v['pcb_type'],
                        batch_raw=v['populated_batch'], ready=_period(v['qc_month'] if v['qc_done'] else None),
                        unhappy=_period(v['unhappy_month'] if v['unhappy_done'] else None),
                        graveyard=_period(v['graveyard_month'] if v['graveyard_done'] else None),
                        assembled=_period(v.get('assembled_month') if v.get('assembled_done') else None),
                        outcome=v.get('outcome'), failed_tests=v.get('failed_tests', []), flags=v.get('flags', []),
                        **{f'{k}_ts': pd.Timestamp(t) for k, t in v.get('dates', {}).items()}))
    df = pd.DataFrame(rows)
    for k in ['delivered', 'ready', 'unhappy', 'graveyard', 'assembled', 'outcome', 'module_site']:
        col = f'{k}_ts'
        if k in df:          # PDB cache: no exact dates, use the first of the month
            month_start = df[k].map(lambda m: m.to_timestamp() if isinstance(m, pd.Period) else pd.NaT)
            df[col] = df[col].fillna(month_start) if col in df else month_start
        elif col not in df:
            df[col] = pd.NaT
    if df['outcome'].isna().all():   # PDB cache: old precedence, graveyard > unhappy > ready
        df['outcome'] = np.select([df['graveyard'].notna(), df['unhappy'].notna(), df['ready'].notna()],
                                  OUTCOMES[::-1], None)
        df['outcome_ts'] = df['graveyard_ts'].fillna(df['unhappy_ts']).fillna(df['ready_ts'])
    df['outcome'] = df['outcome'].fillna('Not decided yet')
    df['decided'] = df['outcome_ts'].dt.to_period('M')
    df['batch'] = df['batch_raw'].map(batch_key)
    df['family'] = df['batch'].map(batch_family)
    df['batch_date'] = df['batch_raw'].map(batch_date)
    return df


def build_pcb_data(path=FLEX_PARQUET, cutoff=None):
    """{'timestamp', 'grouped_shipments', 'pcb_ready_info'} from the flex parquet. cutoff (date) ignores
    location and stage records after it, to compare with an older PDB extraction."""
    cut = pd.Timestamp(cutoff) + pd.Timedelta(days=1) if cutoff else None
    have = set(pq.read_schema(path).names)
    tcols = [c for c in TEST_COLS if c in have]
    df = pd.read_parquet(path, columns=COLS + tcols)
    TESTS_PRESENT = [t for t, c in zip(QC_TESTS, TEST_COLS) if c in tcols]
    df = df[df['PCB.populated_batch_number'].notna()
            & df['PCB.PCB_DESIGN_VERSION'].astype(str).isin(PRODUCTION_DESIGN_VERSIONS)]
    # parent module creation time: assembly date for flexes with a parent but no MODULE/* stage of their own
    parents = set(df['PCB.hasParent_MODULE'].dropna())
    mods = pd.read_parquet(MODULE_PARQUET, columns=['MODULE.serialNumber', 'MODULE.cts'])
    mods = mods[mods['MODULE.serialNumber'].isin(parents)]
    parent_cts = {sn: _ts(t) for sn, t in zip(mods['MODULE.serialNumber'], mods['MODULE.cts']) if t}

    arrivals, info = [], {}            # arrivals: (time, shipment, site, pcb_id)
    for r in df.itertuples(index=False):
        pid = r[0]
        # once in a module the flex travels with it (the shipment item is the module, not the PCB)
        built = min((_ts(st['dateTime']) for st in (r[2] if r[2] is not None else [])
                     if st['code'].startswith('MODULE/') and st.get('dateTime')), default=None)
        for loc in (r[3] if r[3] is not None else []):
            inst = loc.get('institution')
            if inst not in QC_SITES or loc.get('shipment') in EXCLUDED_SHIPMENTS or not loc.get('dateTime'):
                continue
            t = _ts(loc['dateTime'])
            if (cut is not None and t >= cut) or (built is not None and t >= built):
                continue
            arrivals.append((t, loc.get('shipment') or f'{inst}-{t.date()}', SITE_GROUP.get(inst, inst), pid))
        seq = sorted((_ts(st['dateTime']), st['code']) for st in (r[2] if r[2] is not None else [])
                     if st.get('dateTime') and (cut is None or _ts(st['dateTime']) < cut))
        outcome, odate = final_outcome(seq)
        msite = next((t for t, c in seq if c in MODULE_SITE or c.startswith('MODULE/')), None)
        failed = [t for t, v in zip(TESTS_PRESENT, r[len(COLS):]) if v is False or v == False]  # noqa: E712
        flags = sorted({f.get('code') if isinstance(f, dict) else f for f in (r[11] if r[11] is not None else [])} - {None, ''})
        stages = {}
        for st in (r[2] if r[2] is not None else []):
            t = _ts(st['dateTime']) if st.get('dateTime') else None
            if t is None or (cut is not None and t >= cut):
                continue
            stages.setdefault(st['code'], t)          # first occurrence, as get_stage_info (next(...))
        month = {k: stages[k].strftime('%m-%Y') if k in stages else None
                 for k in ('PCB_READY_FOR_MODULE', 'UNHAPPY', 'PCB/GRAVEYARD')}
        # assembled = ever in a module: first MODULE/* stage, else the parent module's creation
        asm = built if built is not None else parent_cts.get(r[10]) if _str(r[10]) else None
        if asm is not None and cut is not None and asm >= cut:
            asm = None
        dv, bom = _str(r[5]), _str(r[6])
        info[pid] = {
            'serial_number': r[1],
            'qc_done': month['PCB_READY_FOR_MODULE'] is not None, 'qc_month': month['PCB_READY_FOR_MODULE'],
            'unhappy_done': month['UNHAPPY'] is not None, 'unhappy_month': month['UNHAPPY'],
            'graveyard_done': month['PCB/GRAVEYARD'] is not None, 'graveyard_month': month['PCB/GRAVEYARD'],
            'populated_batch': r[4], 'design_version': dv,
            'pcb_type': {'4': 'OS', '5': 'IS'}.get(dv, 'UNKNOWN'),
            'bom_version': bom, 'bom_version_label': BOM_VERSION_MAP.get(bom, bom),
            'current_location_code': _str(r[8]), 'current_location_name': _str(r[9]),
            'current_stage_code': _str(r[7]),
            'assembled_done': asm is not None, 'assembled_month': asm.strftime('%m-%Y') if asm is not None else None,
            # exact dates (ISO), for the daily cumulative plots
            'dates': {**{k: stages[c].isoformat() for k, c in [('ready', 'PCB_READY_FOR_MODULE'), ('unhappy', 'UNHAPPY'),
                                                                  ('graveyard', 'PCB/GRAVEYARD')] if c in stages},
                      **({'assembled': asm.isoformat()} if asm is not None else {}),
                      **({'outcome': odate.isoformat()} if odate is not None else {}),
                      **({'module_site': msite.isoformat()} if msite is not None else {})},
            # final QC outcome (final_outcome), failed QC tests (latest run of each), PCB flags
            'outcome': outcome, 'failed_tests': failed, 'flags': flags,
        }

    # each PCB at its last QC-site arrival; grouped by shipment within the arrival month
    last = {}
    for a in sorted(arrivals):
        last[a[3]] = a
    groups = {s: defaultdict(lambda: defaultdict(list)) for s in SITE_ORDER}
    for t, ship, site, pid in sorted(last.values()):
        groups[site][t.strftime('%m-%Y')][ship].append(pid)
    grouped = {s: {m: [{'pcb_count': len(ids), 'pcb_ids': ids} for ids in ships.values()]
                   for m, ships in months.items()} for s, months in groups.items()}
    ready = {s: {} for s in SITE_ORDER}
    for t, ship, site, pid in last.values():
        info[pid]['dates']['delivered'] = t.isoformat()
        ready[site][pid] = info[pid]
    ts = cutoff or data_timestamp(path)
    return {'timestamp': str(ts)[:10], 'grouped_shipments': grouped, 'pcb_ready_info': ready}


def write_summaries(data, out_dir=OUTPUT_DIR):
    """02_pcb_ready_summary.txt (per-PCB QC outcome per site), as preprocess_pcb.py wrote it."""
    os.makedirs(out_dir, exist_ok=True)
    buf = io.StringIO()
    print(f"Data extracted on: {data['timestamp']}\n", file=buf)
    print('=== PCB Ready Summary ===', file=buf)
    for site, info in data['pcb_ready_info'].items():
        print(f"\n--- {site} ---", file=buf)
        print(f"Total PCBs: {len(info)}, Signed off: {sum(v['qc_done'] for v in info.values())}", file=buf)
        print('-' * 94, file=buf)
        print(f"{'Serial':<14} {'Batch':<40} {'PCB_READY':<12} {'UNHAPPY':<12} {'GRAVEYARD':<12}", file=buf)
        print('-' * 94, file=buf)
        for v in info.values():
            uh = v['unhappy_month'] if v['unhappy_done'] else 'NA'
            gy = v['graveyard_month'] if v['graveyard_done'] else 'NA'
            qc = v['qc_month'] if v['qc_done'] else 'NA' if gy != 'NA' else 'not yet'
            print(f"{str(v['serial_number']):<14} {str(v['populated_batch']):<40} {qc:<12} {uh:<12} {gy:<12}",
                  file=buf)
    with open(os.path.join(out_dir, '02_pcb_ready_summary.txt'), 'w') as f:
        f.write(buf.getvalue())


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--cutoff', help='ignore records after this date (YYYY-MM-DD)')
    ap.add_argument('--out', default=str(CACHE_FILE), help='JSON to write')
    args = ap.parse_args()
    data = build_pcb_data(cutoff=args.cutoff)
    os.makedirs(os.path.dirname(args.out), exist_ok=True)
    with open(args.out, 'w') as f:
        json.dump(data, f)
    for s in SITE_ORDER:
        n = sum(sh['pcb_count'] for g in data['grouped_shipments'][s].values() for sh in g)
        print(f"  {s:11s} {n:5d} PCBs delivered, {sum(v['qc_done'] for v in data['pcb_ready_info'][s].values()):5d} ready")
    print(f'Wrote {args.out}')
