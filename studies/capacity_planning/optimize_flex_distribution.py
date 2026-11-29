"""Optimize how upcoming OS quad flex batches are split between the flex QC sites.

Chain: vendor batch -> flex QC site (Chile, Lecce, Siegen, Oklahoma, UK) -> good flexes -> module clusters,
each QC site feeding fixed clusters (QC_ROUTES; Chile -> France / CERN, Lecce -> France / Italy,
Siegen -> Germany BMBF / MPP, Oklahoma -> USA, UK -> UK).

Inputs
  Production-plan sheet: 'OS Flex by batches' (vendor -> QC site splits, TBC rows = the batches to place),
    'Flex Distribution' (claimed QC-site throughput), 'Cluster Capacity' (claimed module assembly rates)
  Flex planning sheet (FLEX_SHEET_ID): per cluster modules to assemble (the target)
  Parquets: where each flex is, whether it passed QC (PCB_READY_FOR_MODULE) or failed, module assembly dates

Model (thick = design v4 production flexes; daily steps from today to --horizon)
  QC site q: queue of flexes waiting for QC; a flex can be qualified QC_MIN_DAYS after it arrives, at most
    K_q per day ('demonstrated': better of the last two full quarters; 'claimed': the sheet maximum), and a
    yield_q share (recent batches, passed / (passed + failed)) comes out good. Good flexes are held at the
    QC site or shipped to one of its clusters, arriving after the measured lag (0 when the QC site is in the
    cluster itself: UK, Oklahoma, Siegen -> Germany BMBF).
  vendor -> QC lag: median arrival at the QC site - the batch date in the sheet, per (vendor, QC site)
  cluster: stock of good unassembled flexes at its sites, assembling min(pace, stock); pace as in
    optimize_bm_distribution (modules still to build by --end, PACE_PM, PACE_FROM, the shutdown)
  The QC sites also stop during the shutdown. Bare modules are not modelled (flexes only).

Optimization (scipy MILP): split of the --batches across QC sites (HR in packets of 50) and the routing of
  good flexes. Leximin on behind (share of on-pace assembly missed for lack of flexes), then closest to the
  sheet's tentative split. The sheet's split is scored with its own best routing.

Outputs: plots/flex_distribution/flex_stock_projection_<rate>.png, output/flex_distribution_summary.csv
Run: python3 optimize_flex_distribution.py [--batches N12b N13b HR3] [--rate demonstrated|claimed]
         [--qc-rate demonstrated|claimed] [--horizon 2027-05-31] [--offline]
"""
import argparse
import re

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq
from scipy.optimize import Bounds, LinearConstraint, milp
from scipy.sparse import coo_matrix

from optimize_bm_distribution import (ASSEMBLY_END, ELIGIBLE, EXTRA_SITES, INK, INK_MUTED, LABEL, LATE_DAYS,
                                      SCEN_LABEL, SCEN_STYLE, SHUTDOWN, STALE_DAYS, THICK_QUAD_MODULE_TYPE, _num,
                                      assembly_rates,
                                      build_pace, fetch_tab, load_components, parse_capacity, shutdown_mask)
from itkprod.clusters import institution_lookup
from itkprod.plotting import add_data_timestamp
from itkprod.paths import DATA, study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

FLEX_SHEET_ID = '1pVQqQG5Spt6cgKooN4-hEc1OCZN_pPUBepJ71moX4Hs'
TABS = {'flex_batches': 398693213, 'flex_distribution': 1548508792}
PLOT_DIR = f'{OUTPUT}/flex_distribution'

QC_SITES = ['Chile', 'Lecce', 'Siegen', 'Oklahoma', 'UK']
QC_INSTITUTIONS = {'PUC': 'Chile', 'INFN_LECCE': 'Lecce', 'SIEGEN': 'Siegen', 'OKLAHOMA': 'Oklahoma',
                   'EDI': 'UK', 'GL': 'UK', 'LIV': 'UK', 'OX': 'UK'}
QC_ONLY = {'PUC', 'INFN_LECCE'}          # QC sites that are not module sites
QC_ROUTES = {'Chile': ['PIXEL_MODULE_FRANCE', 'PIXEL_MODULE_CERN'], 'Lecce': ['PIXEL_MODULE_FRANCE', 'PIXEL_MODULE_ITALY'],
             'Siegen': ['PIXEL_MODULE_GERMANY_BMBF', 'PIXEL_MODULE_GERMANY_MPI'], 'Oklahoma': ['PIXEL_MODULE_USA'],
             'UK': ['PIXEL_MODULE_UK']}
SAME_CLUSTER = {('UK', 'PIXEL_MODULE_UK'), ('Oklahoma', 'PIXEL_MODULE_USA'), ('Siegen', 'PIXEL_MODULE_GERMANY_BMBF')}
MIN_SHIP_DAYS = 7         # QC site -> another cluster's site takes at least this (sign-off times are bulk-entered)
# QC throughput (flexes / month) that replaces both the claimed and demonstrated values. Oklahoma qualifies
# flexes as fast as ANL needs them and can easily do 100/month (user, 2026-11-17).
QC_RATE_PM = {'Oklahoma': 100}
TRANSIT_STALE_DAYS = 60   # in-transit flags older than this are taken as never closed
QC_MIN_DAYS = 14          # a flex can be qualified this many days after arriving at the QC site
VENDOR_PREFIX = {'Tecnomec-Norbit': 'N', 'NCAB-GO': 'GO', 'Yamashita-HR': 'HR'}
PACKETS = {'Yamashita-HR': 50}           # HR flexes ship in packets of 50
GOOD = {'PCB_READY_FOR_MODULE', 'PCB_RECEPTION_MODULE_SITE', 'COMPLETE'}
FAILED = {'UNHAPPY', 'PCB/GRAVEYARD'}
RECENT_BATCHES = r'^(N([7-9]|1\d)[a-z]?|HR\d|GO3)$'   # batches used for the QC yields
FLEX_SHEET_ROWS = {'CERN': 'PIXEL_MODULE_CERN', 'France': 'PIXEL_MODULE_FRANCE', 'Germany BMBF': 'PIXEL_MODULE_GERMANY_BMBF',
                   'Germany MPP': 'PIXEL_MODULE_GERMANY_MPI', 'Italy': 'PIXEL_MODULE_ITALY', 'UK': 'PIXEL_MODULE_UK',
                   'USA': 'PIXEL_MODULE_USA'}


# ---------------------------------------------------------------- sheets
def tab(name, offline, sheet_id=None, gid=None):
    from optimize_bm_distribution import SHEET_ID
    return fetch_tab(name, offline, sheet_id or SHEET_ID, TABS.get(name, gid))


def parse_flex_batches(raw):
    head = raw.index[raw[0] == 'Date'][0]
    rows = []
    for _, r in raw.loc[head + 1:].iterrows():
        if r[0] == 'TOTAL':
            break
        date = pd.to_datetime(r[0], format='%Y-%b-%d', errors='coerce')
        vendor = r[1].strip()
        if pd.isna(date) or vendor not in VENDOR_PREFIX:
            continue
        split = {q: _num(r[5 + i]) for i, q in enumerate(QC_SITES)}
        rows.append(dict(date=date, vendor=vendor, batch=r[2].strip(), size=_num(r[3]), japan=_num(r[4]),
                         notes=' '.join(v for v in r.tolist()[14:] if v).strip(), **split))
    return pd.DataFrame(rows)


def parse_qc_capacity(raw):
    """Claimed maximum throughput per QC site (flexes / month), last column of 'Qualified Flexes'."""
    start = raw.index[raw[1] == 'Qualified Flexes'][0]
    cap = {}
    for _, r in raw.loc[start:start + len(QC_SITES)].iterrows():
        if r[2] in QC_SITES:
            cap[r[2]] = _num([v for v in r.tolist() if v][-1])
    return cap


def parse_targets(raw):
    out = {}
    for _, r in raw.iterrows():
        if r[0] == 'Sum':                        # the per-cluster block ends here
            break
        if r[0] in FLEX_SHEET_ROWS:
            out[FLEX_SHEET_ROWS[r[0]]] = dict(assembled=_num(r[1]), target=_num(r[2]), at_sites=_num(r[5]),
                                              needed=_num(r[6]))
    return out


# ---------------------------------------------------------------- parquet
def _flex_batch(name):
    b = name.strip().split('_')[0] if isinstance(name, str) else ''
    return 'N4' if b.startswith('Dummybatch') else b


def load_flexes(today):
    cols = ['PCB.serialNumber', 'PCB.type_code', 'PCB.PCB_BOM_VERSION', 'PCB.PCB_DESIGN_VERSION',
            'PCB.populated_batch_number', 'PCB.currentStage_code', 'PCB.currentLocation_code',
            'PCB.hasParent_MODULE', 'PCB.stages', 'PCB.locations', 'PCB.inTransit', 'PCB.inTransitTs',
            'PCB.shipmentDestination_code']
    f = pq.read_table(f'{DATA}/df_pixel_flex.parquet', columns=cols).to_pandas()
    f = f[(f['PCB.type_code'] == 'QUAD_PCB') & f['PCB.PCB_BOM_VERSION'].str.startswith('2', na=False)
          & (f['PCB.PCB_DESIGN_VERSION'] == '4')].copy()
    f['batch'] = f['PCB.populated_batch_number'].map(_flex_batch)
    f = f[f['batch'].str.match(r'^(N\d|GO\d|HR\d)')]
    lookup = {**institution_lookup(), **EXTRA_SITES}
    rows = []
    for sn, b, cur, loc, parent, stages, locs, moving, moving_ts, dest in zip(
            f['PCB.serialNumber'], f['batch'], f['PCB.currentStage_code'], f['PCB.currentLocation_code'],
            f['PCB.hasParent_MODULE'], f['PCB.stages'], f['PCB.locations'], f['PCB.inTransit'], f['PCB.inTransitTs'],
            f['PCB.shipmentDestination_code']):
        moving = moving is True and pd.Timestamp(moving_ts).tz_localize(None) >= today - pd.Timedelta(days=TRANSIT_STALE_DAYS)
        locs = sorted((pd.Timestamp(x['dateTime']).tz_localize(None), x['institution']) for x in locs)
        st = [(pd.Timestamp(x['dateTime']).tz_localize(None), x['code']) for x in stages]
        ready = min((t for t, c in st if c == 'PCB_READY_FOR_MODULE'), default=None)
        if ready is not None:   # QC site = where the flex was when it passed QC (GO batches went via LIV)
            before = [i for t, i in locs if t <= ready]
            qc = QC_INSTITUTIONS.get(before[-1]) if before else None
        else:
            q = [i for t, i in locs if i in QC_INSTITUTIONS]
            qc = QC_INSTITUTIONS[q[-1]] if q else None
            if moving and dest in QC_INSTITUTIONS:   # on its way to a QC site: not there yet
                qc = QC_INSTITUTIONS[dest]
        arr = min((t for t, i in locs if QC_INSTITUTIONS.get(i) == qc), default=pd.NaT)
        ship = [(t, lookup.get(i)) for t, i in locs if ready is not None and t >= ready and i not in QC_ONLY
                and lookup.get(i) in ELIGIBLE]
        rows.append(dict(sn=sn, batch=b, qc=qc, qc_arrival=arr, ready=ready if ready is not None else pd.NaT,
                         failed=cur in FAILED or any(c == 'PCB/GRAVEYARD' for _, c in st), stage=cur, loc=loc,
                         loc_cluster=lookup.get(loc), assembled=isinstance(parent, str),
                         site_arrival=ship[0][0] if ship else pd.NaT, site_cluster=ship[0][1] if ship else None,
                         in_transit=moving, dest=dest if moving else None,
                         dest_cluster=lookup.get(dest) if moving and dest not in QC_ONLY else None))
    return pd.DataFrame(rows)


# ---------------------------------------------------------------- measurements
def measure(fl, batches, today):
    # yield: passed QC and not lost before assembly / (that + failed); flexes still waiting do not count
    rec = fl[fl['batch'].str.match(RECENT_BATCHES) & fl['qc'].notna()]
    ok = rec['ready'].notna() & (rec['assembled'] | ~rec['failed'])
    bad = rec['failed'] & ~rec['assembled']
    yld = (ok.groupby(rec['qc']).sum() / (ok | bad).groupby(rec['qc']).sum()).to_dict()
    # vendor -> QC site lag per (vendor, QC site)
    lag_rows = []
    for _, b in batches.iterrows():
        for q in QC_SITES:
            t = fl.loc[(fl['batch'] == b['batch']) & (fl['qc'] == q), 'qc_arrival'].dropna()
            if b[q] > 0 and len(t) >= 5:
                lag_rows.append(dict(vendor=b['vendor'], batch=b['batch'], qc=q, n=len(t),
                                     lag_days=(t.median() - b['date']).days))
    lags = pd.DataFrame(lag_rows)
    ship = fl.dropna(subset=['site_arrival', 'ready'])
    ship = ship[ship['ready'] >= today - pd.Timedelta(days=365)]
    ship_lag = ((ship['site_arrival'] - ship['ready']).dt.days.groupby([ship['qc'], ship['site_cluster']]).median()
                .to_dict())
    # QC throughput: better of the last two full quarters (passed + failed QC per month)
    q_end = today.to_period('Q').start_time
    done = fl.assign(t=fl['ready'])
    cap = {}
    for q in QC_SITES:
        t = done.loc[done['qc'] == q, 't'].dropna()
        cap[q] = max(((t >= q_end - pd.DateOffset(months=m + 3)) & (t < q_end - pd.DateOffset(months=m))).sum() / 3
                     for m in (0, 3)) / max(yld.get(q, 1), 0.3)
    return yld, lags, ship_lag, cap


def vendor_lag(lags, vendor, q):
    sel = lags[(lags['vendor'] == vendor) & (lags['qc'] == q)]
    if len(sel) >= 2:
        return float(sel['lag_days'].median())
    sel = lags[lags['qc'] == q]
    return float(sel['lag_days'].median()) if len(sel) else float(lags['lag_days'].median())


def route_lag(ship_lag, q, c):
    if (q, c) in SAME_CLUSTER:
        return 0
    return int(max(ship_lag.get((q, c), MIN_SHIP_DAYS), MIN_SHIP_DAYS))


# ---------------------------------------------------------------- state
def current_state(fl):
    """Good flexes at each cluster, good held / waiting at each QC site, and good flexes in transit to a cluster."""
    moving = fl[fl['in_transit'] & ~fl['assembled'] & ~fl['failed'] & (fl['stage'].isin(GOOD) | fl['ready'].notna())]
    incoming = moving['dest_cluster'].value_counts().reindex(ELIGIBLE, fill_value=0).astype(int).to_dict()
    open_ = fl[~fl['assembled'] & ~fl['failed'] & ~fl['in_transit']]
    good = open_['stage'].isin(GOOD) | open_['ready'].notna()
    stock = {c: int((good & open_['loc_cluster'].eq(c) & ~open_['loc'].isin(QC_ONLY)).sum()) for c in ELIGIBLE}
    pool = {q: int((good & open_['loc'].map(QC_INSTITUTIONS).eq(q) & open_['loc'].isin(QC_ONLY)).sum())
            for q in QC_SITES}
    queue = {q: int((~good & open_['loc'].map(QC_INSTITUTIONS).eq(q)).sum()) for q in QC_SITES}
    return stock, pool, queue, incoming


def pending(batches, fl, lags, today, T, skip):
    """Allocated flexes not yet at their QC site: arrivals per QC site per day, and a table."""
    arr = {q: np.zeros(T) for q in QC_SITES}
    rows = []
    for i, b in batches.iterrows():
        if i in skip:
            continue
        for q in QC_SITES:
            if b[q] <= 0:
                continue
            # arrived = has been at the QC site (incl. flexes since shipped on); flexes still travelling there are not
            got = int(((fl['batch'] == b['batch']) & (fl['qc'] == q) & fl['qc_arrival'].notna()).sum())
            todo = int(b[q]) - got
            if todo <= 0:
                continue
            exp = b['date'] + pd.Timedelta(days=vendor_lag(lags, b['vendor'], q))
            status = 'in transit'
            if exp < today - pd.Timedelta(days=STALE_DAYS):
                status = 'stale (ignored)'
            elif exp < today + pd.Timedelta(days=LATE_DAYS):
                exp, status = today + pd.Timedelta(days=LATE_DAYS), 'overdue'
            rows.append(dict(batch=b['batch'], qc=q, sheet=int(b[q]), at_qc=got, pending=todo, expected=exp.date(),
                             status=status))
            if status != 'stale (ignored)' and (exp - today).days < T:
                arr[q][(exp - today).days] += todo
    return arr, pd.DataFrame(rows)


# ---------------------------------------------------------------- MILP
class FlexModel:
    """Variables: per candidate batch b and QC site q, packets y[b,q] and remainder z[b,q] (x = pack*y + rem*z);
    per QC site queue Q, processed P, good held G; per route ship Y; per cluster stock S, assembled A, behind;
    dev[b,q] >= |x - sheet|."""

    def __init__(self, cands, arrivals, queue0, pool0, stock0, yld, cap_q, routes, pace, sheet, fixed_split=None,
                 incoming=None):
        T = len(next(iter(pace.values())))
        Q, C, R, B = QC_SITES, ELIGIBLE, routes, cands
        self.T, self.cands = T, cands
        idx, n = {}, 0

        def block(name, size):
            nonlocal n
            idx[name] = n
            n += size
        block('y', len(B) * len(Q))
        block('z', len(B) * len(Q))
        for k in ('Q', 'P', 'G'):
            block(k, len(Q) * T)
        block('Y', len(R) * T)
        for k in ('S', 'A'):
            block(k, len(C) * T)
        block('beh', len(C))
        block('dev', len(B) * len(Q))
        block('u', 1)
        self.idx, self.n = idx, n
        lo, hi = np.zeros(n), np.full(n, np.inf)
        integ = np.zeros(n)
        bq = lambda b, q: b * len(Q) + q                           # noqa: E731
        self.bq = bq
        for b, cd in enumerate(B):            # only packets are integer; single flexes are rounded at the end
            if cd['pack'] > 1 and fixed_split is None:
                integ[[idx['y'] + bq(b, q) for q in range(len(Q))] + [idx['z'] + bq(b, q) for q in range(len(Q))]] = 1
        for b, cd in enumerate(B):
            for q in range(len(Q)):
                if fixed_split is not None:
                    v = fixed_split[cd['name']].get(Q[q], 0)
                    lo[idx['y'] + bq(b, q)] = hi[idx['y'] + bq(b, q)] = v
                    hi[idx['z'] + bq(b, q)] = 0
                else:
                    hi[idx['y'] + bq(b, q)] = cd['size'] // cd['pack']
                    hi[idx['z'] + bq(b, q)] = 1 if cd['size'] % cd['pack'] else 0
        for q, qs in enumerate(Q):
            hi[idx['P'] + q * T:idx['P'] + (q + 1) * T] = cap_q[qs]
        for c, cl in enumerate(C):
            hi[idx['A'] + c * T:idx['A'] + (c + 1) * T] = pace[cl]
        hi[idx['beh']:idx['beh'] + len(C)] = 1
        hi[idx['u']] = 1
        rows, cols, vals, lb, ub = [], [], [], [], []
        r = 0

        def add(entries, lo_, hi_):
            nonlocal r
            for j, v in entries:
                rows.append(r), cols.append(j), vals.append(v)
            lb.append(lo_), ub.append(hi_)
            r += 1

        def xterms(b, q, sign=1):
            cd = B[b]
            pk = 1 if fixed_split is not None else cd['pack']
            return [(idx['y'] + bq(b, q), sign * pk), (idx['z'] + bq(b, q), sign * (cd['size'] % cd['pack']))]
        for q, qs in enumerate(Q):
            for t in range(T):
                e = [(idx['Q'] + q * T + t, 1), (idx['P'] + q * T + t, 1)]
                if t:
                    e.append((idx['Q'] + q * T + t - 1, -1))
                for b, cd in enumerate(B):
                    if cd['arrive'][qs] == t:
                        e += xterms(b, q, -1)
                v = arrivals[qs][t] + (queue0[qs] if t == 0 else 0)
                add(e, v, v)
                e = [(idx['G'] + q * T + t, 1), (idx['P'] + q * T + t, -yld[qs])]
                if t:
                    e.append((idx['G'] + q * T + t - 1, -1))
                e += [(idx['Y'] + k * T + t, 1) for k, (rq, _, _) in enumerate(R) if rq == qs]
                v = pool0[qs] if t == 0 else 0
                add(e, v, v)
        for c, cl in enumerate(C):
            for t in range(T):
                e = [(idx['S'] + c * T + t, 1), (idx['A'] + c * T + t, 1)]
                if t:
                    e.append((idx['S'] + c * T + t - 1, -1))
                e += [(idx['Y'] + k * T + t - lag, -1) for k, (_, rc, lag) in enumerate(R) if rc == cl and t - lag >= 0]
                v = (stock0[cl] if t == 0 else 0) + (incoming[cl] if incoming and t == LATE_DAYS else 0)
                add(e, v, v)
            tot = pace[cl].sum()
            add([(idx['A'] + c * T + t, 1) for t in range(T)] + [(idx['beh'] + c, tot)], tot, tot)
        for b, cd in enumerate(B):
            add(sum((xterms(b, q) for q in range(len(Q))), []), cd['size'], cd['size'])
            if fixed_split is None:
                add([(idx['z'] + bq(b, q), 1) for q in range(len(Q))], *(2 * [1 if cd['size'] % cd['pack'] else 0]))
            for q, qs in enumerate(Q):
                s0 = sheet[cd['name']].get(qs, 0)
                add([(idx['dev'] + bq(b, q), 1)] + xterms(b, q, -1), -s0, np.inf)
                add([(idx['dev'] + bq(b, q), 1)] + xterms(b, q, 1), s0, np.inf)
        self.A = coo_matrix((vals, (rows, cols)), shape=(r, n)).tocsr()
        self.lb, self.ub, self.lo, self.hi, self.integ = lb, ub, lo, hi, integ
        self.fixed_split = fixed_split

    def solve(self, obj, behind_max):
        C = len(ELIGIBLE)
        rows, cols, vals, ub = [], [], [], []
        for c in range(C):
            rows.append(c), cols.append(self.idx['beh'] + c), vals.append(1)
            if behind_max[c] is None:
                rows.append(c), cols.append(self.idx['u']), vals.append(-1)
                ub.append(0)
            else:
                ub.append(behind_max[c])
        extra = LinearConstraint(coo_matrix((vals, (rows, cols)), shape=(C, self.n)).tocsr(), -np.inf, ub)
        res = milp(obj, integrality=self.integ, bounds=Bounds(self.lo, self.hi),
                   constraints=[LinearConstraint(self.A, self.lb, self.ub), extra], options=dict(time_limit=120))
        if res.x is None:
            raise RuntimeError(f'MILP failed: {res.message}')
        if res.status != 0:
            print(f'  MILP: {res.message}')
        return res.x

    def leximin(self, tol):
        C = len(ELIGIBLE)
        fixed = [None] * C
        while any(f is None for f in fixed):
            obj = np.zeros(self.n)
            obj[self.idx['u']] = 1
            u = self.solve(obj, fixed)[self.idx['u']]
            limit = [f if f is not None else u + tol for f in fixed]
            newly = []
            for c in range(C):
                if fixed[c] is None:
                    obj = np.zeros(self.n)
                    obj[self.idx['beh'] + c] = 1
                    if self.solve(obj, limit)[self.idx['beh'] + c] >= u - 1e-6:
                        newly.append(c)
            for c in newly or [c for c in range(C) if fixed[c] is None]:
                fixed[c] = u + tol
        obj = np.zeros(self.n)
        obj[self.idx['dev']:self.idx['dev'] + len(self.cands) * len(QC_SITES)] = 1
        obj[self.idx['Y']:self.idx['S']] = 1e-4                   # no needless shipping
        return self.solution(self.solve(obj, fixed))

    def solution(self, x):
        T, idx = self.T, self.idx
        split = {}
        for b, cd in enumerate(self.cands):
            pk = 1 if self.fixed_split is not None else cd['pack']
            v = np.array([x[idx['y'] + self.bq(b, i)] * pk + x[idx['z'] + self.bq(b, i)] * (cd['size'] % cd['pack'])
                          for i in range(len(QC_SITES))])
            n = np.floor(v + 1e-6).astype(int)                     # largest remainder keeps the batch total
            for i in np.argsort(-(v - n))[:int(round(v.sum())) - n.sum()]:
                n[i] += 1
            split[cd['name']] = dict(zip(QC_SITES, n.tolist()))
        per = {cl: dict(stock=x[idx['S'] + c * T:idx['S'] + (c + 1) * T], assembled=x[idx['A'] + c * T:idx['A'] + (c + 1) * T],
                        behind=x[idx['beh'] + c]) for c, cl in enumerate(ELIGIBLE)}
        return split, per, x


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser(description=__doc__.split('\n')[0])
    ap.add_argument('--batches', nargs='*', default=None, help="flex batches to place (default: rows noted 'TBC')")
    ap.add_argument('--rate', choices=['demonstrated', 'claimed'], default='demonstrated', help='module assembly rate')
    ap.add_argument('--qc-rate', choices=['demonstrated', 'claimed'], default='claimed', help='QC-site throughput')
    ap.add_argument('--horizon', default='2027-05-31', help='the new flex order (1000/month from end of Feb) is not modelled')
    ap.add_argument('--end', default=ASSEMBLY_END)
    ap.add_argument('--shutdown', default=SHUTDOWN)
    ap.add_argument('--tol', type=float, default=0.01)
    ap.add_argument('--offline', action='store_true')
    args = ap.parse_args()

    batches = parse_flex_batches(tab('flex_batches', args.offline))
    qc_claimed = parse_qc_capacity(tab('flex_distribution', args.offline))
    targets = parse_targets(tab('flex_targets', args.offline, FLEX_SHEET_ID, 0))
    capacity = parse_capacity(fetch_tab('capacity', args.offline))
    mods, _, today = load_components()
    fl = load_flexes(today)
    T = (pd.Timestamp(args.horizon) - today).days + 1
    days_left = (pd.Timestamp(args.end) - today).days + 1
    days = pd.date_range(today, periods=T)

    yld, lags, ship_lag, qc_demo = measure(fl, batches, today)
    off = shutdown_mask(args.shutdown, today, T)
    qc_pm = {**(qc_claimed if args.qc_rate == 'claimed' else qc_demo), **QC_RATE_PM}
    cap_q = {q: np.where(off, 0.0, qc_pm[q] * 12 / 365.25) for q in QC_SITES}
    routes = [(q, c, route_lag(ship_lag, q, c)) for q in QC_SITES for c in QC_ROUTES[q]]

    names = args.batches if args.batches is not None else batches.loc[batches['notes'].str.fullmatch('TBC'), 'batch'].tolist()
    cand_idx = [batches.index[batches['batch'] == nm][0] for nm in names]
    cands, sheet = [], {}
    for i in cand_idx:
        b = batches.loc[i]
        size = int(b['size'] - b['japan'])
        arrive = {q: max(int((b['date'] + pd.Timedelta(days=vendor_lag(lags, b['vendor'], q)) - today).days), LATE_DAYS)
                  + QC_MIN_DAYS for q in QC_SITES}
        cands.append(dict(name=b['batch'], size=size, pack=PACKETS.get(b['vendor'], 1), arrive=arrive, date=b['date']))
        sheet[b['batch']] = {q: int(b[q]) for q in QC_SITES if b[q] > 0}
    arrivals, pend = pending(batches, fl, lags, today, T, set(cand_idx))
    arrivals = {q: np.concatenate([np.zeros(QC_MIN_DAYS), a])[:T] for q, a in arrivals.items()}
    stock0, pool0, queue0, incoming = current_state(fl)

    thick = mods[mods['MODULE.type_code'] == THICK_QUAD_MODULE_TYPE]       # not L1 quads or triplets
    assembled = thick['MODULE.cluster_code'].value_counts().to_dict()
    to_build = {c: max(targets[c]['target'] - assembled.get(c, 0), 0) for c in ELIGIBLE}
    rates = assembly_rates(mods, today, capacity, T)
    rate, pace = build_pace(rates, args.rate, to_build, today, T, days_left, args.shutdown)

    common = (cands, arrivals, queue0, pool0, stock0, yld, cap_q, routes, pace, sheet)
    res = {'optimized': FlexModel(*common, incoming=incoming).leximin(args.tol),
           'sheet': FlexModel(*common, fixed_split=sheet, incoming=incoming).leximin(args.tol)}
    res['none'] = FlexModel([], arrivals, queue0, pool0, stock0, yld, cap_q, routes, pace, {},
                            incoming=incoming).leximin(args.tol)

    # ---- report
    print(f'\nData {today.date()}; projection to {args.horizon}; module pace capped at the {args.rate} rate; '
          f'QC throughput {args.qc_rate}')
    print('\nCross-check with the flex planning sheet (thick quads):')
    chk = pd.DataFrame([dict(cluster=LABEL[c], sheet_assembled=int(targets[c]['assembled']), db_assembled=assembled.get(c, 0),
                             target=int(targets[c]['target']), sheet_flexes_at_sites=int(targets[c]['at_sites']),
                             db_good_flexes_at_sites=stock0[c],
                             db_still_needed=int(max(to_build[c] - stock0[c], 0)), sheet_still_needed=int(targets[c]['needed']))
                        for c in ELIGIBLE])
    print(chk.to_string(index=False))
    print('\nQC sites:')
    qtab = pd.DataFrame([dict(qc=q, yield_recent=f'{yld.get(q, np.nan):.0%}', qc_claimed_pm=qc_claimed.get(q),
                              qc_demonstrated_pm=round(qc_demo[q]), waiting_qc=queue0[q], good_held=pool0[q],
                              pending_by_horizon=int(arrivals[q].sum()),
                              vendor_lag_d={v: vendor_lag(lags, v, q) for v in ['Tecnomec-Norbit', 'Yamashita-HR']},
                              routes=', '.join(f'{LABEL[c]} {lag} d' for rq, c, lag in routes if rq == q))
                         for q in QC_SITES])
    print(qtab.to_string(index=False))
    print('\nGood flexes in transit to a cluster (arrive in LATE_DAYS): '
          + ', '.join(f'{LABEL[c]} {n}' for c, n in incoming.items() if n))
    print('\nFlexes at the flex QC sites now (for the planning sheet): waiting for QC + passed and not yet shipped')
    for q in QC_SITES:
        print(f'  {q:8s} {queue0[q] + pool0[q]:5d} = {queue0[q]} waiting QC + {pool0[q]} good held'
              f'   (+{int(arrivals[q].sum())} allocated, still to arrive)')
    print('\nCandidate batches (QC-ready day = sheet date + vendor lag + QC_MIN_DAYS):')
    for cd in cands:
        print(f"  {cd['name']}: {cd['size']} flexes, sheet date {cd['date'].date()}; "
              + ', '.join(f"{q} {(today + pd.Timedelta(days=cd['arrive'][q])).strftime('%d %b')}" for q in QC_SITES))
    rows = []
    for c in ELIGIBLE:
        row = dict(cluster=LABEL[c], pace_pm=round(pace[c][days >= '2027-01-04'][:30].sum()) if pace[c].sum() else 0,
                   to_build=to_build[c], stock_now=stock0[c])
        for scen in ['none', 'sheet', 'optimized']:
            per = res[scen][1][c]
            short = (per['assembled'] < 0.5 * pace[c]) & (pace[c] > 0)
            row[f'{scen}_behind'] = f"{per['behind']:.0%}"
            row[f'{scen}_idle'] = f'{int(short.sum())}/{int((pace[c] > 0).sum())}'
        rows.append(row)
    summ = pd.DataFrame(rows)
    print(f'\nClusters: "behind" = share of on-pace assembly to {args.horizon} missed for lack of good flexes; '
          '"idle" = days below half pace / days at work')
    print(summ.to_string(index=False))
    for scen in ['none', 'sheet', 'optimized']:
        worst = max(res[scen][1][c]['behind'] for c in ELIGIBLE)
        print(f'  {SCEN_LABEL[scen]:24s}: worst cluster {worst:.0%} behind pace')
    print('\nSplit across QC sites (sheet -> optimized):')
    for cd in cands:
        print(f"  {cd['name']} ({cd['size']}): " + '; '.join(
            f"{q} {sheet[cd['name']].get(q, 0)} -> {res['optimized'][0][cd['name']][q]}" for q in QC_SITES
            if sheet[cd['name']].get(q, 0) or res['optimized'][0][cd['name']][q]))
    print('\nGood flexes shipped per route by the horizon (optimized):')
    m = FlexModel(*common)
    xs = res['optimized'][2]
    for k, (q, c, lag) in enumerate(routes):
        print(f"  {q:8s} -> {LABEL[c]:13s} {xs[m.idx['Y'] + k * T:m.idx['Y'] + (k + 1) * T].sum():6.0f}")
    print('\nAllocated flexes not yet at their QC site:')
    print(pend.sort_values(['status', 'expected']).to_string(index=False))

    summ.to_csv(f'{OUTPUT}/flex_distribution_summary.csv', index=False)
    chk.to_csv(f'{OUTPUT}/flex_sheet_crosscheck.csv', index=False)
    plot(res, pace, days, args, today)
    print(f'\nWrote {PLOT_DIR}/flex_stock_projection_{args.rate}.png, output/flex_distribution_summary.csv, '
          f'{OUTPUT}/flex_sheet_crosscheck.csv')


def plot(res, pace, days, args, today):
    import os
    os.makedirs(PLOT_DIR, exist_ok=True)
    fig, axes = plt.subplots(2, 4, figsize=(16, 7.5), sharex=True)
    for ax, cl in zip(axes.flat, ELIGIBLE):
        for scen in ['none', 'sheet', 'optimized']:
            ax.plot(days, res[scen][1][cl]['stock'], label=SCEN_LABEL[scen], **SCEN_STYLE[scen])
        ax.set_title(f"{LABEL[cl]}", loc='left', fontsize=12, color=INK)
        ax.text(0.98, 0.95, f"sheet {res['sheet'][1][cl]['behind']:.0%} behind\n"
                            f"optimized {res['optimized'][1][cl]['behind']:.0%} behind",
                transform=ax.transAxes, ha='right', va='top', fontsize=9, color=INK_MUTED,
                bbox=dict(facecolor='white', edgecolor='none', alpha=0.85, pad=2))
        ax.set_ylim(bottom=0)
        ax.tick_params(axis='x', rotation=45)
    axes.flat[-1].axis('off')
    h, lab = axes.flat[0].get_legend_handles_labels()
    axes.flat[-1].legend(h, lab, loc='center', frameon=False, fontsize=11,
                         title='Good unassembled flexes at the cluster,\nassembling at pace\n'
                               '"behind" = share of on-pace assembly\nmissed for lack of flexes')
    fig.suptitle('Flex stock projection: TBC flex batches', x=0.01, ha='left', fontsize=15, color=INK)
    fig.tight_layout()
    add_data_timestamp(fig, today.date())
    fig.savefig(f'{PLOT_DIR}/flex_stock_projection_{args.rate}.png')
    plt.close(fig)


if __name__ == '__main__':
    main()
