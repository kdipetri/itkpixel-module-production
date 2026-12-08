"""Optimize how upcoming quad bare-module (BM) batches are split between clusters.

Inputs
  Production-plan sheet (SHEET_ID), downloaded as CSV on every run and cached in metadata/sheet_cache/:
    'BM (quads) by batches'  past / upcoming distributions per batch, plus the REQUIRED row
    'Cluster Capacity'       claimed monthly ASSEMBLY capacity per cluster
  Parquets (data.load_data): where each BM is, when it arrived, and whether it is assembled;
    module creation dates (MODULE.cts) give each cluster's demonstrated assembly rate.

Model (thick quads)
  stock now   unassembled, usable BMs whose current location is in the cluster
  lag         per (vendor, cluster): median BM arrival at the cluster - the batch's date in the sheet
              (the sheet date is the vendor ship / CERN arrival date, so the lag is the time to reach the site)
  pending     sheet allocation - BMs of that batch already at the cluster, expected at sheet date + lag
              (overdue: LATE_DAYS from today; > STALE_DAYS overdue: taken as a sheet/DB mismatch and ignored)
  transit     HPK / IZM batches are first logged at CERN_TRANSIT. Unassembled BMs still there count as CERN
              stock up to the batch's CERN allocation (arrival = transit date); the rest of the batch's transit
              pool is expected at the clusters at transit date + the measured CERN_TRANSIT -> site leg
  rate        'demonstrated' = max(better of the last two full quarters, best 30 days in the last 6 months),
              or 'claimed' from the Cluster Capacity tab
  pace        BMs still to build (thick REQUIRED - BMs assembled) spread evenly to --end, capped at the rate:
              what the cluster has to assemble per day to finish on time. PACE_PM overrides this for
              clusters with their own target rate (CERN: own modules first, then the Japan-assembled ones;
              USA: ~80/month, starting after the holidays once thin batch 23 is done, PACE_FROM);
              the pace stops once the BMs still to build are used up
  A day-by-day projection to --horizon assembles min(pace, stock). behind = share of the on-pace
  assembly in the horizon that is missed for lack of BMs.

Optimization (scipy MILP): leximin on behind - make the worst-off cluster as well off as possible,
  then the next, ... (each within --tol); then the smallest change to the sheet's tentative split.
  No cluster gets more than its thick REQUIRED - already allocated. Advafab allocations are whole gel packs of
  --pack BMs, plus one pack with the batch's remainder to a single cluster; HPK batches go in whole boxes, with
  the sizes from the sheet note ('N boxes (...)') or --boxes. --at-cern dates a batch already at CERN from
  its CERN arrival + the measured CERN_TRANSIT -> site leg instead of the sheet date + lag.

Outputs
  plots/bm_distribution/bm_shipping_lag.png                lag per cluster and vendor
  plots/bm_distribution/bm_stock_projection_<rate>.png     BM stock per cluster: none / sheet / optimized
  output/bm_distribution_summary.csv, output/bm_shipping_lags.csv, output/bm_shipping_lag_medians.csv
Run: python3 optimize_bm_distribution.py [--batches Advafab:24 Advafab:25] [--rate demonstrated|claimed]
         [--horizon 2027-01-31] [--end 2027-07-31] [--pack 9] [--tol 0.01] [--offline]
"""
import argparse
import re
import urllib.request
from pathlib import Path

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import lil_matrix

from itkprod.clusters import apply_cern_japan_cluster
from itkprod.components import (
    filter_components,
    load_data,
    THIN_QUAD_SENSOR_TYPE,
    THIN_QUAD_MODULE_TYPE,
)
from itkprod.clusters import institution_lookup
from itkprod.io import load_json
from itkprod.plotting import add_data_timestamp
from itkprod.paths import METADATA, study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

SHEET_ID = '1Dxv-c7Q5BHpNqP0bKUkgQa0at1Y9v-lfa0lowZeaupQ'
SHEET_TABS = {'batches': 1634764756, 'capacity': 979345059}
CACHE_DIR = Path(f'{METADATA}/sheet_cache')
PLOT_DIR = Path(f'{OUTPUT}/bm_distribution')
OUT_DIR = OUTPUT

# Sheet column -> cluster code
SHEET_CLUSTERS = {
    'Japan': 'PIXEL_MODULE_JAPAN', 'Japan/CERN': 'PIXEL_MODULE_CERN_JAPAN', 'CERN': 'PIXEL_MODULE_CERN',
    'France': 'PIXEL_MODULE_FRANCE', 'Germany': 'PIXEL_MODULE_GERMANY_BMBF', 'UK': 'PIXEL_MODULE_UK',
    'Italy': 'PIXEL_MODULE_ITALY', 'US': 'PIXEL_MODULE_USA', 'MPP': 'PIXEL_MODULE_GERMANY_MPI',
}
# Cluster Capacity tab row label -> cluster code (ASSEMBLY block)
CAPACITY_ROWS = {
    'CERN': 'PIXEL_MODULE_CERN', 'France': 'PIXEL_MODULE_FRANCE', 'Germany (OB)': 'PIXEL_MODULE_GERMANY_BMBF',
    'UK': 'PIXEL_MODULE_UK', 'Italy (Quads)': 'PIXEL_MODULE_ITALY', 'US': 'PIXEL_MODULE_USA',
    'MPP': 'PIXEL_MODULE_GERMANY_MPI', 'Japan': 'PIXEL_MODULE_JAPAN',
}
LABEL = {'PIXEL_MODULE_CERN': 'CERN', 'PIXEL_MODULE_FRANCE': 'France', 'PIXEL_MODULE_GERMANY_BMBF': 'Germany BMBF',
         'PIXEL_MODULE_UK': 'UK', 'PIXEL_MODULE_ITALY': 'Italy', 'PIXEL_MODULE_USA': 'USA',
         'PIXEL_MODULE_GERMANY_MPI': 'MPP', 'PIXEL_MODULE_JAPAN': 'Japan', 'PIXEL_MODULE_CERN_JAPAN': 'Japan/CERN'}
# Clusters that receive non-Japanese thick quad BMs (Japan gets HPK in-kind, Japan/CERN gets HPK CERN order)
ELIGIBLE = ['PIXEL_MODULE_CERN', 'PIXEL_MODULE_FRANCE', 'PIXEL_MODULE_GERMANY_BMBF', 'PIXEL_MODULE_UK',
            'PIXEL_MODULE_ITALY', 'PIXEL_MODULE_USA', 'PIXEL_MODULE_GERMANY_MPI']
# Sites outside cluster_maps_MODULE.json's cluster lists that receive BMs for a cluster
EXTRA_SITES = {'RAL': 'PIXEL_MODULE_UK', 'SLAC': 'PIXEL_MODULE_USA'}
# Sheet batch labels that are named differently in the production DB
BATCH_ALIASES = {('IZM', '19.1'): ['20'], ('IZM', '25.1'): ['25'], ('IZM', '25.2'): ['25']}
UNUSABLE_STAGES = {'BAREMODULE/GRAVEYARD', 'MODULE/GRAVEYARD', 'NOT_USED', 'UNHAPPY', 'MODULE/UNHAPPY'}

# Clusters whose thin (L1) and thick quads compete for one assembly line (thin counted as stock / pace there).
# The USA finishes thin batch 23 before the holidays (user, 2026-11-17), so its thin quads no longer
# compete with thick: it is modelled through PACE_FROM instead.
SHARED_THIN = set()
THICK_QUAD_MODULE_TYPE = 'OUTER_SYSTEM_QUAD_MODULE'
ASSEMBLY_END = '2027-07-31'          # 'Cluster Capacity' tab: assembly until Jul 27
# Target assembly rates (modules / month) that replace the even spread to ASSEMBLY_END. CERN wants its own
# modules assembled well before July, because from then it tests the ~600 modules assembled by Japan.
# The USA averages ~80/month (demonstrated > 100, 120 in Oct 2026).
PACE_PM = {'PIXEL_MODULE_CERN': 64, 'PIXEL_MODULE_USA': 80}
# No thick assembly needed before this date: the USA line is on thin batch 23 until the holidays
PACE_FROM = {'PIXEL_MODULE_USA': '2027-01-04'}
PACK = 9    # Advafab ships BMs in gel packs of 9; a batch is N // 9 full packs plus one pack with the rest
PACKED_VENDORS = {'Advafab'}           # other vendors' batches can be split freely
# Vendors whose batches only go to some clusters (IZM: Germany BMBF, occasionally MPP)
VENDOR_CLUSTERS = {'IZM': {'PIXEL_MODULE_GERMANY_BMBF', 'PIXEL_MODULE_GERMANY_MPI'}}
HELD_NOTE = 'after the holidays'       # sheet rows with this note ship on --held-until
HELD_UNTIL = '2027-01-12'              # the December batches are held at CERN until the new year
TRANSIT_SITE = 'CERN_TRANSIT'         # HPK / IZM batches are logged here on arrival at CERN, before onward shipping
SHUTDOWN = '2026-12-21:2027-01-03'     # sites off for two weeks over Christmas and New Year: no assembly
THIN_REQUIRED_USA = 371   # thin quads to build ('Module Requirements' tab), part of the US REQUIRED
LATE_DAYS = 7        # overdue pending BMs are assumed to arrive this many days from today
STALE_DAYS = 90      # ... unless they are this overdue: then they are taken as not coming (sheet/DB mismatch)
MIN_LAG_BMS = 5      # a (batch, cluster) needs this many arrived BMs to give a lag
LAG_SINCE = '2025-07-01'

INK, INK_MUTED = '#1f1f1e', '#6b6a66'
VENDOR_COLOR = {'Advafab': '#2a78d6', 'HPK': '#eb6834', 'IZM': '#1baf7a'}
SCEN_STYLE = {'none': dict(color='#c3c2b7', lw=1.5, ls='-'), 'sheet': dict(color='#eb6834', lw=1.5, ls='--'),
              'optimized': dict(color='#2a78d6', lw=2.0, ls='-')}
SCEN_LABEL = {'none': 'without these batches', 'sheet': 'sheet tentative split', 'optimized': 'optimized split'}
# with --future batches, 'sheet' = the sheet's split of --batches + the best split of the future batches given it


# ---------------------------------------------------------------- sheet
def fetch_tab(name, offline=False, sheet_id=SHEET_ID, gid=None):
    """Download one tab as CSV (cached as metadata/sheet_cache/<name>.csv; the cache is used offline)."""
    CACHE_DIR.mkdir(parents=True, exist_ok=True)
    cache = CACHE_DIR / f'{name}.csv'
    if not offline:
        url = f'https://docs.google.com/spreadsheets/d/{sheet_id}/export?format=csv&gid={SHEET_TABS[name] if gid is None else gid}'
        try:
            with urllib.request.urlopen(url, timeout=30) as r:
                text = r.read().decode('utf-8')
            if not text.lstrip().startswith('<'):
                cache.write_text(text)
        except OSError as e:
            print(f'  could not download {name} tab ({e}); using cache')
    return pd.read_csv(cache, header=None, dtype=str, keep_default_na=False)


def _num(x):
    x = str(x).replace(',', '').strip()
    try:
        return float(x)
    except ValueError:
        return 0.0


def _batch_numbers(vendor, batch):
    batch = batch.strip().removeprefix('thin-')
    if (vendor, batch) in BATCH_ALIASES:
        return BATCH_ALIASES[(vendor, batch)]
    m = re.fullmatch(r'(\d+)-(\d+)', batch)
    if m:
        return [str(i) for i in range(int(m.group(1)), int(m.group(2)) + 1)]
    return [batch] if re.fullmatch(r'\d+(\.\d+)?', batch) else []


def _vendor(v):
    v = v.strip()
    return 'HPK-ik' if v.startswith('HPK (in kind)') else v


def parse_batches(raw):
    head = raw.index[raw[0] == 'Date'][0]
    cols = raw.loc[head].tolist()
    rows, required = [], None
    for _, r in raw.loc[head + 1:].iterrows():
        rec = dict(zip(cols, r.tolist()))
        if rec['Date'] == 'REQUIRED':
            required = {SHEET_CLUSTERS[k]: _num(rec[k]) for k in SHEET_CLUSTERS}
        date = pd.to_datetime(rec['Date'], format='%Y-%b-%d', errors='coerce')
        if pd.isna(date):
            continue
        vendor = _vendor(rec['Vendor'])
        alloc = {SHEET_CLUSTERS[k]: _num(rec[k]) for k in SHEET_CLUSTERS}
        rows.append(dict(date=date, vendor=vendor, batch=rec['Batch'].strip(),
                         numbers=_batch_numbers(vendor, rec['Batch']), thin='Thin' in rec['Sensors'],
                         expected=_num(rec['Expected']) or _num(rec['Total']), assigned=sum(alloc.values()) > 0,
                         notes=' '.join(str(v) for v in r.tolist()[cols.index('Notes'):] if v), **alloc))
    return pd.DataFrame(rows), required


def parse_capacity(raw):
    """Claimed ASSEMBLY capacity (modules / month), indexed by month Period, one column per cluster."""
    start = raw.index[raw[0].str.startswith('ASSEMBLY rate capacity')][0]
    months = pd.period_range('2025-01', periods=36, freq='M')
    cap = {}
    for _, r in raw.loc[start + 3:].iterrows():
        if not r[0]:
            break
        if r[0] in CAPACITY_ROWS:
            cap[CAPACITY_ROWS[r[0]]] = [_num(v) for v in r[2:38]]
    return pd.DataFrame(cap, index=months)


# ---------------------------------------------------------------- parquets
def _db_batch_key(name):
    if not isinstance(name, str):
        return None
    for pat, vendor in [(r'^Advafab (?:HPK|Micron150|FBK100) Quad Bare Module production batch ([\d.]+)', 'Advafab'),
                        (r'^HPK-HPK CERN order Quad Bare Module production batch (\d+)', 'HPK'),
                        (r'^HPK-HPK in-kind Quad Bare Module production batch (\d+)', 'HPK-ik'),
                        (r'^IZM Quad Bare Module production batch (\d+)', 'IZM')]:
        m = re.match(pat, name.strip())
        if m:
            return vendor, m.group(1)
    return None


def _transit_date(locs):
    t = [pd.Timestamp(l['dateTime']) for l in locs if l['institution'] == TRANSIT_SITE]
    return min(t).tz_localize(None) if t else pd.NaT


def load_components():
    module_df, bm_df, flex_df, data_date = load_data()
    mods, bms, _ = filter_components(module_df, bm_df, flex_df)
    mods, bms = apply_cern_japan_cluster(mods, bms)
    lookup = {**institution_lookup(), **EXTRA_SITES}

    excluded = {e['serialNumber'] for e in load_json(f'{METADATA}/excluded_bms.json')}
    bms = bms[~bms['BARE_MODULE.serialNumber'].isin(excluded)].copy()
    mod_cluster = dict(zip(mods['MODULE.serialNumber'], mods['MODULE.cluster_code']))
    raw_cluster = dict(zip(module_df['MODULE.serialNumber'], module_df['MODULE.institution_code'].map(lookup)))

    dest, arrival, here = [], [], []
    for parent, cur, locs, stages in zip(bms['BARE_MODULE.hasParent_MODULE'], bms['BARE_MODULE.currentLocation_code'],
                                         bms['BARE_MODULE.locations'], bms['BARE_MODULE.stages']):
        site_locs = [(pd.Timestamp(l['dateTime']), lookup.get(l['institution'])) for l in locs]
        site_locs = [(t, c) for t, c in site_locs if c in SHEET_CLUSTERS.values()]
        if isinstance(parent, str):
            c = mod_cluster.get(parent) or raw_cluster.get(parent)
        else:
            c = lookup.get(cur) or (site_locs[-1][1] if site_locs else None)
        times = [t for t, cl in site_locs if cl == c or (c == 'PIXEL_MODULE_CERN_JAPAN' and cl == 'PIXEL_MODULE_JAPAN')]
        if not times:
            times = [pd.Timestamp(s['dateTime']) for s in stages if s['code'] == 'BAREMODULERECEPTION']
        dest.append(c)
        arrival.append(min(times).tz_localize(None) if times else pd.NaT)
        here.append(lookup.get(cur) == c)
    bms['dest'] = dest
    bms['arrival'] = arrival
    bms['at_dest'] = here
    bms['transit'] = bms['BARE_MODULE.locations'].map(_transit_date)
    bms['at_transit'] = bms['BARE_MODULE.currentLocation_code'].eq(TRANSIT_SITE) & bms['BARE_MODULE.hasParent_MODULE'].isna()
    bms['key'] = bms['BARE_MODULE.batch_number'].map(_db_batch_key)
    bms['thin'] = bms['SENSOR_TILE_0.type_code'] == THIN_QUAD_SENSOR_TYPE
    bms['last_stage'] = bms['BARE_MODULE.stages'].map(lambda s: s[-1]['code'] if len(s) else None)
    bms['assembled'] = bms['BARE_MODULE.hasParent_MODULE'].notna()
    mods['date'] = pd.to_datetime(mods['MODULE.cts'], utc=True).dt.tz_localize(None).dt.normalize()
    return mods, bms, pd.Timestamp(data_date)


# ---------------------------------------------------------------- measurements
def measure_lags(batches, bms):
    """One row per (sheet batch, cluster) with >= MIN_LAG_BMS arrived: median arrival - sheet date."""
    arrived = bms[bms['arrival'].notna() & bms['key'].notna()]
    rows = []
    for _, b in batches[batches['date'] >= LAG_SINCE].iterrows():
        keys = {(b['vendor'], n) for n in b['numbers']}
        sel = arrived[arrived['key'].isin(keys)]
        for c in SHEET_CLUSTERS.values():
            if b[c] <= 0:
                continue
            t = sel.loc[sel['dest'] == c, 'arrival']
            if len(t) >= MIN_LAG_BMS:
                rows.append(dict(vendor='HPK' if b['vendor'] == 'HPK-ik' else b['vendor'], batch=b['batch'], cluster=c,
                                 sheet_date=b['date'], n=len(t), lag_days=(t.median() - b['date']).days,
                                 first_days=(t.min() - b['date']).days))
    return pd.DataFrame(rows)


def lag_table(lags):
    """Expected lag (days) per (vendor, cluster): vendor x cluster median if >= 2 batches, else cluster, else global."""
    g = lags.groupby(['vendor', 'cluster'])['lag_days']
    vc = g.median()[g.size() >= 2]
    cl = lags.groupby('cluster')['lag_days'].median()
    glob = lags['lag_days'].median()

    def lag(vendor, cluster):
        vendor = 'HPK' if vendor == 'HPK-ik' else vendor
        if (vendor, cluster) in vc.index:
            return float(vc[(vendor, cluster)])
        return float(cl.get(cluster, glob))
    return lag




def credit_transit(batches, bms):
    """BMs waiting at CERN_TRANSIT count as CERN stock, up to the batch's CERN allocation not yet at CERN.
    Their arrival is the transit date. Returns the BMs credited per batch key."""
    cern = 'PIXEL_MODULE_CERN'
    credited = {}
    for _, b in batches[batches['assigned'] & (batches[cern] > 0)].iterrows():
        keys = {(b['vendor'], n) for n in b['numbers']}
        in_batch = bms['key'].isin(keys)
        need = int(b[cern]) - int((in_batch & bms['dest'].eq(cern)).sum())
        pool = bms.index[in_batch & bms['at_transit'] & bms['dest'].isna()]
        take = pool[:max(need, 0)]
        if len(take):
            bms.loc[take, ['dest', 'at_dest']] = [cern, True]
            bms.loc[take, 'arrival'] = bms.loc[take, 'transit']
            credited[b['vendor'], b['batch']] = len(take)
    return credited


def transit_leg_table(bms):
    """Days from CERN_TRANSIT to arrival at the cluster: per-batch medians, then the median over batches per
    (vendor, cluster) if >= 2 batches, else per cluster, else over all."""
    x = bms[bms['transit'].notna() & bms['arrival'].notna() & bms['key'].notna() & bms['dest'].notna()
            & ~bms['at_transit']]
    x = x.assign(leg=(x['arrival'] - x['transit']).dt.days, vendor=x['key'].str[0])
    x = x[x['leg'] >= 0]
    per_batch = x.groupby(['vendor', 'dest', 'key'])['leg'].median().reset_index()
    g = per_batch.groupby(['vendor', 'dest'])['leg']
    vc = g.median()[g.size() >= 2]
    cl = per_batch.groupby('dest')['leg'].median()
    glob = per_batch['leg'].median()

    def leg(vendor, cluster):
        vendor = 'HPK' if vendor == 'HPK-ik' else vendor
        if (vendor, cluster) in vc.index:
            return float(vc[(vendor, cluster)])
        return float(cl.get(cluster, glob))
    return leg


def _counted(bms, c):
    """BMs that feed cluster c's assembly line: thick, plus thin where thin shares the line."""
    return bms['dest'].eq(c) & (~bms['thin'] | (c in SHARED_THIN))


def assembly_rates(mods, today, capacity, horizon_days):
    """Daily assembly rate per cluster over the horizon: demonstrated and claimed."""
    days = pd.date_range(today, periods=horizon_days, freq='D')
    q_end = today.to_period('Q').start_time          # last two full quarters before the current one
    quarters = [(q_end - pd.DateOffset(months=6), q_end - pd.DateOffset(months=3)),
                (q_end - pd.DateOffset(months=3), q_end)]
    out = {}
    for c in ELIGIBLE:
        # quads only: Italy also builds triplets; thin (L1) quads only where they share the line
        types = {THICK_QUAD_MODULE_TYPE} | ({THIN_QUAD_MODULE_TYPE} if c in SHARED_THIN else set())
        sel = mods['MODULE.cluster_code'].eq(c) & mods['MODULE.type_code'].isin(types)
        d = mods.loc[sel, 'date']
        daily = d.value_counts().reindex(pd.date_range(today - pd.Timedelta(days=183), today), fill_value=0)
        best30 = daily.rolling(30).sum().max()
        best_q = max(((d >= a) & (d < b)).sum() / 3 for a, b in quarters)
        demonstrated = max(best30, best_q)
        claimed = np.array([capacity.loc[t.to_period('M'), c] for t in days])
        out[c] = dict(demonstrated_pm=demonstrated, last90_pm=(d >= today - pd.Timedelta(days=90)).sum() / 3,
                      claimed_pm=claimed[0], demonstrated=np.full(horizon_days, demonstrated * 12 / 365.25),
                      claimed=claimed * 12 / 365.25)
    return out


# ---------------------------------------------------------------- supply
def current_stock(bms):
    usable = ~bms['assembled'] & bms['at_dest'] & ~bms['last_stage'].isin(UNUSABLE_STAGES)
    return {c: int((usable & _counted(bms, c)).sum()) for c in ELIGIBLE}


def pending_arrivals(batches, bms, lag, today, horizon_days, skip, leg=None):
    """Allocated BMs not yet at the cluster: per cluster an array of arrivals per day, and a table.
    BMs of the batch still at CERN_TRANSIT (not credited to CERN) go first, dated transit + leg; the rest at
    sheet date + lag."""
    arrivals = {c: np.zeros(horizon_days) for c in ELIGIBLE}
    rows = []
    have = bms[bms['key'].notna()].groupby(['key', 'dest']).size()
    waiting = bms[bms['at_transit'] & bms['dest'].isna() & bms['key'].notna()]
    for i, b in batches[batches['assigned']].iterrows():
        if i in skip:
            continue
        keys = [(b['vendor'], n) for n in b['numbers']]
        pool = waiting[waiting['key'].isin(keys)]
        n_pool, t_pool = len(pool), pool['transit'].median()
        for c in ELIGIBLE:
            if b[c] <= 0 or (b['thin'] and c not in SHARED_THIN):
                continue
            got = sum(have.get((k, c), 0) for k in keys)
            todo = b[c] - got
            if todo <= 0:
                continue
            parts = []
            if leg is not None and n_pool > 0:
                k = min(todo, n_pool)
                n_pool -= k
                parts.append((k, t_pool.normalize() + pd.Timedelta(days=leg(b['vendor'], c)), 'at CERN_TRANSIT'))
            if todo - sum(p[0] for p in parts) > 0:
                parts.append((todo - sum(p[0] for p in parts), b['date'] + pd.Timedelta(days=lag(b['vendor'], c)),
                              'in transit'))
            for n, exp, status in parts:
                # transit-dated arrivals are measured from a real date: only late once that date has passed
                late = today if status == 'at CERN_TRANSIT' else today + pd.Timedelta(days=LATE_DAYS)
                if exp < today - pd.Timedelta(days=STALE_DAYS):
                    status = 'stale (ignored)'
                elif exp <= late:
                    exp, status = today + pd.Timedelta(days=LATE_DAYS), status + ', overdue'
                rows.append(dict(vendor=b['vendor'], batch=b['batch'], cluster=LABEL[c], sheet=int(b[c]),
                                 at_site=int(got), pending=int(n), expected=exp.date(), status=status))
                if status != 'stale (ignored)':
                    d = (exp - today).days
                    if d < horizon_days:
                        arrivals[c][d] += n
    return arrivals, pd.DataFrame(rows)


# ---------------------------------------------------------------- projection & optimization
def shutdown_mask(shutdown, today, horizon_days):
    """Days of the horizon inside the shutdown 'from:to' ('' = none)."""
    days = pd.date_range(today, periods=horizon_days)
    if not shutdown:
        return np.zeros(horizon_days, bool)
    d0, d1 = (pd.Timestamp(x) for x in shutdown.split(':'))
    return (days >= d0) & (days <= d1)


def build_pace(rates, rate_key, to_build, today, horizon_days, days_left, shutdown):
    """Daily (rate, pace) per cluster: rate is zero in the shutdown; pace is the BMs / flexes still to build spread
    over the remaining working days (or PACE_PM), capped at the rate, from PACE_FROM, stopping when nothing is left."""
    off = shutdown_mask(shutdown, today, horizon_days)
    off_days = 0
    if shutdown:
        d0, d1 = (pd.Timestamp(x) for x in shutdown.split(':'))
        off_days = (d1 - d0).days + 1
    days = pd.date_range(today, periods=horizon_days)
    rate = {c: np.where(off, 0.0, rates[c][rate_key]) for c in ELIGIBLE}
    pace = {}
    for c in ELIGIBLE:
        daily = PACE_PM[c] * 12 / 365.25 if c in PACE_PM else to_build[c] / (days_left - off_days)
        p = np.where(off, 0.0, np.minimum(rate[c], daily))
        if c in PACE_FROM:
            p[days < pd.Timestamp(PACE_FROM[c])] = 0.0
        pace[c] = np.diff(np.minimum(np.cumsum(p), to_build[c]), prepend=0)   # stop when nothing is left to build
    return rate, pace


def project(stock0, fixed, extra, demand):
    """Day-by-day projection, assembling min(demand, stock): returns (end-of-day stock, assembled per day)."""
    s, out_s, out_a = stock0, [], []
    for t in range(len(demand)):
        s += fixed[t] + extra[t]
        a = min(demand[t], s)
        s -= a
        out_s.append(s)
        out_a.append(a)
    return np.array(out_s), np.array(out_a)


def parse_boxes(notes, size):
    """Box sizes from a sheet note such as '5 boxes (box 1 39, box 2 28, ...)' or '6 boxes (30, 36, 31 ...)';
    None unless the count and the total match the batch."""
    m = re.search(r'(\d+)\s+boxes\s*\(([^)]*)\)', notes)
    if not m:
        return None
    sizes = [int(x) for x in re.findall(r'\d+', re.sub(r'box\s*\d+', '', m.group(2), flags=re.I))]
    if len(sizes) != int(m.group(1)) or sum(sizes) != size:
        print(f'  box sizes in the note do not match ({len(sizes)} boxes, {sum(sizes)} BMs vs {size}): {notes!r}')
        return None
    return sizes


def ship_units(vendor, size, pack, boxes=None):
    """[(unit size, count)]: boxes (each its own unit), Advafab gel packs + remainder pack, or single BMs."""
    if boxes:
        return [(s, 1) for s in boxes]
    if vendor in PACKED_VENDORS and pack > 1:
        return [(pack, size // pack)] + ([(size % pack, 1)] if size % pack else [])
    return [(1, size)]


def describe_units(units):
    """'2x9 + 3' style text for a list of unit sizes."""
    from collections import Counter
    return ' + '.join(f'{n}x{s}' if n > 1 else str(s) for s, n in sorted(Counter(units).items(), reverse=True))


class Allocation:
    """MILP over allocations, assembled a[c, t] and stock s[c, t]. Each batch ships in units: a list of
    (size, count), e.g. Advafab = N // pack gel packs of `pack` plus one pack with the remainder, HPK = its boxes
    (each its own unit, count 1), else single BMs. y[b, u, c] = units of type u sent to cluster c (integer,
    sum over c = count); x[b, c] = sum_u size_u * y[b, u, c].
    behind[c] = sum_t (pace - a) / sum_t pace is the share of on-pace assembly missed."""

    def __init__(self, cands, stock0, fixed, pace, cap, sheet_split):
        self.C, self.cands = ELIGIBLE, cands
        C, B, T = len(ELIGIBLE), len(cands), len(next(iter(pace.values())))
        self.units = [cd['units'] for cd in cands]
        self.iy = {}                                      # (b, u, c) -> variable index
        for b in range(B):
            for u in range(len(self.units[b])):
                for c in range(C):
                    self.iy[b, u, c] = len(self.iy)
        self.ny = len(self.iy)
        self.nx = B * C
        self.ia0 = self.ny
        self.is0 = self.ia0 + C * T
        self.ib0 = self.is0 + C * T
        self.idev0 = self.ib0 + C
        n = self.idev0 + self.nx
        self.n, self.T = n, T
        lo, hi = np.zeros(n), np.full(n, np.inf)
        self.integ = np.zeros(n)
        self.integ[:self.ny] = 1
        for (b, u, c), i in self.iy.items():
            hi[i] = self.units[b][u][1] if ELIGIBLE[c] in cands[b]['allowed'] else 0
        for c, cl in enumerate(ELIGIBLE):
            hi[self.ia0 + c * T:self.ia0 + (c + 1) * T] = pace[cl]
        hi[self.ib0:self.idev0] = 1
        self.bounds = Bounds(lo, hi)
        nu = sum(len(u) for u in self.units)
        A, lb, ub = lil_matrix((C * T + nu + 2 * C + 2 * self.nx, n)), [], []

        def put(row, b, c, sign=1):                       # row += sign * x[b, c]
            for u, (size, _) in enumerate(self.units[b]):
                A[row, self.iy[b, u, c]] = sign * size
        r = 0
        for c, cl in enumerate(ELIGIBLE):                 # stock balance: s[t] = s[t-1] + arrivals - a[t]
            for t in range(T):
                A[r, self.is0 + c * T + t] = 1
                A[r, self.ia0 + c * T + t] = 1
                if t:
                    A[r, self.is0 + c * T + t - 1] = -1
                for b in range(B):
                    if cands[b]['arrive'][cl] == t:
                        put(r, b, c, -1)
                v = fixed[cl][t] + (stock0.get(cl, 0) if t == 0 else 0)
                lb.append(v), ub.append(v)
                r += 1
        for b in range(B):                                # every unit of a batch goes to one cluster
            for u, (_, count) in enumerate(self.units[b]):
                for c in range(C):
                    A[r, self.iy[b, u, c]] = 1
                lb.append(count), ub.append(count)
                r += 1
        for c, cl in enumerate(ELIGIBLE):                 # no more than still required
            for b in range(B):
                put(r, b, c)
            lb.append(0), ub.append(max(cap[cl], 0))
            r += 1
        for c, cl in enumerate(ELIGIBLE):                 # behind[c] * sum(pace) + sum(a) = sum(pace)
            tot = pace[cl].sum()
            A[r, self.ia0 + c * T:self.ia0 + (c + 1) * T] = 1
            A[r, self.ib0 + c] = tot
            lb.append(tot), ub.append(tot)
            r += 1
        for b in range(B):                                # dev >= |x - sheet|
            for c, cl in enumerate(ELIGIBLE):
                s0 = sheet_split[cands[b]['name']].get(cl, 0)
                A[r, self.idev0 + self.ix(b, c)] = 1
                put(r, b, c, -1)
                lb.append(-s0), ub.append(np.inf)
                r += 1
                A[r, self.idev0 + self.ix(b, c)] = 1
                put(r, b, c)
                lb.append(s0), ub.append(np.inf)
                r += 1
        self.base = LinearConstraint(A.tocsr(), lb, ub)

    def ix(self, b, c):
        return b * len(self.C) + c

    def solve(self, obj, behind_max):
        """Minimise obj with behind[c] <= behind_max[c]; extra variable u (last) with behind[c] <= u where None."""
        n = self.n + 1
        A = lil_matrix((len(self.C), n))
        ub = np.zeros(len(self.C))
        for c in range(len(self.C)):
            A[c, self.ib0 + c] = 1
            if behind_max[c] is None:
                A[c, self.n] = -1
            else:
                ub[c] = behind_max[c]
        base = LinearConstraint(_pad(self.base.A, n), self.base.lb, self.base.ub)
        bounds = Bounds(np.append(self.bounds.lb, 0), np.append(self.bounds.ub, 1))
        res = milp(obj, integrality=np.append(self.integ, 0),
                   constraints=[base, LinearConstraint(A.tocsr(), -np.inf, ub)], bounds=bounds,
                   options=dict(time_limit=60))
        if res.x is None:
            raise RuntimeError(f'MILP failed: {res.message}')
        if res.status != 0:
            print(f'  MILP: {res.message}')
        return res.x

    def leximin(self, tol):
        """Lexicographic min-max of behind[c]: fix the worst-off clusters, then the next, ... (within tol).
        Returns {batch: {cluster: BMs}} and {batch: {cluster: [unit sizes]}}."""
        C = len(self.C)
        fixed = [None] * C
        while any(f is None for f in fixed):
            obj = np.zeros(self.n + 1)
            obj[self.n] = 1
            u = self.solve(obj, fixed)[self.n]
            limit = [f if f is not None else u + tol for f in fixed]
            newly = []
            for c in range(C):
                if fixed[c] is not None:
                    continue
                obj = np.zeros(self.n + 1)
                obj[self.ib0 + c] = 1
                if self.solve(obj, limit)[self.ib0 + c] >= u - 1e-6:
                    newly.append(c)
            for c in newly or [c for c in range(C) if fixed[c] is None]:
                fixed[c] = u + tol
        obj = np.zeros(self.n + 1)
        obj[self.idev0:self.n] = 1                         # then the smallest change to the sheet's split
        x = self.solve(obj, fixed)
        split = {cd['name']: {cl: 0 for cl in self.C} for cd in self.cands}
        units = {cd['name']: {cl: [] for cl in self.C} for cd in self.cands}
        for (b, u, c), i in self.iy.items():
            k = int(round(x[i]))
            size = self.units[b][u][0]
            split[self.cands[b]['name']][self.C[c]] += k * size
            units[self.cands[b]['name']][self.C[c]] += [size] * k
        self.split_units = units
        return split


def _pad(A, n):
    A = A.tocsr()
    A.resize(A.shape[0], n)
    return A


# ---------------------------------------------------------------- report
def evaluate(splits, cands, stock0, fixed, demand, today):
    res = {}
    for name, split in splits.items():
        rows = {}
        for cl in ELIGIBLE:
            extra = np.zeros(len(demand[cl]))
            for cd in cands:
                if cd['arrive'][cl] < len(extra):
                    extra[cd['arrive'][cl]] += split.get(cd['name'], {}).get(cl, 0)
            s, a = project(stock0.get(cl, 0), fixed[cl], extra, demand[cl])
            short = np.where(a < demand[cl] - 1e-9)[0]
            rows[cl] = dict(stock=s, missed=float((demand[cl] - a).sum()),
                            behind=float((demand[cl] - a).sum() / demand[cl].sum()) if demand[cl].sum() else 0.0,
                            first_short=(today + pd.Timedelta(days=int(short[0]))).date() if len(short) else None,
                            idle_days=int(((demand[cl] > 0) & (a < 0.5 * demand[cl])).sum()),
                            work_days=int((demand[cl] > 0).sum()))
        res[name] = rows
    return res


def lag_medians(lags):
    """Median lag per (cluster, vendor) and per cluster, with the batch counts."""
    g = lags.groupby(['cluster', 'vendor'])['lag_days']
    vc = pd.DataFrame({'median_days': g.median(), 'min_days': g.min(), 'max_days': g.max(), 'n_batches': g.size()})
    allv = lags.groupby('cluster')['lag_days'].agg(median_days='median', min_days='min', max_days='max',
                                                   n_batches='size')
    allv['vendor'] = 'all'
    return pd.concat([vc.reset_index(), allv.reset_index()]).sort_values(['cluster', 'vendor'], key=lambda s: s.map(
        {c: i for i, c in enumerate(ELIGIBLE + list(VENDOR_COLOR) + ['all'])}).fillna(99), ignore_index=True)


def plot_lags(lags, data_date):
    PLOT_DIR.mkdir(parents=True, exist_ok=True)
    lags = lags[lags['cluster'].isin(ELIGIBLE)]      # Japan's in-kind sheet dates are not ship dates
    order = [c for c in ELIGIBLE if c in set(lags['cluster'])]
    vendors = list(VENDOR_COLOR)
    offset = {v: (i - 1) * 0.27 for i, v in enumerate(vendors)}
    fig, ax = plt.subplots(figsize=(12, 7))
    rng = np.random.default_rng(0)
    for v, col in VENDOR_COLOR.items():
        sel = lags[lags['vendor'] == v]
        y = [order.index(c) + offset[v] + rng.uniform(-0.07, 0.07) for c in sel['cluster']]
        ax.scatter(sel['lag_days'], y, s=18 + 0.3 * sel['n'], color=col, alpha=0.75, edgecolor='white', lw=0.6,
                   label=f'{v} ({len(sel)} batch × cluster)', zorder=3)
    med = lags.groupby(['cluster', 'vendor'])['lag_days'].median()
    cnt = lags.groupby(['cluster', 'vendor']).size()
    allmed = lags.groupby('cluster')['lag_days'].median()
    tx = ax.get_yaxis_transform()
    for i, c in enumerate(order):
        if i:
            ax.axhline(i - 0.5, color='#e6e5e0', lw=0.8, zorder=1)
        for v, col in VENDOR_COLOR.items():
            if (c, v) not in med.index:
                continue
            y = i + offset[v]
            ax.plot([med[(c, v)]] * 2, [y - 0.11, y + 0.11], color=col, lw=2.5, zorder=4)
            ax.text(1.01, y, f'{v} {med[(c, v)]:.0f} d (n={cnt[(c, v)]})', va='center', fontsize=8.5,
                    color=INK_MUTED, transform=tx)
        ax.text(1.20, i, f'all {allmed[c]:.0f} d', va='center', fontsize=10, color=INK, transform=tx)
    ax.axvline(0, color=INK_MUTED, lw=0.8, ls=':')
    ax.set_yticks(range(len(order)), [LABEL[c] for c in order])
    ax.set_ylim(len(order) - 0.5, -0.5)
    ax.grid(axis='y', visible=False)
    ax.set_xlabel('Median BM arrival at the cluster − batch date in the sheet (days)')
    ax.set_title(f'Bare-module shipping lag per batch, by vendor (sheet dates since {LAG_SINCE[:7]})', loc='left',
                 fontsize=14, color=INK)
    ax.legend(loc='lower right', title='Dots: batches; bars: median', title_fontsize=9, frameon=True, facecolor='white', edgecolor='none', framealpha=0.9, fontsize=9)
    ax.set_xlim(min(-10, lags['lag_days'].min() - 5), lags['lag_days'].max() + 5)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(PLOT_DIR / 'bm_shipping_lag.png')
    plt.close(fig)


def plot_projection(ev, cands, splits, pace, rate_key, today, horizon_days, data_date):
    days = pd.date_range(today, periods=horizon_days, freq='D')
    fig, axes = plt.subplots(2, 4, figsize=(16, 7.5), sharex=True)
    for ax, cl in zip(axes.flat, ELIGIBLE):
        for scen in ['none', 'sheet', 'optimized']:
            ax.plot(days, ev[scen][cl]['stock'], label=SCEN_LABEL[scen], **SCEN_STYLE[scen])
        for cd in cands:
            d = cd['arrive'][cl]
            if d < horizon_days:
                ax.axvline(days[d], color=INK_MUTED, lw=0.6, ls=':')
                ax.text(days[d], 0.99, f" {cd['name'].split(':')[1]}", transform=ax.get_xaxis_transform(),
                        fontsize=8, color=INK_MUTED, va='top')
        opt = ' + '.join(str(splits['optimized'][cd['name']][cl]) for cd in cands)
        sh = ' + '.join(str(splits['sheet'].get(cd['name'], {}).get(cl, 0)) for cd in cands)
        ax.set_title(f'{LABEL[cl]}  (pace {pace[cl][0] * 365.25 / 12:.0f}/month)', loc='left', fontsize=12, color=INK)
        ax.text(0.98, 0.90, f"sheet {sh}: {ev['sheet'][cl]['behind']:.0%} behind\n"
                            f"optimized {opt}: {ev['optimized'][cl]['behind']:.0%} behind",
                transform=ax.transAxes, ha='right', va='top', fontsize=9, color=INK_MUTED,
                bbox=dict(facecolor='white', edgecolor='none', alpha=0.85, pad=2))
        ax.set_ylim(bottom=0)
        ax.tick_params(axis='x', rotation=45)
    axes.flat[-1].axis('off')
    h, lab = axes.flat[0].get_legend_handles_labels()
    axes.flat[-1].legend(h, lab, loc='center', frameon=False, fontsize=11,
                         title=f'Unassembled BMs at the cluster,\nassembling at pace ({rate_key} rate cap)\n'
                               f'"behind" = share of on-pace assembly\nmissed for lack of BMs')
    fig.suptitle(f"Bare-module stock projection: {' and '.join(cd['name'].replace(':', ' ') for cd in cands)}",
                 x=0.01, ha='left', fontsize=15, color=INK)
    fig.tight_layout()
    add_data_timestamp(fig, data_date)
    fig.savefig(PLOT_DIR / f'bm_stock_projection_{rate_key}.png')
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--batches', nargs='+', default=['Advafab:24', 'Advafab:25'], help='vendor:batch as in the sheet')
    ap.add_argument('--rate', choices=['demonstrated', 'claimed'], default='demonstrated')
    ap.add_argument('--horizon', default='2027-01-31', help='end of the stock projection')
    ap.add_argument('--end', default=ASSEMBLY_END, help='assembly end date that sets the required pace')
    ap.add_argument('--pack', type=int, default=PACK, help='BMs per gel pack (1 = any split)')
    ap.add_argument('--tol', type=float, default=0.01, help='leximin tolerance on the behind-pace share')
    ap.add_argument('--future', nargs='*', default=[],
                    help='batches not yet in the sheet, vendor:name:size:ship-date (e.g. Advafab:Dec:150:2027-01-12); '
                         'optimized together with --batches, arriving at ship date + the measured lag')
    ap.add_argument('--held-until', default=HELD_UNTIL,
                    help=f"ship date for sheet rows noted '{HELD_NOTE}' ('' = use the sheet date)")
    ap.add_argument('--shutdown', default=SHUTDOWN, help="no assembly from:to ('' = none)")
    ap.add_argument('--boxes', nargs='*', default=[],
                    help='vendor:batch=s1,s2,... box sizes (each box goes to one cluster); default: parsed from '
                         "the sheet note ('N boxes (...)')")
    ap.add_argument('--at-cern', nargs='*', default=[],
                    help='vendor:batch[:date] already at CERN (default date = today): arrival = date at CERN, '
                         'date + the measured CERN_TRANSIT -> site leg elsewhere')
    ap.add_argument('--offline', action='store_true', help='use the cached sheet CSVs')
    args = ap.parse_args()

    batches, required = parse_batches(fetch_tab('batches', args.offline))
    if args.held_until:
        held = batches['notes'].str.contains(HELD_NOTE, case=False)
        batches.loc[held, 'date'] = batches.loc[held, 'date'].clip(lower=pd.Timestamp(args.held_until))
    capacity = parse_capacity(fetch_tab('capacity', args.offline))
    mods, bms, today = load_components()
    horizon_days = (pd.Timestamp(args.horizon) - today).days + 1
    days_left = (pd.Timestamp(args.end) - today).days + 1

    credited = credit_transit(batches, bms)
    leg = transit_leg_table(bms)
    lags = measure_lags(batches, bms)
    lag = lag_table(lags)
    rates = assembly_rates(mods, today, capacity, horizon_days)

    cand_idx = []
    for spec in args.batches:
        v, n = spec.split(':')
        hit = batches.index[(batches['vendor'] == v) & (batches['batch'] == n)]
        if not len(hit):
            raise SystemExit(f'batch {spec} not in the sheet')
        cand_idx.append(hit[0])
    box_arg = {k: [int(x) for x in v.split(',')] for k, v in (s.split('=') for s in args.boxes)}
    at_cern = {}
    for s in args.at_cern:
        v, n, *d = s.split(':')
        at_cern[f'{v}:{n}'] = pd.Timestamp(d[0]) if d else today
    cands, sheet_split = [], {}
    for spec, i in zip(args.batches, cand_idx):
        b = batches.loc[i]
        size = int(b['expected'])
        if spec in at_cern:
            t0 = at_cern[spec]
            arrive = {c: max((t0 + pd.Timedelta(days=0 if c == 'PIXEL_MODULE_CERN' else leg(b['vendor'], c))
                              - today).days, 0) for c in ELIGIBLE}
        else:
            arrive = {c: max((b['date'] + pd.Timedelta(days=lag(b['vendor'], c)) - today).days, LATE_DAYS)
                      for c in ELIGIBLE}
        boxes = box_arg.get(spec) or parse_boxes(b['notes'], size)
        if boxes and sum(boxes) != size:
            raise SystemExit(f'--boxes {spec}: {sum(boxes)} BMs, the batch has {size}')
        cands.append(dict(name=spec, size=size, arrive=arrive, date=b['date'], at_cern=spec in at_cern,
                          future=not b['assigned'], units=ship_units(b['vendor'], size, args.pack, boxes),
                          boxes=boxes, allowed=VENDOR_CLUSTERS.get(b['vendor'], set(ELIGIBLE))))
        sheet_split[spec] = {c: int(b[c]) for c in ELIGIBLE if b[c] > 0}
    for spec in args.future:
        v, nm, size, date = spec.split(':')
        date = pd.Timestamp(date)
        arrive = {c: max((date + pd.Timedelta(days=lag(v, c)) - today).days, LATE_DAYS) for c in ELIGIBLE}
        cands.append(dict(name=f'{v}:{nm}', size=int(size), arrive=arrive, date=date, future=True, at_cern=False,
                          units=ship_units(v, int(size), args.pack), boxes=None,
                          allowed=VENDOR_CLUSTERS.get(v, set(ELIGIBLE))))
        sheet_split[f'{v}:{nm}'] = {}

    stock0 = current_stock(bms)
    fixed, pend = pending_arrivals(batches, bms, lag, today, horizon_days, skip=set(cand_idx), leg=leg)
    thick = batches[~batches['thin']]
    alloc = {c: thick[c].sum() - sum(batches.loc[i, c] for i in cand_idx) for c in ELIGIBLE}
    req_thick = dict(required)
    req_thick['PIXEL_MODULE_USA'] -= THIN_REQUIRED_USA     # the sheet's US total includes the thin (L1) quads
    share = {c: alloc[c] / req_thick[c] for c in ELIGIBLE}
    cap = {c: req_thick[c] - alloc[c] for c in ELIGIBLE}
    used = {c: int((bms['assembled'] & _counted(bms, c)).sum()) for c in ELIGIBLE}
    to_build = {c: max((required[c] if c in SHARED_THIN else req_thick[c]) - used[c], 0) for c in ELIGIBLE}
    rate, pace = build_pace(rates, args.rate, to_build, today, horizon_days, days_left, args.shutdown)

    model = Allocation(cands, stock0, fixed, pace, cap, sheet_split)
    opt = model.leximin(args.tol)
    sheet = {k: v for k, v in sheet_split.items() if v}
    futures = [cd for cd in cands if cd['future']]
    if futures:   # compare against the sheet's split plus the best split of the future batches given it
        fixed_sheet = {c: fixed[c].copy() for c in ELIGIBLE}
        for cd in cands:
            for c, x in sheet_split[cd['name']].items():
                if cd['arrive'][c] < horizon_days:
                    fixed_sheet[c][cd['arrive'][c]] += x
        cap_sheet = {c: cap[c] - sum(v.get(c, 0) for v in sheet.values()) for c in ELIGIBLE}
        sheet.update(Allocation(futures, stock0, fixed_sheet, pace, cap_sheet, sheet_split).leximin(args.tol))
    splits = {'none': {}, 'sheet': sheet, 'optimized': opt}
    ev = evaluate(splits, cands, stock0, fixed, pace, today)
    ev_full = evaluate(splits, cands, stock0, fixed, rate, today)

    # ---- report
    print(f'\nData {today.date()}; projection to {args.horizon}; pace = BMs still to build by {args.end}, '
          f'capped at the {args.rate} rate')
    if credited:
        print('\nBMs at CERN_TRANSIT counted as CERN stock: '
              + ', '.join(f'{v} {n}: {k}' for (v, n), k in credited.items()))
    print('\nCandidate batches (arrival at each cluster = sheet date + measured lag, or for batches already at '
          'CERN, CERN arrival + the CERN_TRANSIT -> site leg):')
    for cd in cands:
        arr = ', '.join(f"{LABEL[c]} {(today + pd.Timedelta(days=cd['arrive'][c])).strftime('%d %b')}" for c in ELIGIBLE)
        how = 'at CERN' if cd['at_cern'] else f"sheet date {cd['date'].date()}"
        box = f", boxes {'/'.join(map(str, cd['boxes']))}" if cd['boxes'] else ''
        print(f"  {cd['name']}: {cd['size']} BMs{box}, {how} -> {arr}")
    rows = []
    for c in ELIGIBLE:
        r = rates[c]
        row = dict(cluster=LABEL[c], demonstrated_pm=round(r['demonstrated_pm']), last90_pm=round(r['last90_pm']),
                   claimed_pm=round(r['claimed_pm']), to_build=to_build[c], pace_pm=round(pace[c][0] * 365.25 / 12),
                   stock_now=stock0[c], pending_by_horizon=int(fixed[c].sum()),
                   lag_d=lags.loc[lags.cluster == c, 'lag_days'].median(),
                   required_thick=int(req_thick[c]), allocated_thick=int(alloc[c]), share_before=f'{share[c]:.0%}')
        for scen in ['sheet', 'optimized']:
            n = sum(splits[scen].get(cd['name'], {}).get(c, 0) for cd in cands)
            row[f'{scen}_split'] = ' + '.join(str(splits[scen].get(cd['name'], {}).get(c, 0)) for cd in cands)
            row[f'{scen}_share'] = f'{(alloc[c] + n) / req_thick[c]:.0%}'
        for scen in ['none', 'sheet', 'optimized']:
            row[f'{scen}_empty'] = ev[scen][c]['first_short'] or '-'
            row[f'{scen}_behind'] = f"{ev[scen][c]['behind']:.0%}"
            row[f'{scen}_idle'] = f"{ev[scen][c]['idle_days']}/{ev[scen][c]['work_days']}"
            row[f'{scen}_idle_full'] = round(ev_full[scen][c]['missed'])
        rows.append(row)
    summ = pd.DataFrame(rows)
    pd.set_option('display.width', 250, 'display.max_columns', 40)
    print('\nRates (thick modules / month), BMs and the sheet share of REQUIRED:')
    print(summ[['cluster', 'demonstrated_pm', 'last90_pm', 'claimed_pm', 'to_build', 'pace_pm', 'stock_now',
                'pending_by_horizon', 'lag_d', 'required_thick', 'allocated_thick', 'share_before']].to_string(index=False))
    print(f'\nSplits ({" + ".join(cd["name"] for cd in cands)}); "empty" = first day without BMs at pace; '
          f'"behind" = share of on-pace assembly to {args.horizon} missed; "idle" = days below half pace / days at work; "idle_full" = modules of {args.rate} '
          f'capacity idle:')
    print(summ[['cluster', 'sheet_split', 'optimized_split', 'sheet_share', 'optimized_share',
                'none_empty', 'sheet_empty', 'optimized_empty', 'none_behind', 'sheet_behind', 'optimized_behind',
                'sheet_idle', 'optimized_idle',
                'sheet_idle_full', 'optimized_idle_full']].to_string(index=False))
    for scen in ['none', 'sheet', 'optimized']:
        worst = max(ev[scen][c]['behind'] for c in ELIGIBLE)
        print(f"  {SCEN_LABEL[scen]:24s}: worst cluster {worst:.0%} behind pace, "
              f"{sum(ev[scen][c]['missed'] for c in ELIGIBLE):.0f} on-pace modules missed")
    print(f'\nOptimized split (Advafab in gel packs of {args.pack}, HPK in whole boxes where the sizes are known):')
    for cd in cands:
        units = model.split_units[cd['name']]
        whole = [s for s, n in cd['units'] for _ in range(n)]
        lumpy = len(cd['units']) > 1 or cd['units'][0][0] > 1
        parts = [f"{LABEL[c]} {opt[cd['name']][c]}" + (f" = {describe_units(units[c])}" if lumpy else '')
                 for c in ELIGIBLE if opt[cd['name']][c]]
        size = f"{cd['size']} = {describe_units(whole)}" if lumpy else str(cd['size'])
        print(f"  {cd['name']} ({size}): {'; '.join(parts)}")
    print('\nAllocated BMs not yet at the cluster:')
    print(pend.sort_values(['status', 'expected']).to_string(index=False))
    unassigned = batches[~batches['assigned'] & (batches['date'] >= today - pd.Timedelta(days=30))]
    if len(unassigned):
        print('\nUpcoming batches without a distribution (not counted):')
        print(unassigned[['date', 'vendor', 'batch', 'expected', 'notes']].to_string(index=False))
    lm = lag_medians(lags[lags['cluster'].isin(ELIGIBLE)])
    print('\nShipping lag, days from the sheet date to the median BM arrival (batches since '
          f'{LAG_SINCE}): median [min-max] (n batches); * = fewer than 2 batches, the model uses the cluster median')
    cell = (lm['median_days'].round().astype(int).astype(str) + ' [' + lm['min_days'].astype(str) + '-'
            + lm['max_days'].astype(str) + '] (' + lm['n_batches'].astype(str) + ')'
            + np.where((lm['vendor'] != 'all') & (lm['n_batches'] < 2), '*', ''))
    tab = lm.assign(cell=cell).pivot(index='cluster', columns='vendor', values='cell').fillna('')
    print(tab.reindex(index=[c for c in ELIGIBLE if c in tab.index], columns=list(VENDOR_COLOR) + ['all'])
          .rename(index=LABEL).to_string())

    OUT_DIR.mkdir(exist_ok=True)
    summ.to_csv(OUT_DIR / 'bm_distribution_summary.csv', index=False)
    lags.assign(cluster=lags['cluster'].map(LABEL)).to_csv(OUT_DIR / 'bm_shipping_lags.csv', index=False)
    lm.assign(cluster=lm['cluster'].map(LABEL)).to_csv(OUT_DIR / 'bm_shipping_lag_medians.csv', index=False)
    plot_lags(lags, today.date())
    plot_projection(ev, cands, splits, pace, args.rate, today, horizon_days, today.date())
    print(f'\nWrote {PLOT_DIR}/bm_shipping_lag.png, {PLOT_DIR}/bm_stock_projection_{args.rate}.png, '
          f'{OUT_DIR}/bm_distribution_summary.csv, {OUT_DIR}/bm_shipping_lags.csv, '
          f'{OUT_DIR}/bm_shipping_lag_medians.csv')


if __name__ == '__main__':
    main()
