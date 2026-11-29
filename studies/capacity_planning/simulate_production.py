"""Cluster production simulation, calibrated from test-level timestamps (quad modules).

Clusters (CLUSTERS below):
  UK   GL, LIV and OX each assemble, bond, test (INITIAL_WARM, POST_PARYLENE_WARM, thermal
       cycling, FINAL_WARM, FINAL_COLD) their own modules; Liverpool coats parylene for GL and
       LIV (OX coats separately). Route = the module's home institution.
  USA  ANL assembles, bonds, tests INITIAL_WARM and coats; modules then go to ANL, UCSC or LBNL
       for thermal cycling and FINAL_WARM / FINAL_COLD (UCSC and LBNL first run a post-parylene
       warm reception test). Route = the downstream site. USA only ramped up in 2026, so it is
       calibrated over 6 months; the UK over 12.

Model: a daily-step simulation of a chain of stations, one per step and site (assembly,
bonding, INITIAL_WARM, masking, coating, unmasking, shipping, post-parylene warm, thermal
cycling, FINAL_WARM, FINAL_COLD). Stage sign-offs are entered in bulk and are not used: every
station is timed from its own test / process record (see build_timeline). Two kinds:

  session  a step the site schedules itself. On a weekday it works with probability p
           (weekend: p_weekend) = working days / days with >= 1 module waiting, and on a
           working day it processes up to K modules, K drawn from its working-day counts
           (the simulator processes min(K, modules waiting)). p and K absorb staff time,
           setups and batching, so they are calibrated, not assumed. A day that left modules
           waiting shows the capacity (K = its count); a day that cleared the queue only shows
           demand, so it gets K = max(count, the station's 90th-percentile day).
  follow   a step that normally follows the previous one closely (75% of gaps <= 2 days,
           e.g. thermal cycling -> FINAL_WARM -> FINAL_COLD on the same setup). It takes the
           observed gap (sampled) instead of an independent wait, so back-to-back steps do not
           chain random waits. Its capacity is that of the session station heading the block.

A module takes the observed start -> end time at each station, fails out with the observed
fraction (last stage UNHAPPY / GRAVEYARD, nothing done after this station), and steps with
too few records in the window (< MIN_EVENTS) are left out of that route.

QC scenarios (Scenario) act on stages:
  drop_tests  {ETEST stage: [tests] | 'all'}: the session station heading each block that runs
              that stage gets K x (block test time / remaining test time), with per-test
              MEASUREMENT_DURATION at that site; 'all' also removes the step itself
  skip        stage tags or station names bypassed;  sample {stage tag: fraction tested}
  p_scale / k_scale  {station or stage tag: factor};  routes: override the split (USA)
Supply: the actual kit arrivals (replay of the calibration window, to validate) or kits
always waiting (fully stocked, the maximum rate), or a fixed rate (time to completion).

Outputs (plots/sim/), per cluster <c> = uk / usa:
  <c>_validation.png        replay: FINAL_COLD completions per month and time to completion
  <c>_stage_validation.png  replay per step: modules per month and median wait, sim vs actual
  <c>_scenarios.png         maximum rate and time to completion per QC scenario
  <c>_queues.png            where modules wait, per scenario
and output/sim_<c>_stations.csv, output/sim_<c>_stage_validation.csv, output/sim_<c>_scenarios.csv.
Run: python3 simulate_production.py [uk|usa ...]   (SIM_RUNS=n to change the number of runs)
"""
import copy
import heapq
import json
import itertools
import multiprocessing as mp
import pickle
import re
import os
import sys
from collections import deque

import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import pyarrow.parquet as pq

import analyze_etest_durations as E
from analyze_stage_durations import BLUE, INK, INK_MUTED, ORANGE
from itkprod.clusters import apply_cern_japan_cluster
from itkprod.components import filter_components, load_data
from itkprod.plotting import add_data_timestamp
from itkprod.paths import DATA, METADATA, study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

PARQUET = f"{DATA}/df_pixel_modules.parquet"
OUT_DIR = f"{OUTPUT}/sim"
N_RUNS = int(os.environ.get('SIM_RUNS', 100))
SIM_MONTHS = 12        # length of constant-supply runs (after a 90-day warm-up)
WARMUP_DAYS = 90
LOAD_FRAC = 1.1       # fixed-supply scenario check: supply at this multiple of the cluster's baseline maximum
MIN_EVENTS = 10        # steps with fewer records in the window are left out of the route
STOCK_TOPUP = 30       # fully stocked: kits kept waiting per route
SEGMENT_MONTHS = int(os.environ.get('SIM_SEGMENT_MONTHS', 3))  # calibration period length inside the window
WORKERS = int(os.environ.get('SIM_WORKERS', os.cpu_count() or 1))   # parallel runs
TUNE_RUNS = int(os.environ.get('SIM_TUNE_RUNS', 40))   # runs per wait-matching iteration (median waits are
                                                     # whole days, so few runs give noisy factors)
TUNE_SEED = int(os.environ.get('SIM_TUNE_SEED', 5))
TUNE_ITERS = int(os.environ.get('SIM_TUNE_ITERS', 4))  # wait-matching iterations (0 = off)
FOLLOW_GAP_D = 2.0      # a step is 'follow' if 75% of its gaps to the previous step are within this
FALLBACK_AGREE = 0.6   # sign-off fallback needs this share of sign-offs within 2 days of the record
GREEN, RED = '#1baf7a', '#e34948'
WEEKDAYS_PM, WEEKENDS_PM = 21.74, 8.70

STAGE_ORDER = ['assembly', 'wirebond', 'iw', 'mask', 'coat', 'unmask', 'ship', 'ppw', 'tc', 'fw', 'fc']
STAGE_LABEL = {'assembly': 'assembly', 'wirebond': 'wirebonding', 'iw': 'INITIAL WARM', 'mask': 'parylene masking',
               'coat': 'parylene coating', 'unmask': 'parylene unmasking', 'ship': 'shipping',
               'ppw': 'post-parylene warm', 'tc': 'thermal cycling', 'fw': 'FINAL WARM', 'fc': 'FINAL COLD'}
VALIDATE = ['assembly', 'wirebond', 'iw', 'mask', 'unmask', 'tc', 'fw', 'fc']
FULL_ELEC = ['ADC_CALIBRATION', 'ANALOG_READBACK', 'DATA_TRANSMISSION', 'LP_MODE', 'MIN_HEALTH_TEST',
             'PIXEL_FAILURE_ANALYSIS', 'SLDO', 'TUNING', 'VCAL_CALIBRATION']   # everything except IV


def st(site, stage, prev, start, end, etest=None):
    return {'site': site, 'stage': stage, 'prev': prev, 'start': start, 'end': end, 'etest': etest}


def _chain(x, site, coat_station):
    """The per-site chain shared by the UK sites."""
    return {
        f'{x}_assembly': st(site, 'assembly', ['arrive'], 'glue', 'glue'),
        f'{x}_wirebond': st(site, 'wirebond', ['glue', 'arrive'], 'wb', 'wb'),
        f'{x}_iw': st(site, 'iw', ['wb', 'glue'], 'iw_start', 'iw_end', 'INITIAL_WARM'),
        f'{x}_mask': st(site, 'mask', ['iw_end', 'wb'], 'mask', 'mask'),
        coat_station: st('LIV' if coat_station == 'LIV_coat' else site, 'coat', ['mask', 'iw_end'], 'coat', 'coat'),
        f'{x}_unmask': st(site, 'unmask', ['coat', 'mask'], 'unmask', 'unmask'),
        f'{x}_ppw': st(site, 'ppw', ['unmask', 'coat'], 'ppw_start', 'ppw_end', 'POST_PARYLENE_WARM'),
        f'{x}_tc': st(site, 'tc', ['ppw_end', 'unmask', 'coat'], 'tc_start', 'tc_end'),
        f'{x}_fw': st(site, 'fw', ['tc_end', 'ppw_end'], 'fw_start', 'fw_end', 'FINAL_WARM'),
        f'{x}_fc': st(site, 'fc', ['fw_end', 'tc_end'], 'fc_start', 'fc_end', 'FINAL_COLD'),
    }


UK_STATIONS = {}
for _x, _coat in (('GL', 'LIV_coat'), ('LIV', 'LIV_coat'), ('OX', 'OX_coat')):
    UK_STATIONS.update(_chain(_x, _x, _coat))
USA_COMMON = {
    'ANL_assembly': st('ANL', 'assembly', ['arrive'], 'glue', 'glue'),
    'ANL_wirebond': st('ANL', 'wirebond', ['glue', 'arrive'], 'wb', 'wb'),
    'ANL_iw': st('ANL', 'iw', ['wb', 'glue'], 'iw_start', 'iw_end', 'INITIAL_WARM'),
    'ANL_mask': st('ANL', 'mask', ['iw_end', 'wb'], 'mask', 'mask'),
    'ANL_coat': st('ANL', 'coat', ['mask', 'iw_end'], 'coat', 'coat'),
    'ANL_unmask': st('ANL', 'unmask', ['coat', 'mask'], 'unmask', 'unmask'),
}
USA_STATIONS = dict(USA_COMMON)
USA_STATIONS.update({
    'ANL_tc': st('ANL', 'tc', ['unmask', 'coat'], 'tc_start', 'tc_end'),
    'ANL_fw': st('ANL', 'fw', ['tc_end'], 'fw_start', 'fw_end', 'FINAL_WARM'),
    'ANL_fc': st('ANL', 'fc', ['fw_end', 'tc_end'], 'fc_start', 'fc_end', 'FINAL_COLD'),
})
for _x in ('UCSC', 'LBNL'):
    USA_STATIONS.update({
        f'{_x}_ship': st('ANL', 'ship', ['unmask', 'coat'], 'ship_arrive', 'ship_arrive'),
        f'{_x}_ppw': st(_x, 'ppw', ['ship_arrive', 'unmask'], 'ppw_start', 'ppw_end', 'POST_PARYLENE_WARM'),
        f'{_x}_tc': st(_x, 'tc', ['ppw_end', 'ship_arrive'], 'tc_start', 'tc_end'),
        f'{_x}_fw': st(_x, 'fw', ['tc_end', 'ppw_end'], 'fw_start', 'fw_end', 'FINAL_WARM'),
        f'{_x}_fc': st(_x, 'fc', ['fw_end', 'tc_end'], 'fc_start', 'fc_end', 'FINAL_COLD'),
    })


class Scenario:
    """assembly: 'free' = sites assemble on any working day when bare modules are there (assembly keeps up; the
    demonstrated pace may just follow testing), 'demonstrated' = assembly keeps its calibrated pace."""
    def __init__(self, name, skip=(), drop_tests=None, sample=None, k_scale=None, p_scale=None, routes=None,
                 assembly='free', alt=None, cluster_alt=True):
        """alt: {station: (other station, max waiting)}: a module due at `station` goes to the other one while
        fewer than max modules wait there (e.g. a second coater with a monthly batch)."""
        self.alt = alt or {}
        self.cluster_alt = cluster_alt     # False: leave out the cluster's own alternative stations (cfg['alt'])
        self.name, self.skip = name, set(skip)
        self.drop_tests, self.sample = drop_tests or {}, sample or {}
        self.k_scale, self.p_scale, self.routes = k_scale or {}, dict(p_scale or {}), routes
        self.assembly = assembly
        if assembly == 'free':
            self.p_scale.setdefault('assembly', 10.0)    # working-day rate is capped at 1

    def skipped(self, name, spec):
        return name in self.skip or spec['stage'] in self.skip or self.drop_tests.get(spec['etest']) == 'all'

    def dropped(self, key):
        stage, test = key.split(':')
        d = self.drop_tests.get(stage)
        return d == 'all' or (d is not None and test in d)

    def scale(self, d, name, spec):
        return d.get(name, d.get(spec['stage'], 1.0))


# Skipping FINAL WARM frees warm-stand and person time at each site that does it. Reused at the same site, on the
# step that limits it most among: (stands) INITIAL WARM / post-parylene warm on the same warm stands; (people) also
# parylene masking / unmasking. Freed hours = FINAL WARM best-30-day rate x (FINAL WARM active time + warm-stand
# changeover); gain = freed hours / the target step's hours per module. See reuse_factors().
REUSE_STANDS = 'skip FINAL WARM, freed stand time to INITIAL WARM / post-parylene warm'
REUSE_PEOPLE = 'skip FINAL WARM, freed time also to (un)masking'
HANDLING_H = {'mask': 0.5, 'unmask': 0.3}   # assumed person-hours per module (records give no reliable figure)
REPLAY = Scenario('replay', assembly='demonstrated', cluster_alt=False)   # history: no new practices   # what happened: replay and wait-matching
COMMON_SCENARIOS = [
    Scenario('baseline'),
    Scenario('baseline, assembly at demonstrated pace', assembly='demonstrated'),
    Scenario('skip FINAL WARM', drop_tests={'FINAL_WARM': 'all'}),
    Scenario(REUSE_STANDS, drop_tests={'FINAL_WARM': 'all'}),
    Scenario(REUSE_PEOPLE, drop_tests={'FINAL_WARM': 'all'}),
    Scenario('IV-only FINAL WARM', drop_tests={'FINAL_WARM': FULL_ELEC}),
    Scenario('FINAL COLD without pixel failure analysis', drop_tests={'FINAL_COLD': ['PIXEL_FAILURE_ANALYSIS']}),
    Scenario('IV-only INITIAL WARM', drop_tests={'INITIAL_WARM': FULL_ELEC}),
    Scenario('reference: coating 2x as often', p_scale={'coat': 2.0}),
]
CLUSTERS = {
    'uk': {'code': 'PIXEL_MODULE_UK', 'cal_months': 12, 'stations': UK_STATIONS,
           'routes': {x: [n for n in UK_STATIONS if n.startswith(x + '_')] for x in ('GL', 'LIV', 'OX')},
           'route_by': 'home', 'ship_sites': [], 'assembly_sites': ['GL', 'LIV', 'OX'],
           'plan': [(f'{METADATA}/bm_delivery_plan.csv', 'UK')],
           'scenarios': COMMON_SCENARIOS},
    'usa': {'code': 'PIXEL_MODULE_USA', 'cal_months': 6, 'stations': USA_STATIONS,
            'routes': {'ANL': list(USA_COMMON) + ['ANL_tc', 'ANL_fw', 'ANL_fc'],
                       'UCSC': list(USA_COMMON) + [f'UCSC_{s}' for s in ('ship', 'ppw', 'tc', 'fw', 'fc')],
                       'LBNL': list(USA_COMMON) + [f'LBNL_{s}' for s in ('ship', 'ppw', 'tc', 'fw', 'fc')]},
            'route_by': 'downstream', 'ship_sites': ['UCSC', 'LBNL_PIXEL_MODULES'], 'assembly_sites': ['ANL'],
            'plan': [(f'{METADATA}/bm_delivery_plan.csv', 'US'), (f'{METADATA}/bm_delivery_plan_thin.csv', 'US')],
            'scenarios': COMMON_SCENARIOS + [Scenario('all downstream at ANL', routes={'ANL': 1, 'UCSC': 0, 'LBNL': 0}),
                                             Scenario('reference: ANL ships 2x as often', p_scale={'ship': 2.0})]},
}
# MPP coater for Germany BMBF (from the site, Nov 2026): one batch a month of ~30-40 modules, 1 day per batch,
# modules back after 3-4 days. Not calibrated from records (few modules so far): these values are set directly.
MPP_COATER = {'p_weekday': 1 / WEEKDAYS_PM, 'p_weekend': 0.0, 'K': [30.0, 35.0, 40.0], 'service_days': [3.0, 4.0],
              'fail_frac': 0.0, 'skip_frac': 0.0, 'gaps': [0.0]}


def fixed_station(template, values):
    """A station with set (not calibrated) parameters, on the template's structure."""
    par = dict(template, **values, active=True, kind='session', n=0, bulk=False, rate_pm=0.0,
               events=template['events'].iloc[:0], waits=template['waits'].iloc[:0])
    par['K_mean'] = float(np.mean(par['K']))
    par['K_max'] = float(max(par['K']))
    par['capacity_pm'] = (WEEKDAYS_PM * par['p_weekday'] + WEEKENDS_PM * par['p_weekend']) * par['K_mean']
    return par


GENERIC = {'route_by': 'path', 'cal_months': 12, 'ship_sites': [], 'scenarios': COMMON_SCENARIOS, 'generic': True}
CLUSTERS.update({
    'japan_cern': dict(GENERIC, code='PIXEL_MODULE_JAPAN',
                       codes=['PIXEL_MODULE_JAPAN', 'PIXEL_MODULE_CERN_JAPAN', 'PIXEL_MODULE_CERN'],
                       assembly_sites=['HR', 'CERN'], stock_sites=['HR', 'KEK', 'CERN'], stock_route={'KEK': 'HR>HR'},
                       keep_routes=['HR>HR', 'HR>CERN', 'CERN>CERN'],
                       plan=[(f'{METADATA}/bm_delivery_plan.csv', 'Japan', 'HR>HR'),
                             (f'{METADATA}/bm_delivery_plan.csv', 'Japan/CERN', 'HR>HR'),   # to HR; the quota decides
                             (f'{METADATA}/bm_delivery_plan.csv', 'CERN', 'CERN>CERN')],
                       # three flows by where the final QC is done: Japan (HR>HR), Japan+CERN (built at HR, final QC
                       # at CERN: HR>CERN), CERN (CERN>CERN). Japan uses some Japan/CERN bare modules itself and sends
                       # modules from any bare modules instead (Nov 2026). Shipped to CERN per the CERN/Jp tab of the
                       # production plan: 40 in Dec 2026, then 70 a month to Aug 2027 (600 new modules; the earlier
                       # Japan-CERN modules went to GRAVEYARD in Oct 2026), arriving a month later; a month HR falls
                       # short is made up later. CERN finishes its own modules first (priority, no end date).
                       groups=[('Japan', 'PIXEL_MODULE_JAPAN', 'HR>HR'), ('Japan+CERN', 'PIXEL_MODULE_CERN_JAPAN', 'HR>CERN'),
                               ('CERN', 'PIXEL_MODULE_CERN', 'CERN>CERN')],
                       divert={'from': 'HR>HR', 'to': 'HR>CERN', 'stage': 'tc', 'ship_from': '2026-12-01',
                               'transit_days': 30, 'total': 600,
                               'schedule': {'2026-12': 40, **{f'2027-{m_:02d}': 70 for m_ in range(1, 9)}}},
                       priority={'routes': ['CERN>CERN'], 'until': '2030-01-01'},
                       # assumption (Nov 2026): CERN runs thermal cycling daily, one 4-module run each weekday (the
                       # chamber takes 4 per run; runs are ~3-4 h). Current capacity only: the replay keeps the
                       # calibrated pace (~1 run a week since May 2026).
                       current_overrides={'CERN_tc': {'p_weekday': 1.0, 'p_weekend': 0.0, 'K': [4.0]},
                                          # electrical tests: one batch (4 modules) of FINAL WARM + FINAL COLD a day
                                          'CERN_fw': {'p_weekday': 1.0, 'p_weekend': 0.0, 'K': [4.0]},
                                          'CERN_fc': {'p_weekday': 1.0, 'p_weekend': 0.0, 'K': [4.0]}},
                       # CERN tests one batch a day after thermal cycling with FINAL WARM + FINAL COLD; with one
                       # final test it can test (so also cycle) two batches a day (from CERN, Nov 2026)
                       scenario_k={'skip FINAL WARM': {'CERN_tc': 2.0, 'CERN_fc': 2.0}},
                       route_fn=lambda t: t['route'].fillna(pd.Series(       # not at a final test yet
                           np.where(t['home'] == 'CERN', 'CERN>CERN',
                                    np.where(t['cluster'] == 'PIXEL_MODULE_CERN_JAPAN', 'HR>CERN', 'HR>HR')), index=t.index)),
                       stock_route_fn=lambda st_: np.where(st_['site'] == 'CERN', 'CERN>CERN', 'HR>HR')),
    'france': dict(GENERIC, code='PIXEL_MODULE_FRANCE', assembly_sites=['IJCLAB', 'LPNHE'],
                   stock_sites=['IJCLAB', 'LPNHE', 'IRFU'], stock_route={'IRFU': 'IJCLAB>'},
                   plan=[(f'{METADATA}/bm_delivery_plan.csv', 'France')]),
    'germany_bmbf': dict(GENERIC, code='PIXEL_MODULE_GERMANY_BMBF', assembly_sites=['BONN', 'SIEGEN'],
                         stock_sites=['BONN', 'SIEGEN', 'GOETTINGEN'], stock_route={'GOETTINGEN': 'BONN>'},
                         plan=[(f'{METADATA}/bm_delivery_plan.csv', 'Germany')],
                         coat_transit=True, extra_coaters={'MPP_coat': ('MPP', 'APS_coat')},
                         fixed_params={'MPP_coat': MPP_COATER},
                         # current practice (Nov 2026): part of the coating at MPP, in every scenario but the replay
                         alt={'APS_coat': ('MPP_coat', 40)},
                         scenarios=COMMON_SCENARIOS + [Scenario('reference: APS coating only', cluster_alt=False)]),
    'italy': dict(GENERIC, code='PIXEL_MODULE_ITALY', assembly_sites=['INFN_MILANO', 'INFN_GENOA'],
                  stock_sites=['INFN_MILANO', 'INFN_GENOA', 'INFN_BOLOGNA', 'INFN_UDINE', 'INFN_TRENTO'],
                  plan=[(f'{METADATA}/bm_delivery_plan.csv', 'Italy')]),
    'mpi': dict(GENERIC, code='PIXEL_MODULE_GERMANY_MPI', assembly_sites=['MPP'],
                plan=[(f'{METADATA}/bm_delivery_plan.csv', 'MPP')]),
})
CLUSTER_LABEL = {'PIXEL_MODULE_UK': 'UK', 'PIXEL_MODULE_USA': 'USA', 'PIXEL_MODULE_FRANCE': 'France',
                 'PIXEL_MODULE_GERMANY_BMBF': 'Germany BMBF', 'PIXEL_MODULE_ITALY': 'Italy',
                 'PIXEL_MODULE_GERMANY_MPI': 'Germany MPI'}
for _c in CLUSTERS.values():   # reporting groups: (label, cluster code, route or 'SITE>' prefix; '' = all routes)
    if 'groups' not in _c:
        _c['groups'] = [(CLUSTER_LABEL[_c['code']], _c['code'], '')]
SITE_CODE = {'GL': 'GL', 'LIV': 'LIV', 'OX': 'OX', 'ANL': 'ANL', 'UCSC': 'UCSC', 'LBNL': 'LBNL_PIXEL_MODULES'}
SITE_SHORT = {v: k for k, v in SITE_CODE.items()}



# ---------------------------------------------------------------- generic clusters, built from the data

GENERIC_STEPS = [   # stage, start event, end event, electrical test, site column
    ('assembly', 'glue', 'glue', None, 'glue_site'), ('wirebond', 'wb', 'wb', None, 'wb_site'),
    ('iw', 'iw_start', 'iw_end', 'INITIAL_WARM', 'iw_site'), ('mask', 'mask', 'mask', None, 'mask_site'),
    ('coat', 'coat', 'coat', None, 'coater'), ('unmask', 'unmask', 'unmask', None, 'unmask_site'),
    ('ppw', 'ppw_start', 'ppw_end', 'POST_PARYLENE_WARM', 'ppw_site'), ('tc', 'tc_start', 'tc_end', None, 'tc_site'),
    ('fw', 'fw_start', 'fw_end', 'FINAL_WARM', 'fw_site'), ('fc', 'fc_start', 'fc_end', 'FINAL_COLD', 'fc_site')]
ROUTE_MIN = 0.05       # a (assembly site > final test site) route needs this share of a cluster's modules ...
ROUTE_MIN_N = 10       # ... and this many; smaller ones join their assembly site's main route
STEP_MIN_COVERAGE = 0.3   # a step is on a route if this share of its modules that got that far have it recorded
ROUTE_POOL_N = 30         # routes with fewer modules that got that far use their assembly site's modules instead


def _coater(x):
    from analyze_process_capacity import COATER_ALIASES
    if not isinstance(x, str):
        return None
    k = re.sub('[^a-z]', '', x.lower())
    return COATER_ALIASES.get(k, x.strip()) if k and k != 'none' else None


def make_generic(cfg, t, t0, t1):
    """Stations and routes from the data: a route is (assembly site > final test site); on each route, each step
    that is recorded for most modules is done at the site that does it most often (the coater for coating);
    routes doing a step at the same site share that station. Sets t['route']."""
    t['coater'] = t['coater_site'].map(_coater).fillna(t['coat_site'])
    final = t['fc_site'].fillna(t['fw_site']).fillna(t['tc_site'])
    rt = (t['home'] + '>' + final).where(final.notna())
    ev = [c for _, a, b, _, _ in GENERIC_STEPS for c in (a, b)]
    recent = t[(t[ev] >= t0).any(axis=1) & (t[ev].min(axis=1) < t1)]
    cnt = rt[recent.index].value_counts()
    keep = set(cnt[(cnt >= ROUTE_MIN_N) & (cnt >= ROUTE_MIN * cnt.sum())].index) | set(cfg.get('keep_routes', []))
    for h in recent['home'].dropna().unique():          # every assembly site gets a route
        if not any(r.startswith(f'{h}>') for r in keep):
            keep.add(f'{h}>{h}')
    main = {}
    for r in sorted(keep, key=lambda r: -cnt.get(r, 0)):
        main.setdefault(r.split('>')[0], r)
    t['route'] = rt.where(rt.isin(keep), t['home'].map(main).where(rt.notna()))
    if cfg.get('route_fn'):
        t['route'] = cfg['route_fn'](t)
    stations, routes = {}, {}
    order = [x[0] for x in GENERIC_STEPS]
    for r in sorted(keep):
        on = recent[t.loc[recent.index, 'route'] == r]
        if len(on) == 0:
            on = recent[recent['home'] == r.split('>')[0]]
        h, f = r.split('>')
        pool = recent[recent['home'] == h]               # all modules from this assembly site
        seq = []
        for i, (stage, a, b, etest, scol) in enumerate(GENERIC_STEPS):
            later = [c for _, a2, b2, _, _ in GENERIC_STEPS[i:] for c in (a2, b2)]
            # coverage from the route when it has enough modules that got this far, else from its assembly site
            src = on if on[later].notna().any(axis=1).sum() >= ROUTE_POOL_N else pool
            reached = src[later].notna().any(axis=1)
            cov = src.loc[reached, a].notna().mean() if reached.any() else 0.0
            if stage != 'assembly' and cov < STEP_MIN_COVERAGE:
                continue
            # site: the assembly site assembles; else the route's most common site, if it has enough records;
            # else the final test site for the final steps, or the assembly site's most common site
            sites = on.loc[on[a].notna(), scol].dropna()
            if stage == 'assembly':
                site = h
            elif len(sites) >= ROUTE_MIN_N:
                site = sites.mode().iloc[0]
            elif stage in ('tc', 'fw', 'fc'):
                site = f
            else:
                ps = pool.loc[pool[a].notna(), scol].dropna()
                site = ps.mode().iloc[0] if len(ps) else h
            name = f'{site}_{stage}'
            prev = [x[2] for x in GENERIC_STEPS[:i]][::-1] + ['arrive']
            stations.setdefault(name, st(site, stage, prev, a, b, etest))
            seq.append(name)
        routes[r] = seq
    cfg = dict(cfg, stations={k: stations[k] for k in sorted(stations, key=lambda k: order.index(stations[k]['stage']))},
               routes=routes)
    if cfg.get('coat_transit'):
        # the coat -> unmask time is the coater's turnaround (shipping to an external coater and back), not a
        # queue at unmasking: it becomes the coat station's service time and unmasking follows on return
        for k, sp_ in cfg['stations'].items():
            if sp_['stage'] == 'coat':
                cfg['stations'][k] = dict(sp_, end='unmask')
            elif sp_['stage'] == 'unmask':
                cfg['stations'][k] = dict(sp_, prev=[sp_['start']])
    for name, (site, like) in cfg.get('extra_coaters', {}).items():
        cfg['stations'][name] = dict(cfg['stations'][like], site=site)
    # a module whose reporting group is not its route's default rides a tagged copy of the route ('HR>CERN#Japan')
    t['group'] = (cfg['group_fn'](t) if cfg.get('group_fn')
                  else t['route'].map(group_routes(cfg)).fillna(cfg['groups'][0][0]))
    dflt = group_routes(cfg)
    other = t['route'].notna() & (t['group'] != t['route'].map(dflt))
    t.loc[other, 'route'] = t.loc[other, 'route'] + '#' + t.loc[other, 'group']
    for r in t.loc[other, 'route'].unique():
        cfg['routes'][r] = routes[r.split('#')[0]]
    return cfg, t


# ---------------------------------------------------------------- timeline from the data

def _ts(s):
    """ISO timestamps as UTC (ns); typos outside 2020-2030 (e.g. year 7) become NaT."""
    x = pd.to_datetime(s, utc=True, errors='coerce', format='ISO8601')
    if isinstance(x, pd.DataFrame):
        return x.apply(_ts)
    x = x.where((x >= pd.Timestamp('2020-01-01', tz='UTC')) & (x < pd.Timestamp('2030-01-01', tz='UTC')))
    return x.astype('datetime64[ns, UTC]')


BM_STOCK = {}   # cluster code -> unassembled bare modules at its assembly sites (set by build_timeline)


def build_timeline(cfg):
    m, bm, fx, data_date = load_data()
    m, bm, fx = filter_components(m, bm, fx)
    m, bm = apply_cern_japan_cluster(m, bm)
    q = m[m['MODULE.type_code'].str.contains('QUAD', na=False) & m['MODULE.cluster_code'].isin(cfg.get('codes', [cfg['code']]))]
    q = q.set_index('MODULE.serialNumber')
    names = pq.read_schema(PARQUET).names
    fields = {'glue': 'ASSEMBLY.GLUE_MODULE_FLEX_ATTACH.date', 'wb': 'WIREBONDING.WIREBONDING.date',
              'mask': 'PARYLENE_MASKING.DE_MASKING.MEASUREMENT_DATE', 'mask_site': 'PARYLENE_MASKING.DE_MASKING.institution_code',
              'coat': 'PARYLENE_COATING.PARYLENE.MEASUREMENT_DATE',
              'unmask': 'PARYLENE_UNMASKING.DE_MASKING.MEASUREMENT_DATE',
              'tc_start': 'THERMAL_CYCLES.THERMAL_CYCLING.MEASUREMENT_DATE', 'tc_end': 'THERMAL_CYCLES.THERMAL_CYCLING.date',
              'tc_site': 'THERMAL_CYCLES.THERMAL_CYCLING.institution_code',
              'glue_site': 'ASSEMBLY.GLUE_MODULE_FLEX_ATTACH.institution_code',
              'wb_site': 'WIREBONDING.WIREBONDING.institution_code',
              'coat_site': 'PARYLENE_COATING.PARYLENE.institution_code', 'coater_site': 'PARYLENE_COATING.PARYLENE.LOCATION',
              'unmask_site': 'PARYLENE_UNMASKING.DE_MASKING.institution_code'}
    t = pq.read_table(PARQUET, columns=['MODULE.serialNumber'] + ['MODULE.MODULE/' + v for v in fields.values()]).to_pandas()
    t.columns = ['sn'] + list(fields)
    t = t[t['sn'].isin(q.index)].set_index('sn')
    for k in fields:
        if not k.endswith('site'):
            t[k] = _ts(t[k])
    for key, stage in (('iw', 'INITIAL_WARM'), ('ppw', 'POST_PARYLENE_WARM'), ('fw', 'FINAL_WARM'), ('fc', 'FINAL_COLD')):
        config, scans = E._test_columns(names, stage)
        inst = f'MODULE.MODULE/{stage}.E_SUMMARY.institution_code'
        x = pq.read_table(PARQUET, columns=['MODULE.serialNumber', inst] + config + scans).to_pandas()
        x = x[x['MODULE.serialNumber'].isin(t.index)].set_index('MODULE.serialNumber').reindex(t.index)
        S, C = E._ts(x[scans]), E._ts(x[config])
        lead = ((C.max(axis=1) - C.min(axis=1)).dt.total_seconds() / 3600).clip(upper=6).fillna(0)
        t[f'{key}_site'] = x[inst]
        t[f'{key}_start'] = S.min(axis=1) - pd.to_timedelta(lead, unit='h')   # IV + config tests run before the scans
        t[f'{key}_end'] = S.max(axis=1)
    t['cts'] = _ts(q.loc[t.index, 'MODULE.cts'])
    t['home'] = q.loc[t.index, 'MODULE.institution_code']
    t['cluster'] = q.loc[t.index, 'MODULE.cluster_code']
    # missing test / process record -> first sign-off of the matching stage (bulk sign-offs make this a fallback only)
    # Used per home site and step only where sign-offs agree with the records (>= FALLBACK_AGREE within 2 days),
    # or where the site has no records for the step at all; parylene sign-offs are often entered weeks later.
    signoff = signoff_times(q.loc[t.index, 'MODULE.stages'])
    for ev, stage in SIGNOFF_STAGE.items():
        so = signoff[stage]
        use = pd.Series(False, index=t.index)
        for home, idx in t.groupby('home').groups.items():
            both = (so[idx] - t.loc[idx, ev]).dropna().dt.total_seconds() / 86400
            if len(both) < 20 and t.loc[idx, ev].notna().sum() < 20:
                use[idx] = True                       # (almost) no records: sign-offs are all there is
            elif len(both) >= 20 and (both.abs() <= 2).mean() >= FALLBACK_AGREE:
                use[idx] = True
        t[f'{ev}_src'] = np.where(t[ev].notna(), 'record', np.where(so.notna() & use, 'sign-off', ''))
        t[ev] = t[ev].fillna(so.where(use))

    def shipment(locs):
        e = next((e for e in sorted(locs if locs is not None else [], key=lambda e: e['dateTime'] or '')
                  if e['institution'] in cfg['ship_sites']), None)
        return (e['dateTime'], e['institution']) if e else (None, None)
    sh = q.loc[t.index, 'MODULE.locations'].map(shipment)
    t['ship_arrive'], t['ship_to'] = _ts(sh.map(lambda x: x[0])), sh.map(lambda x: x[1])

    def last_stage(s):
        s = sorted([x for x in s if x.get('dateTime')], key=lambda x: x['dateTime'])
        return (s[-1]['code'], s[-1]['dateTime']) if s else (None, None)
    ls = q.loc[t.index, 'MODULE.stages'].map(last_stage)
    t['failed'] = ls.map(lambda x: x[0] in ('MODULE/UNHAPPY', 'MODULE/GRAVEYARD'))
    t['failed_at'] = _ts(ls.map(lambda x: x[1])).where(t['failed'])
    if cfg['route_by'] == 'home':
        t['route'] = t['home'].map(SITE_SHORT)
    elif cfg['route_by'] == 'path':
        t['route'] = None                                   # set by make_generic()
    else:
        down = t['fc_site'].fillna(t['fw_site']).fillna(t['tc_site']).fillna(t['ship_to'])
        t['route'] = down.map(SITE_SHORT)
    # bare module arrival at the assembly site (the supply), and bare modules there not yet assembled
    sites = set(cfg['assembly_sites'])

    def arrival(locs):
        e = sorted([e for e in (locs if locs is not None else []) if e.get('institution') in sites and e.get('dateTime')],
                   key=lambda e: e['dateTime'])
        return (e[0]['dateTime'], e[0]['institution']) if e else (None, None)
    b = bm.set_index('BARE_MODULE.serialNumber')
    arr = b['BARE_MODULE.locations'].map(arrival)
    b_arrive = _ts(arr.map(lambda x: x[0]))
    t['bm_arrive'] = b_arrive.reindex(q.loc[t.index, 'BARE_MODULE_0.serialNumber'].values).set_axis(t.index)
    t['bm_batch'] = b['BARE_MODULE.batch_number'].reindex(q.loc[t.index, 'BARE_MODULE_0.serialNumber'].values).set_axis(t.index)
    last = b['BARE_MODULE.stages'].map(lambda st_: next((x.get('code') for x in reversed(st_) if x.get('code')), None))
    excluded = {e['serialNumber'] for e in json.load(open(f'{METADATA}/excluded_bms.json'))}
    unasm = (b['BARE_MODULE.hasParent_MODULE'].isna() & last.isin({'BAREMODULERECEPTION', 'BAREMODULEASSEMBLY', 'MODULE/INIT'})
             & ~b.index.isin(excluded) & b['BARE_MODULE.currentLocation_code'].isin(set(cfg.get('stock_sites', sites)))
             & (b['BARE_MODULE.type_code'] == 'QUAD_BARE_MODULE'))
    BM_STOCK[cfg['code']] = pd.DataFrame({'arrive': b_arrive[unasm], 'site': b.loc[unasm, 'BARE_MODULE.currentLocation_code'],
                                        'batch': b.loc[unasm, 'BARE_MODULE.batch_number']})
    return t, data_date


SIGNOFF_STAGE = {'glue': 'ASSEMBLY', 'wb': 'WIREBONDING', 'iw_start': 'INITIAL_WARM', 'iw_end': 'INITIAL_WARM',
                 'mask': 'PARYLENE_MASKING', 'coat': 'PARYLENE_COATING', 'unmask': 'PARYLENE_UNMASKING',
                 'ppw_start': 'POST_PARYLENE_WARM', 'ppw_end': 'POST_PARYLENE_WARM', 'tc_start': 'THERMAL_CYCLES',
                 'tc_end': 'THERMAL_CYCLES', 'fw_start': 'FINAL_WARM', 'fw_end': 'FINAL_WARM', 'fc_start': 'FINAL_COLD',
                 'fc_end': 'FINAL_COLD'}


def signoff_times(stages):
    """First sign-off per stage (MODULE.stages), one column per stage name without the MODULE/ prefix."""
    wanted = set(SIGNOFF_STAGE.values())
    rows = []
    for st_ in stages:
        d = {}
        for x in st_:
            c = str(x.get('code', '')).replace('MODULE/', '')
            if c in wanted and x.get('dateTime') and (c not in d or x['dateTime'] < d[c]):
                d[c] = x['dateTime']
        rows.append(d)
    return pd.DataFrame(rows, index=stages.index).reindex(columns=sorted(wanted)).apply(_ts)


def first_of(t, cols):
    out = pd.Series(pd.NaT, index=t.index, dtype='datetime64[ns, UTC]')
    for c in cols:
        out = out.fillna(t[c])
    return out


# ---------------------------------------------------------------- calibration

def _ns(x):
    """Datetimes as int64 ns (UTC); NaT -> int64 max, so 'x < d' is False and 'x >= d' True, as for NaT in pandas."""
    a = pd.Series(x)
    if getattr(a.dt, 'tz', None) is not None:
        a = a.dt.tz_convert('UTC').dt.tz_localize(None)
    v = a.astype('datetime64[ns]').values.view('int64').copy()
    v[a.isna().values] = np.iinfo(np.int64).max
    return v


def station_modules(t, cfg, name):
    routes = [r for r, seq in cfg['routes'].items() if name in seq]
    if len(routes) == len(cfg['routes']):
        return t
    on = t['route'].isin(routes)
    if cfg['route_by'] == 'path':     # route not known yet (no final test): belongs to its assembly site's routes
        on |= t['route'].isna() & t['home'].isin({r.split('>')[0] for r in routes})
    return t[on]


def resolve_route(r, names, probs, rng):
    """A route name, a 'SITE>' prefix (assembly site known, final test site not: drawn among that site's routes)
    or None (drawn among all), by the route split."""
    if r in names:
        return r
    idx = [i for i, n in enumerate(names) if isinstance(r, str) and n.startswith(r)] or list(range(len(names)))
    p = np.array([probs[i] for i in idx], dtype=float)
    p = p / p.sum() if p.sum() > 0 else np.full(len(idx), 1 / len(idx))
    return names[idx[rng.choice(len(idx), p=p)]]


def calibrate(t, cfg, t0, t1):
    """Per station: kind, p, K, gaps (follow), service days, fail fraction, plus actual events for validation."""
    S = cfg['stations']
    params = {}
    for name, spec in S.items():
        on = station_modules(t, cfg, name)
        later = list(dict.fromkeys(S[s]['start'] for r, seq in cfg['routes'].items() if name in seq
                                   for s in seq[seq.index(name) + 1:]))
        prev = first_of(on, spec['prev'])
        start, end = on[spec['start']], on[spec['end']]
        in_win = (start >= t0) & (start < t1)
        n = int(in_win.sum())
        gap = ((start - prev).dt.total_seconds() / 86400)[in_win]
        gap = gap[gap >= 0]
        svc = ((end - start).dt.total_seconds() / 86400)[in_win]
        svc = np.floor(svc[svc >= 0].values) if (svc >= 0).any() else np.array([0.0])
        nxt = [S[s]['start'] for r, seq in cfg['routes'].items() if name in seq for s in seq[seq.index(name) + 1:seq.index(name) + 2]]
        fails = on[in_win & on['failed'] & (on['failed_at'] >= end)]
        if nxt:
            fails = fails[fails[list(dict.fromkeys(nxt))].isna().all(axis=1)]
        par = {'station': name, 'stage': spec['stage'], 'site': spec['site'], 'n': n, 'active': n >= MIN_EVENTS,
               'service_days': svc.tolist(), 'fail_frac': len(fails) / max(n, 1),
               'gap_median_d': gap.median() if len(gap) else np.nan, 'gaps': np.floor(gap.values).tolist() or [0.0],
               'events': start[in_win], 'waits': gap}
        par['kind'] = 'follow' if len(gap) >= 20 and gap.quantile(.75) <= FOLLOW_GAP_D else 'session'
        # skipped: a later step is recorded but this one is not (the site leaves the step out or unrecorded)
        later_done = first_of(on, later) if later else pd.Series(pd.NaT, index=on.index, dtype='datetime64[ns, UTC]')
        reached = prev.notna() & ((later_done >= t0) & (later_done < t1) | in_win)
        skip = reached & start.isna() & later_done.notna()
        par['skip_frac'] = skip.sum() / max(reached.sum(), 1)
        # session parameters from the daily queue (modules that skip the step are not waiting for it)
        cand = ~skip & start.notna()   # modules that never do this step (stuck, reworked, abandoned) are not waiting
        days = pd.date_range(t0.normalize(), t1.normalize(), freq='D')
        D = _ns(pd.Series(days))
        c = cand.values
        w = ((_ns(prev[cand])[:, None] < D) & (_ns(start[cand])[:, None] >= D)
             & (_ns(on['failed_at'][cand])[:, None] >= D) & (_ns(later_done[cand])[:, None] >= D))
        st_ns = _ns(start)
        st_ns = st_ns[st_ns < np.iinfo(np.int64).max]
        starts = np.histogram(st_ns, bins=np.append(D, D[-1] + 86400 * 10**9))[0]
        daily = pd.DataFrame({'queue': w.sum(axis=0) if c.any() else 0, 'starts': starts}, index=days)
        wd = daily.index.dayofweek < 5
        for lab, mask in (('p_weekday', wd), ('p_weekend', ~wd)):
            busy = daily[mask & ((daily['queue'] > 0) | (daily['starts'] > 0))]
            par[lab] = (busy['starts'] > 0).mean() if len(busy) else 0.0
        act_days = daily[daily['starts'] > 0]
        # capacity K: a day that left modules waiting shows the capacity; a day that cleared the queue only shows
        # demand (capacity >= count), so it gets at least the demonstrated busy-day count (90th percentile)
        counts = act_days['starts'].values
        k90 = float(np.quantile(counts, .9)) if len(counts) else 1.0
        bind = (act_days['queue'] > act_days['starts']).values
        k = [float(c) if b else max(float(c), k90) for c, b in zip(counts, bind)]
        par['binding_day_frac'] = float(bind.mean()) if len(bind) else np.nan
        par['K'] = k or [1]
        par['K_max'] = float(counts.max()) if len(counts) else 1.0   # busiest day seen
        par['K_mean'] = float(np.mean(par['K']))
        par['K_observed_mean'] = float(act_days['starts'].mean()) if len(act_days) else np.nan
        par['capacity_pm'] = (WEEKDAYS_PM * par['p_weekday'] + WEEKENDS_PM * par['p_weekend']) * par['K_mean']
        par['mean_queue'] = daily['queue'].mean()
        par['rate_pm'] = n / max((t1 - t0).days / 30.44, 1e-9)          # demonstrated: a floor on capacity
        # best 30 days (per month): what the station showed it can do when fed; sites short of bare modules
        # rarely have a queue, so the daily-queue calibration sees little more than their supply rate
        par['peak30_pm'] = (float(daily['starts'].rolling(30, min_periods=1).sum().max()) * 30.44 / 30
                            if len(daily) else 0.0)
        par['bulk'] = bool(par['kind'] == 'session' and par['p_weekday'] < 0.06 and par['K_observed_mean'] >= 10)
        params[name] = par
    return params


def calibrate_bridged(t, cfg, t0, t1):
    """calibrate(), after blanking steps whose records are entered in bulk on rare days (< 6% of weekdays,
    >= 10 modules a time) for that station's modules: their dates are data entry, not work, so the step is
    left out and the next step is timed from the one before."""
    params = calibrate(t, cfg, t0, t1)
    bulk = [s for s, p in params.items() if p.get('bulk') and p['active']]
    if not bulk:
        return params, t
    t = t.copy()
    for s in bulk:
        spec = cfg['stations'][s]
        on = station_modules(t, cfg, s).index
        for ev in {spec['start'], spec['end']}:
            t.loc[on, ev] = pd.NaT
    params = calibrate(t, cfg, t0, t1)
    for s in bulk:
        params[s]['bridged_bulk'] = True
    return params, t


def tune_waits(cfg, params, segs, kf, routes, arrivals, n_days, start, init, iters=TUNE_ITERS, n=None):
    """Scale each session station's working-day rate (then its K once the rate reaches 1) until the simulated
    median wait matches the observed one. Sites react to arriving work faster than a fixed weekly pattern, so
    the raw rates over-predict waits. Factors apply to every period; returns {station: factor}."""
    S = cfg['stations']
    n = n or TUNE_RUNS
    fac = {s: 1.0 for s, p in params.items() if p['active'] and p['kind'] == 'session'}
    # a session station takes a module the day after it arrives at the earliest, so its simulated wait is >= 1 d;
    # a shorter observed median is unreachable and would inflate the capacity without bound
    target = {s: max(params[s]['waits'].median(), 1.0) for s in fac}
    jit = np.random.default_rng(0)
    for _ in range(iters):
        res = run_many(cfg, params, kf, routes, arrivals, n_days, start, REPLAY, n, seed=TUNE_SEED, initial=init,
                       segments=segs)
        for s in fac:
            w = [x for _, log, _ in res for st_, d, x in log if st_ == s]
            if len(w) < 10 or pd.isna(target[s]):
                continue
            # simulated waits are whole days: spread each over its day so the median moves smoothly
            w = np.clip(np.asarray(w, dtype=float) + jit.uniform(-0.5, 0.5, len(w)), 0, None)
            ratio = (np.median(w) + 1.0) / (target[s] + 1.0)     # +1 d: damps the ratio for short waits
            step = float(np.clip(ratio ** 0.7, 0.67, 1.5))
            fac[s] *= step
            for _, par in segs:
                par[s] = apply_tune(params[s] if par[s] is params[s] else par[s], step)
            params[s] = apply_tune(params[s], step)
    return fac


def apply_tune(par, step):
    """Scale the working-day rate by step (then K). A step down never takes the capacity below 1.05x the rate the
    station demonstrated in that window: near saturation a small cut makes waits explode and tuning oscillate."""
    par = dict(par)
    if step < 1 and par.get('capacity_pm', 0) > 0 and par.get('rate_pm'):
        step = min(1.0, max(step, 1.05 * par['rate_pm'] / par['capacity_pm']))
    pw = par['p_weekday'] * step
    if pw > 1:      # cannot work more often than every day: raise the daily capacity, up to the busiest day seen
        par['K'] = [max(min(k * pw, par.get('K_max', np.inf)), k) for k in par['K']]
        pw = 1.0
    par['p_weekday'] = pw
    par['p_weekend'] = min(par['p_weekend'] * step, 1.0)
    par['K_mean'] = float(np.mean(par['K']))
    par['capacity_pm'] = (WEEKDAYS_PM * par['p_weekday'] + WEEKENDS_PM * par['p_weekend']) * par['K_mean']
    par['tune'] = par.get('tune', 1.0) * step
    return par


def heads(cfg, params):
    """For each follow station, the session station heading its block (per route)."""
    head = {}
    for seq in cfg['routes'].values():
        cur = None
        for s in seq:
            if not params[s]['active']:
                continue
            if params[s]['kind'] == 'session':
                cur = s
            head.setdefault(s, cur or s)
    return head


def test_time_shares(cfg):
    """Per station: median per-module MEASUREMENT_DURATION per 'STAGE:TEST' at its site (instrument seconds)."""
    names = pq.read_schema(PARQUET).names
    cache, shares = {}, {}
    for name, spec in cfg['stations'].items():
        stage, inst = spec['etest'], SITE_CODE.get(spec['site'], spec['site'])
        if stage is None:
            continue
        if (stage, inst) not in cache:
            cols = [n for n in names if n.startswith(f'MODULE.MODULE/{stage}.E_SUMMARY.') and '_MEASUREMENT_DURATION_' in n]
            iv = f'MODULE.MODULE/{stage}.IV_MEASURE.MEASUREMENT_DURATION'
            x = pq.read_table(PARQUET, columns=[f'MODULE.MODULE/{stage}.E_SUMMARY.institution_code'] + cols
                              + ([iv] if iv in names else [])).to_pandas()
            x = x[x.iloc[:, 0] == inst]
            sh, per = {}, {}
            for c in cols:
                per.setdefault(c.split('.')[-1].rsplit('_MEASUREMENT_DURATION_', 1)[0], []).append(
                    pd.to_numeric(x[c], errors='coerce'))
            for k, v in per.items():
                med = pd.concat(v, axis=1).sum(axis=1, min_count=1).median()
                if not pd.isna(med):
                    sh[f'{stage}:{k}'] = med
            if iv in x and pd.to_numeric(x[iv], errors='coerce').notna().any():
                sh[f'{stage}:IV'] = pd.to_numeric(x[iv], errors='coerce').median()
            cache[(stage, inst)] = sh
        shares[name] = cache[(stage, inst)]
    return shares


def k_factors(cfg, params, scen, shares):
    """K multiplier per session station: block test time / remaining block test time, times k_scale."""
    head = heads(cfg, params)
    block = {}
    for s, h in head.items():
        block.setdefault(h, set()).add(s)
    out = {}
    for name, spec in cfg['stations'].items():
        f = scen.scale(scen.k_scale, name, spec) * cfg.get('scenario_k', {}).get(scen.name, {}).get(name, 1.0)
        tests = {k: v for s in block.get(name, ()) for k, v in shares.get(s, {}).items()}
        if scen.drop_tests and tests:
            tot = sum(tests.values())
            left = tot - sum(v for k, v in tests.items() if scen.dropped(k))
            f *= tot / max(left, 0.05 * tot)
        out[name] = f
    return out


# ---------------------------------------------------------------- simulation

def station_order(cfg):
    names = list(cfg['stations'])
    return sorted(names, key=lambda s: (STAGE_ORDER.index(cfg['stations'][s]['stage']), names.index(s)))


def simulate(cfg, params, kf, routes, arrivals, n_days, start, rng, scen, initial=(), top_up=None, segments=None):
    """arrivals: list of (day, route); initial: list of (route, position). Returns completions
    (day, arrival day, route), per-station event log (station, day, wait) and mean queues.
    Each station keeps its own queue (a heap of modules not yet ready, then a FIFO of ready ones), so a day only
    touches the modules that move; fully-stocked runs build large backlogs in front of the bottleneck."""
    S = cfg['stations']
    order = station_order(cfg)
    struct = params                                   # which stations exist and their kind: whole window
    segments = segments or [(0, params)]              # (first day, parameters): capacities change over time
    seg_of_day = np.zeros(n_days, dtype=int)
    for i, (d0, _) in enumerate(segments):
        seg_of_day[max(d0, 0):] = i
    weekday = np.array([(start + pd.Timedelta(days=i)).dayofweek < 5 for i in range(n_days)])
    seqs = {r: [s for s in seq if struct[s]['active'] and not scen.skipped(s, S[s])] for r, seq in cfg['routes'].items()}
    rnames = list(routes)
    rp = np.array([routes[r] for r in rnames], dtype=float)
    rp = rp / rp.sum()
    follow = {s: struct[s]['kind'] == 'follow' for s in order}
    pscale = {s: scen.scale(scen.p_scale, s, S[s]) for s in order}
    sample = {s: scen.sample.get(S[s]['stage'], 1.0) for s in order}
    pend = {s: [] for s in order}                     # heap of (ready day, counter, module)
    rdy = {s: deque() for s in order}                 # ready modules, in order of readiness
    tick = itertools.count()
    at_first = dict.fromkeys(rnames, 0)               # modules waiting at their route's first station (top-up)
    arrs = [{s: {k: np.asarray(par[s][k], dtype=float) for k in ('K', 'gaps', 'service_days')} for s in order}
            for _, par in segments]                   # rng.choice on a list converts it every call
    cur = {'p': segments[0][1], 'a': arrs[0]}
    alt_map = dict(cfg.get('alt', {}) if scen.cluster_alt else {}, **scen.alt)
    dv = cfg.get('divert')
    if dv:
        dv_d0 = (pd.Timestamp(dv['ship_from'], tz='UTC') - start).days
        dv_left = [dv.get('left', dv['total'])]
        dv_count = {}
        # may be shipped by each day: the month's quota spread evenly over its days
        days_ = start + pd.to_timedelta(np.arange(n_days + 400), unit='D')
        per_day = np.array([dv['schedule'].get(d_.strftime('%Y-%m'), 0) / d_.days_in_month for d_ in days_])
        dv_allow = np.floor(np.cumsum(per_day) + 1e-9)
        dv_sent = [0]
        dv_from_done = [0]     # 'from' flow completions: once it has dv['from_need'], its modules are kept for 'to'
        dv_to = {s: next((x for x in seqs[dv['to']] if S[x]['stage'] == S[s]['stage']), None) for s in seqs[dv['from']]}
    pr_ = cfg.get('priority')
    if pr_:
        pr_d0 = (pd.Timestamp(pr_.get('from', start)) - start).days
        pr_d1 = (pd.Timestamp(pr_['until'], tz='UTC') - start).days
        pr_routes = set(pr_['routes'])
        pr_st = {x for r in pr_routes for x in seqs.get(r, [])}

    def pick(a):
        return a[0] if len(a) == 1 else a[int(rng.random() * len(a))]

    def enter(m, day, ready=None):
        """Module m enters its next station on `day` (skipping steps the site leaves out, with the observed
        rate): set the day it can be processed (or `ready`) and queue it there."""
        P = cur['p']
        seq = seqs[m[0]]
        while m[1] < len(seq) - 1 and rng.random() < P[seq[m[1]]]['skip_frac']:
            m[1] += 1
        s = seq[m[1]]
        if dv and m[0] == dv['from'] and S[s]['stage'] == dv['stage'] and day >= dv_d0 and dv_left[0] > 0:
            d_ = min(day, len(dv_allow) - 1)
            if dv_to.get(s) and (dv_sent[0] < dv_allow[d_] or dv_from_done[0] >= dv.get('from_need', np.inf)):
                dv_sent[0] += 1     # shipped on the first day the schedule allows this one (kept at HR until then)
                ship = max(day, int(np.searchsorted(dv_allow, dv_sent[0], side='left')))
                dv_left[0] -= 1
                m[0], m[1] = dv['to'], seqs[dv['to']].index(dv_to[s])
                s = dv_to[s]
                ready = ship + dv['transit_days']
                log.append(('_ship', ready, m[0]))         # arrival on the diverted route
        if s in alt_map:
            a_, cap_ = alt_map[s]
            if len(pend[a_]) + len(rdy[a_]) < cap_:
                s = a_
        m[4] = day
        m[2] = day + (int(pick(cur['a'][s]['gaps'])) if follow[s] else 1) if ready is None else ready
        if m[1] == 0:
            at_first[m[0]] = at_first.get(m[0], 0) + 1
        heapq.heappush(pend[s], (m[2], next(tick), m))

    full = {r: [s for s in seq if struct[s]['active']] for r, seq in cfg['routes'].items()}
    for r, pos in initial:          # pos counts along the full route; skipped steps are not in seqs
        left = set(full[r][pos:])
        pos = next((i for i, s in enumerate(seqs[r]) if s in left), None)
        if pos is not None:
            m = [r, pos, 0, -1, 0]
            enter(m, 0, ready=0)
    arrivals = sorted(arrivals)
    ai, done, log = 0, [], []
    qsum = dict.fromkeys(order, 0.0)
    for day in range(n_days):
        cur['p'], cur['a'] = segments[seg_of_day[day]][1], arrs[seg_of_day[day]]
        while ai < len(arrivals) and arrivals[ai][0] <= day:
            r = resolve_route(arrivals[ai][1], rnames, rp, rng)
            enter([r, 0, day, day, day], day)
            ai += 1
        if top_up:
            for r in rnames:
                want = top_up if cfg['route_by'] == 'home' else int(round(top_up * len(rnames) * routes[r]))
                for _ in range(max(0, want - at_first[r])):
                    enter([r, 0, day, day, day], day)
        for s in order:
            ph, q = pend[s], rdy[s]
            while ph and ph[0][0] <= day:
                q.append(heapq.heappop(ph)[2])
            qsum[s] += len(q)
            if not q:
                continue
            par = cur['p'][s]
            if pr_ and pr_d0 <= day < pr_d1 and s in pr_st and len(q) > 1:   # priority flow first, else FIFO
                rdy[s] = q = deque(sorted(q, key=lambda m: m[0] not in pr_routes))
            if follow[s]:
                fc_ = par.get('follow_cap')          # current capacity only (projection and scenarios)
                n_take = len(q) if fc_ is None else min(len(q), int(fc_) + (rng.random() < fc_ - int(fc_)))
            else:
                p = (par['p_weekday'] if weekday[day] else par['p_weekend']) * pscale[s]
                if rng.random() >= min(p, 1.0):
                    continue
                kx = pick(cur['a'][s]['K']) * kf[s]           # random rounding keeps the mean capacity
                n_take = min(len(q), int(kx) + (rng.random() < kx - int(kx)))
            frac, ff = sample[s], par['fail_frac']
            for _ in range(n_take):
                m = q.popleft()
                if m[1] == 0:
                    at_first[m[0]] -= 1
                log.append((s, day, day - m[4]))           # a module that fails here still did the step
                tested = frac >= 1.0 or rng.random() < frac
                if tested and ff > 0 and rng.random() < ff:
                    log.append(('_fail', day, m[0]))      # route in place of the wait
                    continue
                svc = int(pick(cur['a'][s]['service_days'])) if tested else 0
                m[1] += 1
                if m[1] >= len(seqs[m[0]]):
                    done.append((day + svc, m[3], m[0]))
                    if dv and m[0] == dv['from']:
                        dv_from_done[0] += 1
                else:
                    enter(m, day + svc)                     # a follow station later in flow order may run it today
    return done, log, {s: v / n_days for s, v in qsum.items()}


def stock_routes(cfg, stock):
    """Route of unassembled bare modules: their site for home-routed clusters, else drawn from the split."""
    if cfg['route_by'] == 'path':
        if cfg.get('stock_route_fn'):
            return list(cfg['stock_route_fn'](stock))
        alias = cfg.get('stock_route', {})
        return [alias.get(x, f'{x}>') for x in stock['site']]
    if cfg['route_by'] != 'home':
        return [None] * len(stock)
    return [SITE_SHORT.get(x) if SITE_SHORT.get(x) in cfg['routes'] else None for x in stock['site']]


def initial_wip(t, cfg, params, t0, routes, rng, stale_days=None):
    """(route, position) of modules in progress at t0. stale_days: leave out modules with no recorded step in
    that many days (parked or abandoned without being marked UNHAPPY)."""
    S = cfg['stations']
    out = []
    names, probs = list(routes), np.array(list(routes.values()), dtype=float)
    ev = list(dict.fromkeys(['arrive'] + [c for sp_ in S.values() for c in (sp_['start'], sp_['end'])]))
    last = t[ev].where(t[ev] < t0).max(axis=1)
    for sn, r in t.iterrows():
        if not (r['arrive'] < t0) or (r['fc_end'] < t0) or (r['failed'] and r['failed_at'] < t0):
            continue
        if stale_days is not None and not (last[sn] >= t0 - pd.Timedelta(days=stale_days)):
            continue
        route = resolve_route(r['route'] if isinstance(r['route'], str) and r['route'] in cfg['routes']
                              else (f"{r['home']}>" if cfg['route_by'] == 'path' else None), names, probs, rng)
        seq = [s for s in cfg['routes'][route] if params[s]['active']]
        pos = 0
        for i, s in enumerate(seq):
            if pd.notna(r[S[s]['start']]) and r[S[s]['start']] < t0:
                pos = i + 1
        out.append((route, pos))
    return out


_JOB = None


def _run_one(ss):
    a = _JOB
    return simulate(a[0], a[1], a[2], a[3], a[4], a[5], a[6], np.random.default_rng(ss), *a[7:])


def run_many(cfg, params, kf, routes, arrivals, n_days, start, scen, n, seed=1, initial=(), top_up=None, segments=None):
    """n independent runs, spread over SIM_WORKERS processes (forked, so the inputs are not copied). Each run has
    its own seed, so the results do not depend on the number of workers."""
    global _JOB
    seeds = np.random.SeedSequence(seed).spawn(n)
    _JOB = (cfg, params, kf, routes, arrivals, n_days, start, scen, initial, top_up, segments)
    if WORKERS <= 1 or n < 4:
        return [_run_one(ss) for ss in seeds]
    with mp.get_context('fork').Pool(min(WORKERS, n)) as pool:
        return pool.map(_run_one, seeds, chunksize=max(1, n // (4 * WORKERS)))


def calibrate_periods(t, cfg, t0, t1, full):
    """Parameter sets per SEGMENT_MONTHS period (site capacities grew during the window). A station with fewer
    than MIN_EVENTS records in a period keeps its whole-window parameters for that period."""
    segs = []
    q0 = t0
    while q0 < t1:
        q1 = min((q0 + pd.DateOffset(months=SEGMENT_MONTHS)).normalize(), t1)
        if (t1 - q1).days < 30:
            q1 = t1
        par = calibrate(t, cfg, q0, q1)
        for s in par:
            if par[s]['n'] < MIN_EVENTS:
                par[s] = dict(full[s], period_fallback=True)
        segs.append((q0, q1, par))
        q0 = q1
    return segs


def plot_capacity_trend(key, cfg, segs, full, data_date):
    """Capacity per month of each session station, per quarter."""
    S = cfg['stations']
    rows = []
    for q0, q1, par in segs:
        for s, p in par.items():
            if full[s]['active'] and full[s]['kind'] == 'session' and not p.get('period_fallback'):
                rows.append({'quarter': f"{q0:%Y-%m}", 'station': f"{S[s]['site']} {STAGE_LABEL[S[s]['stage']]}",
                             'capacity_pm': p['capacity_pm'], 'done_pm': p['n'] / ((q1 - q0).days / 30.44)})
    df = pd.DataFrame(rows)
    df.round(2).to_csv(f"{OUTPUT}/sim_{key}_capacity_trend.csv", index=False)
    piv = df.pivot(index='station', columns='quarter', values='done_pm')
    cap = df.pivot(index='station', columns='quarter', values='capacity_pm').reindex(index=piv.index, columns=piv.columns)
    fig, ax = plt.subplots(figsize=(4 + 2.2 * piv.shape[1], 0.55 * len(piv) + 2.8))
    im = ax.imshow(piv.values, aspect='auto', cmap=plt.get_cmap('YlGnBu'))
    ax.grid(False)
    ax.set_xticks(range(piv.shape[1]))
    ax.set_xticklabels([f"from {c}" for c in piv.columns], fontsize=11)
    ax.set_yticks(range(len(piv)))
    ax.set_yticklabels(piv.index, fontsize=11)
    for i in range(piv.shape[0]):
        for j in range(piv.shape[1]):
            v, c = piv.values[i, j], cap.values[i, j]
            if pd.isna(v):
                continue
            ax.text(j, i, f"{v:.0f}  (cap {c:.0f})", ha='center', va='center', fontsize=9.5,
                    color='white' if v > 0.6 * np.nanmax(piv.values) else INK)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.01)
    cb.set_label('modules / month done', fontsize=11)
    ax.set_title(f"{key.upper()}: modules per month per step and quarter (calibrated capacity in brackets)", fontsize=14,
                 color=INK)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/{key}_capacity_trend.png")
    plt.close(fig)


# ---------------------------------------------------------------- validation

def _months(start, end):
    return pd.period_range(start.tz_localize(None).to_period('M'), (end - pd.Timedelta(days=1)).tz_localize(None).to_period('M'),
                           freq='M')


def _per_month(days, start, months):
    s = pd.Series(1, index=[start + pd.Timedelta(days=int(d)) for d in days], dtype=float)
    if s.empty:
        return pd.Series(0, index=months)
    return s.groupby(s.index.tz_localize(None).to_period('M')).sum().reindex(months, fill_value=0)


def stage_validation(cfg, params, res, start, end):
    """Per validated stage: actual vs simulated modules per month and median wait."""
    months = _months(start, end)
    S = cfg['stations']
    rows, series = [], {}
    for stage in VALIDATE:
        sts = [s for s in S if S[s]['stage'] == stage and params[s]['active']]
        if not sts:
            continue
        act_ev = pd.concat([params[s]['events'] for s in sts])
        act = act_ev.groupby(act_ev.dt.tz_localize(None).dt.to_period('M')).size().reindex(months, fill_value=0)
        sims = np.array([_per_month([d for s, d, w in log if s in sts], start, months).values for _, log, _ in res])
        act_wait = pd.concat([params[s]['waits'] for s in sts])
        sim_wait = np.concatenate([[w for s, d, w in log if s in sts] for _, log, _ in res] or [[np.nan]])
        rows.append({'stage': STAGE_LABEL[stage], 'actual_total': int(act.sum()), 'sim_total_median': float(np.median(sims.sum(axis=1))),
                     'sim_total_p10': float(np.percentile(sims.sum(axis=1), 10)),
                     'sim_total_p90': float(np.percentile(sims.sum(axis=1), 90)),
                     'actual_wait_median_d': act_wait.median(), 'sim_wait_median_d': float(np.nanmedian(sim_wait)),
                     'actual_wait_p75_d': act_wait.quantile(.75), 'sim_wait_p75_d': float(np.nanpercentile(sim_wait, 75)),
                     'record_coverage': 1 - sum(params[s]['skip_frac'] * params[s]['n'] for s in sts)
                                        / max(sum(params[s]['n'] for s in sts), 1),
                     'stations': ', '.join(sts)})
        series[stage] = (act, sims)
    return pd.DataFrame(rows), series, months


def plot_stage_validation(key, tab, series, months, data_date, start):
    stages = list(series)
    ncol = 4
    nrow = int(np.ceil(len(stages) / ncol))
    fig, axes = plt.subplots(nrow, ncol, figsize=(20, 3.6 * nrow + 1.2), sharex=True)
    axes = axes.ravel()
    x = np.arange(len(months))
    for ax, stage in zip(axes, stages):
        act, sims = series[stage]
        lo, med, hi = np.percentile(sims, [10, 50, 90], axis=0)
        ax.fill_between(x, lo, hi, color=BLUE, alpha=0.2, lw=0)
        ax.plot(x, med, color=BLUE, lw=2, marker='o', ms=4, label='simulated (median, 10-90%)')
        ax.plot(x, act.values, color=INK, lw=2, marker='s', ms=4, label='actual')
        r = tab[tab['stage'] == STAGE_LABEL[stage]].iloc[0]
        ax.set_title(STAGE_LABEL[stage], fontsize=13, color=INK, loc='left')
        ax.text(0.98, 0.97, f"total: actual {r['actual_total']}, sim {r['sim_total_median']:.0f} "
                f"[{r['sim_total_p10']:.0f}-{r['sim_total_p90']:.0f}]\nmedian wait: actual {r['actual_wait_median_d']:.1f} d, "
                f"sim {r['sim_wait_median_d']:.1f} d"
                + (f"\nrecords missing for ~{100 * (1 - r['record_coverage']):.0f}% of modules" if r['record_coverage'] < 0.85 else ''),
                transform=ax.transAxes, ha='right', va='top', fontsize=9, color=INK)
        ax.set_ylim(0, max(hi.max(), act.max(), 1) * 1.6)
        ax.set_xticks(x)
        ax.set_xticklabels([m.strftime('%b\n%Y') if m.month == 1 or i == 0 else (m.strftime('%b') if i % 2 == 0 else '')
                            for i, m in enumerate(months)], fontsize=9)
        ax.tick_params(axis='y', labelsize=9)
        ax.grid(axis='x', visible=False)
        for side in ('top', 'right'):
            ax.spines[side].set_visible(False)
    for ax in axes[len(stages):]:
        ax.set_visible(False)
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc='upper center', bbox_to_anchor=(0.5, 1.0), ncol=2, fontsize=11, frameon=False)
    fig.suptitle(f"{key.upper()} simulation, step by step: modules per month (all sites), replay from {start:%b %Y}",
                 fontsize=16, color=INK, y=1.04)
    fig.supylabel('modules starting the step per month', fontsize=12)
    fig.text(0.01, -0.03, "Wait = days from the previous step's record to this step's record. Steps a site leaves "
             "unrecorded are bridged in both the data and the model.", fontsize=9.5, color=INK_MUTED)
    add_data_timestamp(fig, data_date)
    fig.tight_layout(rect=(0, 0, 1, 0.97))
    fig.savefig(f"{OUT_DIR}/{key}_stage_validation.png")
    plt.close(fig)


def plot_validation(key, t, res, start, end, data_date):
    months = _months(start, end)
    last = {seq[-1] for seq in CLUSTERS[key]['routes'].values()} | {s for s, v in CLUSTERS[key]['stations'].items()
                                                                     if v['stage'] == 'fc'}
    sims = np.array([_per_month([d for s, d, w in log if s in last], start, months).values for _, log, _ in res])
    actual = t['fc_end'][(t['fc_end'] >= start) & (t['fc_end'] < end)]
    act = actual.groupby(actual.dt.tz_localize(None).dt.to_period('M')).size().reindex(months, fill_value=0)
    fig, axes = plt.subplots(1, 2, figsize=(16, 5.8), gridspec_kw={'width_ratios': [1.6, 1]})
    ax = axes[0]
    x = np.arange(len(months))
    lo, med, hi = np.percentile(sims, [10, 50, 90], axis=0)
    ax.fill_between(x, lo, hi, color=BLUE, alpha=0.2, lw=0, label='simulated, 10-90% of runs')
    ax.plot(x, med, color=BLUE, lw=2, marker='o', ms=6, label='simulated, median')
    ax.plot(x, act.values, color=INK, lw=2, marker='s', ms=6, label='actual')
    ax.set_xticks(x)
    ax.set_xticklabels([m.strftime('%b\n%Y') if m.month == 1 or i == 0 else m.strftime('%b') for i, m in enumerate(months)],
                       fontsize=10)
    ax.set_ylabel('Modules tested at FINAL COLD per month', fontsize=12)
    ax.set_title(f'{key.upper()} replay {start:%b %Y} - {data_date:%b %Y}: completions', fontsize=14, color=INK)
    ax.set_ylim(0, max(hi.max(), act.max()) * 1.3)
    ax.legend(loc='upper left', fontsize=10, frameon=False)
    ax.text(0.99, 0.97, f"total: actual {act.sum()}, simulated {np.median(sims.sum(axis=1)):.0f} "
            f"[{np.percentile(sims.sum(axis=1), 10):.0f}-{np.percentile(sims.sum(axis=1), 90):.0f}]",
            transform=ax.transAxes, ha='right', va='top', fontsize=10.5, color=INK)
    ax = axes[1]
    a = t[(t['arrive'] >= start) & (t['fc_end'] < end)]
    a_tt = ((a['fc_end'] - a['arrive']).dt.total_seconds() / 86400).values
    s_tt = np.concatenate([[d - a0 for d, a0, _ in done if a0 >= 0] for done, _, _ in res] or [[0]])
    bins = np.arange(0, max(np.percentile(s_tt, 99), a_tt.max() if len(a_tt) else 0) + 15, 15)
    ax.hist(s_tt, bins=bins, density=True, color=BLUE, alpha=0.35, label=f'simulated (median {np.median(s_tt):.0f} d)')
    ax.hist(a_tt, bins=bins, density=True, histtype='step', color=INK, lw=2,
            label=f'actual (median {np.median(a_tt) if len(a_tt) else np.nan:.0f} d)')
    ax.set_xlabel('Days from assembly to FINAL COLD', fontsize=12)
    ax.set_title('Time to completion, modules started in the window', fontsize=14, color=INK)
    ax.legend(loc='upper right', fontsize=10, frameon=False)
    for a_ in axes:
        a_.grid(axis='x', visible=False)
        for side in ('top', 'right'):
            a_.spines[side].set_visible(False)
    fig.text(0.01, -0.07, "Actual kit arrivals and the modules already in progress at the window start. Time to completion "
             "is truncated (modules started late cannot finish yet), for actual and simulated alike.\nThe model is "
             "stationary: it reproduces the window's level, not a change of pace inside it.", fontsize=9.5,
             color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/{key}_validation.png")
    plt.close(fig)
    return act, sims


# ---------------------------------------------------------------- scenarios

def summarise(res, n_days):
    rate, tt = [], []
    for done, log, _ in res:
        d = [x for x in done if WARMUP_DAYS <= x[0] < n_days]
        rate.append(len(d) / ((n_days - WARMUP_DAYS) / 30.44))
        tt += [x[0] - x[1] for x in d if x[1] >= WARMUP_DAYS]
    q = pd.DataFrame([r[2] for r in res]).mean()
    return {'rate': np.median(rate), 'rate_p10': np.percentile(rate, 10), 'rate_p90': np.percentile(rate, 90),
            'tt': np.median(tt) if tt else np.nan, 'tt_p75': np.percentile(tt, 75) if tt else np.nan, 'queues': q}


def utilisation(cfg, params, kf, scen, res, n_days, struct=None):
    """Processed per month / capacity per month, per session station, in fully-stocked runs. struct: the
    parameters that set each station's kind in the simulation (whole window)."""
    struct = struct or params
    S = cfg['stations']
    months = (n_days - WARMUP_DAYS) / 30.44
    cnt = {}
    for _, log, _ in res:
        for s, d, _ in log:
            if d >= WARMUP_DAYS:
                cnt[s] = cnt.get(s, 0) + 1
    out = {}
    for s, par in params.items():
        if not struct[s]['active'] or struct[s]['kind'] != 'session' or scen.skipped(s, S[s]):
            continue
        cap = (WEEKDAYS_PM * min(par['p_weekday'] * scen.scale(scen.p_scale, s, S[s]), 1)
               + WEEKENDS_PM * min(par['p_weekend'] * scen.scale(scen.p_scale, s, S[s]), 1)) * par['K_mean'] * kf[s]
        out[s] = cnt.get(s, 0) / len(res) / months / cap if cap > 0 else np.nan
    return pd.Series(out)


def bottlenecks(cfg, util):
    """Per route, the most downstream session station at (nearly) full use when fully stocked."""
    parts = []
    for r, seq in cfg['routes'].items():
        if '#' in r:                       # group-tagged copy of a route: same stations
            continue
        u = util.reindex([s for s in seq if s in util.index]).dropna()
        if len(u):
            # fully stocked, every station upstream of the limit is fed without end and runs near 100%: the limit is
            # the most downstream station at (nearly) full use
            sat = u[u >= 0.95 * u.max()]
            s = sat.index[-1]
            parts.append(f"{r}: {STAGE_LABEL[cfg['stations'][s]['stage']]} {100 * u.max():.0f}%")
    return ' | '.join(parts)


# scenarios still simulated and written to the CSVs, but left out of the plots
PLOT_HIDE = {'IV-only FINAL WARM', 'FINAL COLD without pixel failure analysis', 'IV-only INITIAL WARM'}


def plot_scenarios(key, tab, data_date, load, cal_start):
    tab = tab[~tab['scenario'].isin(PLOT_HIDE)].iloc[::-1].reset_index(drop=True)
    y = np.arange(len(tab))
    fig, axes = plt.subplots(1, 2, figsize=(20, 0.62 * len(tab) + 2.9), sharey=True, gridspec_kw={'width_ratios': [1.35, 1]})
    ax = axes[0]
    base = tab.loc[tab['scenario'] == 'baseline', 'stocked_rate'].iloc[0]
    ax.barh(y, tab['stocked_rate'], height=0.55, color=BLUE, edgecolor='white', linewidth=1.5)
    ax.errorbar(tab['stocked_rate'], y, xerr=[tab['stocked_rate'] - tab['stocked_rate_p10'],
                                              tab['stocked_rate_p90'] - tab['stocked_rate']],
                fmt='none', ecolor=INK, elinewidth=1, capsize=3)
    top = tab['stocked_rate_p90'].max()
    for yi, (_, r) in zip(y, tab.iterrows()):
        ch = '' if r['scenario'] == 'baseline' else f"  ({100 * (r['stocked_rate'] / base - 1):+.0f}%)"
        ax.text(r['stocked_rate_p90'] + top * 0.02, yi + 0.13, f"{r['stocked_rate']:.0f}/mo{ch}", va='center', fontsize=10,
                color=INK)
        ax.text(r['stocked_rate_p90'] + top * 0.02, yi - 0.2, r['bottleneck'], va='center', fontsize=8, color=INK_MUTED)
    ax.set_xlim(0, top * 2.1)
    ax.set_title('Maximum rate when fully stocked\n(modules completing FINAL COLD per month)', fontsize=13, color=INK)
    ax = axes[1]
    ax.barh(y, tab['load_tt'], height=0.55, color=GREEN, edgecolor='white', linewidth=1.5, label='median')
    ax.plot(tab['load_tt_p75'], y, '|', ms=14, mew=2, color=INK, label='75th percentile')
    for yi, (_, r) in zip(y, tab.iterrows()):
        ax.text(r['load_tt_p75'] + 3, yi, f"{r['load_tt']:.0f} d (p75 {r['load_tt_p75']:.0f})", va='center', fontsize=9.5,
                color=INK)
    ax.set_xlim(0, np.nanmax(tab['load_tt_p75'].values) * 1.4)
    ax.set_title(f'Time assembly -> FINAL COLD at a fixed supply of {load:.0f} assembled modules/month\n({LOAD_FRAC:.0%} of the baseline maximum)',
                 fontsize=13, color=INK)
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.06), ncol=2, fontsize=10, frameon=False)
    for a in axes:
        a.grid(axis='y', visible=False)
        for side in ('top', 'right'):
            a.spines[side].set_visible(False)
    axes[0].set_yticks(y)
    axes[0].set_yticklabels(tab['scenario'], fontsize=11.5)
    fig.suptitle(f'{key.upper()} cluster production simulation: effect of QC changes', fontsize=17, color=INK, y=1.02)
    fig.text(0.01, -0.06, f"{N_RUNS} runs per scenario (half for fully stocked); bars = median, whiskers = 10-90% of runs. "
             "Grey: per route, the busiest step and how much of its capacity is used when fully stocked (~100% = the limit).\n"
             "A scenario whose maximum is below the fixed supply builds a growing queue, so its time to completion grows "
             f"with the run length. Calibrated from test timestamps since {cal_start:%b %Y}; see simulate_production.py.",
             fontsize=9.5, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/{key}_scenarios.png")
    plt.close(fig)


def plot_queues(key, cfg, queues, data_date, load):
    df = pd.DataFrame(queues).T
    df = df.loc[[i for i in df.index if i not in PLOT_HIDE]]
    df = df[[s for s in station_order(cfg) if s in df.columns]]
    df = df.loc[:, df.max() > 0.5]
    fig, ax = plt.subplots(figsize=(max(14, 0.75 * df.shape[1] + 4), 0.55 * len(df) + 3.2))
    im = ax.imshow(df.values, aspect='auto', cmap=plt.get_cmap('YlGnBu'))
    ax.grid(False)
    ax.set_xticks(range(df.shape[1]))
    ax.set_xticklabels([f"{cfg['stations'][c]['site']} {STAGE_LABEL[cfg['stations'][c]['stage']]}" for c in df.columns],
                       rotation=40, ha='right', fontsize=10)
    ax.set_yticks(range(len(df)))
    ax.set_yticklabels(df.index, fontsize=11)
    for i in range(df.shape[0]):
        for j in range(df.shape[1]):
            v = df.values[i, j]
            ax.text(j, i, f"{v:.0f}", ha='center', va='center', fontsize=9.5,
                    color='white' if v > 0.6 * df.values.max() else INK)
    cb = fig.colorbar(im, ax=ax, fraction=0.03, pad=0.01)
    cb.set_label('mean modules waiting', fontsize=11)
    ax.set_title(f'{key.upper()}: where modules wait, per scenario (simulated, supply {load:.0f} kits/month)', fontsize=15,
                 color=INK)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/{key}_queues.png")
    plt.close(fig)


# ---------------------------------------------------------------- sign-off cross-check

CROSSCHECK = {'glue': 'ASSEMBLY', 'wb': 'WIREBONDING', 'iw_end': 'INITIAL_WARM', 'mask': 'PARYLENE_MASKING',
              'coat': 'PARYLENE_COATING', 'unmask': 'PARYLENE_UNMASKING', 'ppw_end': 'POST_PARYLENE_WARM',
              'tc_end': 'THERMAL_CYCLES', 'fw_end': 'FINAL_WARM', 'fc_end': 'FINAL_COLD'}
CROSSCHECK_CLUSTERS = ['UK', 'USA', 'FRANCE', 'GERMANY_BMBF', 'GERMANY_MPI', 'ITALY', 'JAPAN', 'CERN']


def signoff_crosscheck(since=pd.Timestamp('2025-05-01', tz='UTC')):
    """Per cluster and step: share of signed-off modules with the test / process record, and how close
    the stage sign-off is to the record. Steps with low coverage use the sign-off in the simulation."""
    rows = []
    for c in CROSSCHECK_CLUSTERS:
        cfg = dict(CLUSTERS['uk'], code=f'PIXEL_MODULE_{c}', ship_sites=[], route_by='home')
        t, data_date = build_timeline(cfg)
        t = t[t['cts'] >= since]
        for ev, stage in CROSSCHECK.items():
            rec = t[ev].where(t[f'{ev}_src'] == 'record')
            so = t[ev].where(t[f'{ev}_src'] == 'sign-off')
            n_so = int((t[f'{ev}_src'] != '').sum())
            rows.append({'cluster': c, 'step': STAGE_LABEL[STAGE_OF_EVENT[ev]], 'modules': n_so,
                         'record_coverage': rec.notna().sum() / max(n_so, 1)})
    sigs = {}
    for c in CROSSCHECK_CLUSTERS:
        cfg = dict(CLUSTERS['uk'], code=f'PIXEL_MODULE_{c}', ship_sites=[], route_by='home')
        t, data_date = build_timeline_raw(cfg)
        t = t[t['cts'] >= since]
        for ev, stage in CROSSCHECK.items():
            d = ((t[f'so_{stage}'] - t[ev]).dt.total_seconds() / 86400).dropna()
            sigs[(c, STAGE_LABEL[STAGE_OF_EVENT[ev]])] = (d.median() if len(d) else np.nan,
                                                         (d.abs() <= 2).mean() if len(d) else np.nan)
    r = pd.DataFrame(rows)
    r['signoff_minus_record_median_d'] = [sigs[(a, b)][0] for a, b in zip(r['cluster'], r['step'])]
    r['signoff_within_2d'] = [sigs[(a, b)][1] for a, b in zip(r['cluster'], r['step'])]
    r.round(3).to_csv(f"{OUTPUT}/sim_signoff_crosscheck.csv", index=False)
    plot_crosscheck(r, data_date, since)
    return r


STAGE_OF_EVENT = {'glue': 'assembly', 'wb': 'wirebond', 'iw_end': 'iw', 'mask': 'mask', 'coat': 'coat', 'unmask': 'unmask',
                  'ppw_end': 'ppw', 'tc_end': 'tc', 'fw_end': 'fw', 'fc_end': 'fc'}


def build_timeline_raw(cfg):
    """Records only (no sign-off fallback) plus the sign-off times, for the cross-check."""
    t, data_date = build_timeline(cfg)
    m, bm, fx, _ = load_data()
    m, bm, fx = filter_components(m, bm, fx)
    m, bm = apply_cern_japan_cluster(m, bm)
    so = signoff_times(m.set_index('MODULE.serialNumber').loc[t.index, 'MODULE.stages'])
    for ev in CROSSCHECK:
        t[ev] = t[ev].where(t[f'{ev}_src'] == 'record')
    for stage in so.columns:
        t[f'so_{stage}'] = so[stage]
    return t, data_date


def plot_crosscheck(r, data_date, since):
    steps = [STAGE_LABEL[STAGE_OF_EVENT[e]] for e in CROSSCHECK]
    fig, axes = plt.subplots(1, 2, figsize=(18, 6.5))
    for ax, col, title, fmt in ((axes[0], 'record_coverage', 'Share of signed-off modules with the test / process record',
                                 '{:.0%}'),
                                (axes[1], 'signoff_within_2d', 'Share where the stage sign-off is within 2 days of the record',
                                 '{:.0%}')):
        piv = r.pivot(index='step', columns='cluster', values=col).reindex(index=steps, columns=CROSSCHECK_CLUSTERS)
        im = ax.imshow(piv.values, aspect='auto', cmap=plt.get_cmap('YlGnBu'), vmin=0, vmax=1)
        ax.grid(False)
        ax.set_xticks(range(piv.shape[1]))
        ax.set_xticklabels([c.replace('_', ' ') for c in piv.columns], rotation=30, ha='right', fontsize=11)
        ax.set_yticks(range(piv.shape[0]))
        ax.set_yticklabels(piv.index, fontsize=11)
        for i in range(piv.shape[0]):
            for j in range(piv.shape[1]):
                v = piv.values[i, j]
                ax.text(j, i, '' if pd.isna(v) else fmt.format(v), ha='center', va='center', fontsize=10,
                        color='white' if (not pd.isna(v) and v > 0.6) else INK)
        ax.set_title(title, fontsize=13, color=INK)
    fig.colorbar(im, ax=axes, fraction=0.02, pad=0.01)
    fig.suptitle(f'Test / process records vs stage sign-offs, quad modules created since {since:%b %Y}', fontsize=16,
                 color=INK, y=1.02)
    fig.text(0.01, -0.04, "Left: where coverage is low, the simulation uses the stage sign-off instead. Right: sign-offs close "
             "to the record are a good stand-in; parylene sign-offs are often entered in bulk weeks later.",
             fontsize=10, color=INK_MUTED)
    add_data_timestamp(fig, data_date)
    fig.savefig(f"{OUT_DIR}/signoff_crosscheck.png")
    plt.close(fig)


# ---------------------------------------------------------------- main

# ---------------------------------------------------------------- projection with the bare module delivery plan

PLAN_CSV = f'{METADATA}/bm_delivery_plan.csv'      # copies of the bare module delivery plans (Google sheet): 150um quads
TARGETS_JSON = f'{METADATA}/module_targets.json'   # modules to install / deliver (installed + spares) / build per cluster
PLAN_END = pd.Timestamp('2028-01-01', tz='UTC')  # project until the end of 2027
FQC_STAGES = {'ppw', 'tc', 'fw', 'fc'}   # tests after parylene: current capacity capped at FQC_CAP x best 30 days
FQC_CAP = 1.2
STALE_DAYS = 180                                 # WIP with no recorded step for this long is not projected
LOST = '#8a8984'                                 # modules lost to UNHAPPY / GRAVEYARD in the projection plots
PROJ_LABEL = {REUSE_STANDS: 'skip FINAL WARM + reuse freed stand time (IW / PPW)',
              REUSE_PEOPLE: 'skip FINAL WARM + reuse freed time (IW / PPW / (un)masking)'}
PROJ_PLOT = ['baseline', 'baseline, assembly at demonstrated pace', 'skip FINAL WARM', REUSE_STANDS, REUSE_PEOPLE,
             'baseline, supply split by site capacity', 'skip FINAL WARM, supply split by site capacity']


def load_plan(row, path=PLAN_CSV):   # path: 150um or 100um (thin) plan
    """Monthly planned deliveries (Period -> count) for one cluster row of the 'Bare Module delivery plan'
    table, plus its 'Required to install' and 'Required /w spares & Yield' totals."""
    import csv
    rows = list(csv.reader(open(path)))
    i0 = next(i for i, r in enumerate(rows) if any('delivery plan' in c for c in r))
    years, head = rows[i0 + 1], rows[i0 + 2]
    year, months = None, []
    for j, c in enumerate(head):
        if years[j].strip().isdigit():
            year = int(years[j])
        if year and c in ('Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'):
            months.append((j, pd.Period(f'{year}-{c}', 'M')))
    r = next(r for r in rows[i0 + 3:] if len(r) > 1 and r[1].strip() == row)
    num = lambda x: float(x.replace(',', '')) if x.strip() else 0.0
    plan = pd.Series({p_: num(r[j]) for j, p_ in months})
    req = {k: num(r[head.index(k)]) for k in ('Required to install', 'Required /w spares & Yield') if k in head}
    return plan, req


def group_routes(cfg):
    """Each route -> reporting group label: an exact route pattern wins, then a 'SITE>' prefix, then '' (all)."""
    out = {}
    for r in cfg['routes']:
        if '#' in r:
            out[r] = r.split('#', 1)[1]
            continue
        g = next((lab for lab, _, pat in cfg['groups'] if pat == r), None) \
            or next((lab for lab, _, pat in cfg['groups'] if pat and pat.endswith('>') and r.startswith(pat)), None) \
            or next((lab for lab, _, pat in cfg['groups'] if pat == ''), None)
        out[r] = g
    return out


def _reach(cum, months, tgt):
    """Median month at which the cumulative count reaches tgt ('after <last month>' if most runs do not)."""
    hit = [months[np.argmax(c >= tgt)] if (c >= tgt).any() else None for c in cum]
    ok = sorted(h for h in hit if h is not None)
    return (str(ok[len(ok) // 2]) if len(ok) > len(hit) / 2 else f'after {months[-1]}'), len(ok) / len(hit)


def project_plan(key, cfg, t, params, latest, shares, routes, stock, end, data_date, scenarios=None):
    """From the data date: work in progress + bare modules on hand + planned deliveries (one shipment mid-month),
    at current capacities (best of the last two quarters), per scenario. Results per reporting group are also saved for the
    all-cluster summary (output/sim_<key>_projection_runs.pkl)."""
    targets = json.load(open(TARGETS_JSON))
    entries = [(e[0], e[1], e[2] if len(e) > 2 else None) for e in cfg['plan']]
    plans = [(load_plan(row, path)[0], rt) for path, row, rt in entries]
    plan = plans[0][0]
    for p_, _ in plans[1:]:
        plan = plan.add(p_, fill_value=0)
    groups = [(lab, code) for lab, code, _ in cfg['groups']]
    req = {'Required to deliver': sum(targets[c]['deliver'] for _, c in groups),
           'Required to build (with yield)': sum(targets[c]['build'] for _, c in groups)}
    m0 = pd.Period(end.tz_localize(None), 'M')
    n_days = (PLAN_END - end).days
    rng = np.random.default_rng(13)
    names = list(routes)
    pr = np.array([routes[r] for r in names], dtype=float)
    pr = pr / pr.sum()

    def plan_arrivals(rts, seed=13):
        """Planned deliveries as (day, route): one shipment mid-month. A plan row with its own route keeps it;
        otherwise home-routed clusters split by `rts` and the others draw the route in the simulation."""
        g = np.random.default_rng(seed)
        q = np.array([rts.get(r, 0) for r in names], dtype=float)
        q = q / q.sum()
        out = []
        for p_, rt in plans:
            for mo, n in p_[p_.index >= m0].items():
                d = max(0, (mo.to_timestamp().tz_localize('UTC') + pd.Timedelta(days=14) - end).days)
                for _ in range(int(n)):
                    out.append((d, rt if rt else names[g.choice(len(names), p=q)] if cfg['route_by'] == 'home' else None))
        return out
    init = initial_wip(t, cfg, params, end, routes, np.random.default_rng(11), stale_days=STALE_DAYS)
    init += [(resolve_route(r, names, pr, rng), 0) for r in stock_routes(cfg, stock)]
    good = t['fc_end'].notna() & ~t['failed']
    done_before = int(good.sum())
    months = pd.period_range(m0, pd.Period(PLAN_END.tz_localize(None), 'M') - 1, freq='M')
    g_of = group_routes(cfg)
    grp = t['group'] if 'group' in t else pd.Series(groups[0][0], index=t.index)
    saved = {'months': months, 'groups': {lab: {'code': code, 'done_before': int((good & (grp == lab)).sum()),
                                                'lost_before': int((t['failed'] & (t['failed_at'] < end) & (grp == lab)).sum()),
                                                'deliver': targets[code]['deliver'], 'build': targets[code]['build'],
                                                'comp': {}} for lab, code in groups}}
    rows, series, lost = [], {}, {}
    d_apr = (pd.Timestamp('2027-05-01', tz='UTC') - end).days
    for sc in scenarios or cfg['scenarios']:
        kf = k_factors(cfg, params, sc, shares)
        arrivals = plan_arrivals(sc.routes) if sc.routes and cfg['route_by'] == 'home' else plan_arrivals(routes)
        res = run_many(cfg, params, kf, sc.routes or routes, arrivals, n_days, end, sc, N_RUNS, seed=17, initial=init,
                       segments=latest)
        comp = np.array([_per_month([d for d, _, _ in done], end, months).values for done, _, _ in res])
        fail = np.array([_per_month([d for s_, d, _ in log if s_ == '_fail'], end, months).values for _, log, _ in res])
        series[sc.name] = comp
        lost[sc.name] = fail
        apr = months.get_loc(pd.Period('2027-04', 'M'))
        supply_apr = len(init) + sum(1 for d, _ in arrivals if d < d_apr)
        row = {'scenario': sc.name, 'completed_before': done_before,
               'projected_by_2027-04': float(np.median(comp[:, :apr + 1].sum(axis=1))),
               'projected_by_2027-12': float(np.median(comp.sum(axis=1))),
               'in_pipeline_2027-04-30': float(np.median(supply_apr - comp[:, :apr + 1].sum(axis=1)
                                                         - fail[:, :apr + 1].sum(axis=1))),
               'peak_monthly': float(np.median(comp.max(axis=1)))}
        for r in cfg['routes']:
            row[f'by_2027-04_{r}'] = float(np.median([sum(1 for d, _, rr in done if rr == r and d < d_apr) for done, _, _ in res]))
            row[f'supply_to_2027-04_{r}'] = (sum(1 for rr, _ in init if rr == r)
                                            + sum(1 for d, rr in arrivals if rr == r and d < d_apr))
        row['required_to_deliver'] = req['Required to deliver']
        row['month_reaching_it_median'], row['frac_runs_reaching_it'] = _reach(done_before + comp.cumsum(axis=1), months,
                                                                               req['Required to deliver'])
        if sc.name == 'baseline':
            n_wip_proj = len(init) - len(stock)
            stale = int((t['arrive'] < end).sum() - good.sum() - (t['failed'] & (t['failed_at'] < end)).sum() - n_wip_proj)
            acc = {'bare modules received at the sites (data)': int(t['bm_arrive'].lt(end).sum() + stock['arrive'].lt(end).sum()),
                   'modules assembled (data)': int((t['arrive'] < end).sum()),
                   'passed FINAL COLD before the data date': done_before,
                   'failed before the data date (UNHAPPY / GRAVEYARD)': int((t['failed'] & (t['failed_at'] < end)).sum()),
                   'in progress, projected': n_wip_proj,
                   'in progress, left out (no step for 180 d)': stale,
                   'bare modules on hand, projected': len(stock),
                   'planned bare module deliveries, projected': len(arrivals),
                   'projected: pass FINAL COLD by Dec 2027': float(np.median(comp.sum(axis=1))),
                   'projected: fail (UNHAPPY / GRAVEYARD) by Dec 2027': float(np.median(fail.sum(axis=1))),
                   'projected: still in the pipeline at Dec 2027': float(np.median(len(init) + len(arrivals) - comp.sum(axis=1)
                                                                                    - fail.sum(axis=1)))}
            pd.Series(acc).to_csv(f"{OUTPUT}/sim_{key}_accounting.csv", header=['modules'])
        msg = []
        for lab, code in groups:
            gc = np.array([_per_month([d for d, _, rr in done if g_of.get(rr) == lab], end, months).values
                           for done, _, _ in res])
            g = saved['groups'][lab]
            g['comp'][sc.name] = gc
            if sc.name == 'baseline':
                g['shipped'] = np.array([_per_month([d for s_, d, _ in log if s_ == '_ship'], end, months).values
                                         for _, log, _ in res])
            g.setdefault('lost', {})[sc.name] = np.array([_per_month([d for s_, d, rr in log if s_ == '_fail' and
                                                                       g_of.get(rr) == lab], end, months).values
                                                          for _, log, _ in res])
            row[f'{lab}: deliver target reached'] = _reach(g['done_before'] + gc.cumsum(axis=1), months, g['deliver'])[0]
            msg.append(f"{lab} {g['deliver']} {row[f'{lab}: deliver target reached']}")
        rows.append(row)
        print(f"  {sc.name}: by Apr 2027 {row['projected_by_2027-04']:.0f}, by Dec 2027 {row['projected_by_2027-12']:.0f} "
              f"(+{done_before} done); in pipeline 30 Apr 2027: {row['in_pipeline_2027-04-30']:.0f}; "
              f"'required to deliver' reached: {'; '.join(msg)}")
    tab = pd.DataFrame(rows)
    tab.round(2).to_csv(f"{OUTPUT}/sim_{key}_plan_projection.csv", index=False)
    with open(f"{OUTPUT}/sim_{key}_projection_runs.pkl", 'wb') as fh:
        pickle.dump(saved, fh)
    plot_projection(key, t, stock, plan, req, series, months, done_before, data_date, len(init) - len(stock), lost=lost)
    if len(groups) > 1:     # one projection per flow
        st_g = pd.Series(stock_routes(cfg, stock), index=stock.index, dtype=object).map(
            lambda r: g_of.get(r) or next((g_of[x] for x in g_of if isinstance(r, str) and x.startswith(r)), None))
        wip_g = pd.Series([g_of.get(r) for r, _ in init[:len(init) - len(stock)]])
        dv = cfg.get('divert')
        for lab, code in groups:
            pl = None
            for p_, rt in plans:
                if rt and g_of.get(rt) == lab:
                    pl = p_ if pl is None else pl.add(p_, fill_value=0)
            g = saved['groups'][lab]
            tg_, sg_, sup = t[grp == lab], stock[st_g == lab], ('bare modules received (data)', 'bare modules planned (delivery plan)')
            if dv and g_of.get(dv['from']) == lab:
                sup = (f'bare modules received at {dv["from"].split(">")[0]} (all its flows)', 'bare modules planned (all its flows)')
                tg_ = t[t['route'].map(g_of).isin({lab, g_of.get(dv['to'])}) & (t['home'] == dv['from'].split('>')[0])]
                sg_ = stock[st_g.isin({lab, g_of.get(dv['to'])})]
                pl = plan * 0
                for p_, rt in plans:
                    if rt and g_of.get(rt) in (lab, g_of.get(dv['to'])):
                        pl = pl.add(p_, fill_value=0)
            if dv and g_of.get(dv['to']) == lab:      # fed by modules shipped from the other flow
                # simulated arrivals (baseline median): the quota, as long as the other flow has modules to send
                pl = pd.Series(np.median(g['shipped'], axis=0), index=months).reindex(plan.index.union(months), fill_value=0)
                tg_ = t[grp == lab].copy()
                tg_['bm_arrive'] = tg_['tc_start']          # received: first step at the final QC site
                sg_ = stock.iloc[:0]
                sup = ('modules received from Japan (data: first step at CERN)',
                       f"arrivals from {dv['from'].split('>')[0]}, simulated (shipping plan: 40 in Dec 2026, then 70/month; "
                       f"{dv.get('left', dv['total'])} in total)")
            plot_projection(key, tg_, sg_, pl if pl is not None else plan * 0,
                            {'Required to deliver': g['deliver'], 'Required to build (with yield)': g['build']},
                            g['comp'], months, g['done_before'], data_date, int((wip_g == lab).sum()), title=lab,
                            fname=f"{key}_{lab.lower().replace('+', '_').replace(' ', '_')}_plan_projection.png", supply=sup,
                            lost=g.get('lost'))
    return tab


def plot_projection(key, t, stock, plan, req, series, months, done_before, data_date, n_wip, title=None, fname=None,
                    supply=('bare modules received (data)', 'bare modules planned (delivery plan)'), lost=None):
    hist0 = pd.Period('2025-05', 'M')
    m_end = months[0]
    hmonths = pd.period_range(hist0, m_end - 1, freq='M')
    arr = pd.concat([t['bm_arrive'], stock['arrive']]).dropna()
    got = arr.dt.tz_localize(None).dt.to_period('M').value_counts().reindex(hmonths, fill_value=0)
    good = t.loc[t['fc_end'].notna() & ~t['failed'], 'fc_end']
    fc = good.dt.tz_localize(None).dt.to_period('M').value_counts().reindex(hmonths, fill_value=0)
    bad = t.loc[t['failed'] & t['failed_at'].notna(), 'failed_at'].dt.tz_localize(None).dt.to_period('M')
    lost_h = bad.value_counts().reindex(hmonths, fill_value=0)
    lost_before = int((bad < hist0).sum())
    allm = hmonths.append(months)
    x = {m: i for i, m in enumerate(allm)}
    fig, axes = plt.subplots(2, 1, figsize=(15, 11), sharex=True)
    cols = [BLUE, ORANGE, '#1baf7a', '#e87ba4', '#6250d6', '#008300', '#eda100', '#e34948']
    marks = ['o', 's', '^', 'D', 'v', 'P', 'X', '*']
    ax = axes[0]
    ax.bar([x[m] for m in hmonths], got.values, width=0.8, color='#c9c8c3', edgecolor='white', lw=1.5,
           label=supply[0])
    pf = plan.reindex(months, fill_value=0)
    ax.bar([x[m] for m in months], pf.values, width=0.8, color='white', edgecolor='#9a9893', lw=1.2, hatch='///',
           label=supply[1])
    ax.plot([x[m] for m in hmonths], fc.values, color=INK, lw=2, marker='s', ms=5, label='FINAL COLD passed (data)')
    ax.plot([x[m] for m in hmonths], lost_h.values, color=LOST, lw=1.6, marker='x', ms=5,
            label='lost: UNHAPPY / GRAVEYARD (data)')
    lost = lost or {}
    if 'baseline' in lost:
        ax.plot([x[m] for m in months], np.median(lost['baseline'], axis=0), color=LOST, lw=1.6, ls='--', marker='x', ms=5,
                label='lost: UNHAPPY / GRAVEYARD (projected, baseline)')
    for (name, comp), c, mk in zip([(n, series[n]) for n in PROJ_PLOT if n in series], cols, marks):
        lo, med, hi = np.percentile(comp, [10, 50, 90], axis=0)
        xs = [x[m] for m in months]
        if name == 'baseline':
            ax.fill_between(xs, lo, hi, color=c, alpha=0.15, lw=0)
        ax.plot(xs, med, color=c, lw=2, marker=mk, ms=5, label=f'projected: {PROJ_LABEL.get(name, name)}')
    ax.set_ylabel('modules per month', fontsize=12)
    ax.set_title(f'{title or key.upper()}: supply and modules passing FINAL COLD, per month', fontsize=14,
                 color=INK, loc='left')
    ax.legend(loc='upper left', fontsize=9.5, frameon=False, ncol=2)
    ax.set_ylim(0, ax.get_ylim()[1] * 1.35)
    ax = axes[1]
    before = int((arr.dt.tz_localize(None).dt.to_period('M') < hist0).sum())
    cum_sup = got.cumsum() + before
    base_sup = cum_sup.iloc[-1] if len(cum_sup) else 0
    ax.step([x[m] for m in hmonths], cum_sup.values, where='mid', color='#9a9893', lw=2, label=supply[0])
    ax.step([x[m] for m in months], base_sup + pf.cumsum().values, where='mid', color='#9a9893', lw=2, ls='--',
            label='+ planned deliveries')
    cfc = fc.cumsum()
    off = done_before - (cfc.iloc[-1] if len(cfc) else 0)    # passed before May 2025
    cum_lost = lost_before + lost_h.cumsum()
    n_lost = cum_lost.iloc[-1] if len(cum_lost) else lost_before
    ax.plot([x[m] for m in hmonths], cfc.values + off + cum_lost.values, color=INK, lw=2,
            label='all modules completed: passed FINAL COLD or lost (data)')
    ax.plot([x[m] for m in hmonths], cum_lost.values, color=LOST, lw=1.6, marker='x', ms=4,
            label='lost: UNHAPPY / GRAVEYARD (data)')
    if 'baseline' in lost:
        ax.plot([x[m] for m in months], n_lost + np.median(lost['baseline'].cumsum(axis=1), axis=0), color=LOST, lw=1.6,
                ls='--', marker='x', ms=4, label='lost: UNHAPPY / GRAVEYARD (projected, baseline)')
    for (name, comp), c, mk in zip([(n, series[n]) for n in PROJ_PLOT if n in series], cols, marks):
        cum = done_before + n_lost + (comp + lost.get(name, 0)).cumsum(axis=1)    # passed + lost
        lo, med, hi = np.percentile(cum, [10, 50, 90], axis=0)
        xs = [x[m] for m in months]
        if name == 'baseline':
            ax.fill_between(xs, lo, hi, color=c, alpha=0.15, lw=0)
        ax.plot(xs, med, color=c, lw=2, marker=mk, ms=4, label=f'all completed, projected: {PROJ_LABEL.get(name, name)}')
    for k, ls_ in (('Required to deliver', ':'), ('Required to build (with yield)', '-.')):
        if req.get(k):
            ax.axhline(req[k], color=INK_MUTED, lw=1.2, ls=ls_)
            ax.text(0, req[k], f'{k.lower()}: {req[k]:.0f}', va='bottom', ha='left', fontsize=9.5, color=INK_MUTED)
    ax.set_ylim(top=max(ax.get_ylim()[1], 1.08 * max(req.values())))     # keep 'required to build' on the axis
    ax.set_ylabel('cumulative modules', fontsize=12)
    ax.set_title('Cumulative, all modules completed since the start of production (passed FINAL COLD or lost to UNHAPPY / '
                 'GRAVEYARD)', fontsize=14, color=INK, loc='left')
    ax.legend(loc='upper center', bbox_to_anchor=(0.5, -0.1), fontsize=9.5, frameon=False, ncol=2)
    ax.set_xticks(range(len(allm)))
    ax.set_xticklabels([m.strftime('%b\n%Y') if m.month == 1 or i == 0 else (m.strftime('%b') if m.month % 3 == 1 else '')
                        for i, m in enumerate(allm)], fontsize=9.5)
    for a in axes:
        a.axvline(x[m_end] - 0.5, color=INK_MUTED, lw=1)
        a.grid(axis='x', visible=False)
        for side in ('top', 'right'):
            a.spines[side].set_visible(False)
    axes[1].text(x[m_end] - 0.3, 0.02, f'data date {data_date}', fontsize=9, color=INK_MUTED, va='bottom',
                 transform=axes[1].get_xaxis_transform())
    fig.text(0.01, -0.075, f"Projection: {N_RUNS} runs at current capacities (per station the better of the last two quarters, at least its best 30 days, "
             f"tests after parylene at most {FQC_CAP}x it; no further growth); start = {n_wip} modules "
             f"in progress (no step for {STALE_DAYS} d: left out) + {len(stock)} bare modules on hand; each month's planned delivery "
             "arrives mid-month. Flexes assumed available.\n'Assembly at demonstrated pace' keeps assembly at its calibrated rate; "
             "otherwise sites assemble whenever bare modules are there. Bands: 10-90% of runs (baseline).",
             fontsize=9.5, color=INK_MUTED, va='top')
    add_data_timestamp(fig, data_date)
    fig.tight_layout()
    fig.savefig(f"{OUT_DIR}/{fname or key + '_plan_projection.png'}")
    plt.close(fig)


def reuse_factors(cfg, cur):
    """K multipliers for the REUSE_* scenarios (see the comment there), per station, plus a log of what moved
    where. Sites with their own skip-FINAL-WARM rule (scenario_k, e.g. CERN) already use the freed time."""
    try:
        act = pd.read_csv(f'{OUTPUT}/etest_active_time.csv').set_index(['cluster', 'stage'])['active_h']
        cap_ = pd.read_csv(f'{OUTPUT}/test_capacity.csv').set_index('institution')['cluster']
        lanes = pd.read_csv(f'{OUTPUT}/stand_lanes.csv').set_index(['institution', 'kind'])['changeover_h']
    except FileNotFoundError:
        return {}, {}, []
    own = set(cfg.get('scenario_k', {}).get('skip FINAL WARM', {}))
    own_sites = {cfg['stations'][k]['site'] for k in own}
    S = cfg['stations']

    def hours(inst, stage):
        cl = cap_.get(inst)
        h = act.get((cl, stage), act.get(('All clusters', stage), 2.0))
        return float(h) + float(lanes.get((inst, 'warm'), 1.0))
    out = {REUSE_STANDS: {}, REUSE_PEOPLE: {}}
    log = []
    for f, spec in S.items():
        if spec['stage'] != 'fw' or not cur[f].get('active') or spec['site'] in own_sites:
            continue
        site, inst = spec['site'], SITE_CODE.get(spec['site'], spec['site'])
        rate = max(cur[f].get('peak30_pm', 0) or 0, cur[f].get('rate_pm', 0) or 0)
        freed = rate * hours(inst, 'FINAL_WARM')
        for scen, stages in ((REUSE_STANDS, ('iw', 'ppw')), (REUSE_PEOPLE, ('iw', 'ppw', 'mask', 'unmask'))):
            cand = [k for k, v in S.items() if v['site'] == site and v['stage'] in stages and cur[k].get('active')
                    and cur[k].get('kind') == 'session' and cur[k].get('capacity_pm', 0) > 0]
            if not cand or freed <= 0:
                continue
            eff = lambda k: cur[k]['capacity_pm'] / max(1 - cur[k].get('skip_frac', 0), 0.05)
            k = min(cand, key=eff)
            per = HANDLING_H[S[k]['stage']] if S[k]['stage'] in HANDLING_H else hours(inst, 'INITIAL_WARM' if S[k]['stage'] == 'iw'
                                                                                          else 'FINAL_WARM')
            gain = freed / per
            out[scen][k] = out[scen].get(k, 1.0) * (1 + gain / cur[k]['capacity_pm'])
            log.append({'scenario': scen, 'site': site, 'FINAL WARM / month': rate, 'freed h / month': freed,
                        'to station': k, 'capacity before': cur[k]['capacity_pm'], 'gain / month': gain})
    return out[REUSE_STANDS], out[REUSE_PEOPLE], log


def run_cluster(key):
    cfg = CLUSTERS[key]
    t, data_date = build_timeline(cfg)
    end = pd.Timestamp(data_date, tz='UTC')
    cal_start = (pd.Timestamp(os.environ['SIM_CAL_START'], tz='UTC') if os.environ.get('SIM_CAL_START')
                 else (end - pd.DateOffset(months=cfg['cal_months'])).normalize())
    # Supply: bare module arrival at the assembly site (else the first recorded step), so assembly is a
    # calibrated station; unassembled bare modules there are supply too. Flexes are assumed available.
    stock = BM_STOCK[cfg['code']]
    first = first_of(t, ['glue', 'wb', 'iw_start', 'mask', 'coat', 'unmask', 'ship_arrive', 'ppw_start',
                         'tc_start', 'fw_start', 'fc_start'])
    t['arrive'] = t['bm_arrive'].where(t['bm_arrive'] <= first, first).fillna(first)
    if cfg.get('generic'):
        cfg, t = make_generic(cfg, t, cal_start, end)
        if cfg.get('divert'):
            # the total is all new modules: the earlier Japan-CERN modules went to GRAVEYARD (cell isolation issue,
            # Oct 2026) and do not count against it
            dv = dict(cfg['divert'])
            fsite = dv['to'].split('>')[1]
            tested = (t[['tc_site', 'fw_site', 'fc_site']] == fsite).any(axis=1) & (t['route'] == dv['to'])
            dv['left'] = dv['total']
            # once the 'from' flow has its own deliver target, the rest of its modules are kept for the 'to' flow
            fg = next(c for _, c, r in cfg['groups'] if r == dv['from'])
            good = t['fc_end'].notna() & ~t['failed'] & (t['route'] == dv['from'])
            dv['from_need'] = max(0, json.load(open(TARGETS_JSON))[fg]['deliver'] - int(good.sum()))
            cfg['divert'] = dv
            print(f"  {dv['from']} -> {dv['to']}: {dv['left']} to ship ({int(tested.sum())} earlier ones tested at {fsite})")
        if cfg.get('priority'):
            cfg['priority'] = dict(cfg['priority'], **{'from': str(end)})
        CLUSTERS[key] = cfg
        print(f"\n{key}: routes", {r: ' > '.join(seq) for r, seq in cfg['routes'].items()})
    params, t = calibrate_bridged(t, cfg, cal_start, end)
    for s_, v in cfg.get('fixed_params', {}).items():
        params[s_] = dict(fixed_station(params[next(k for k in cfg['stations'] if k != s_ and
                                                     cfg['stations'][k]['stage'] == cfg['stations'][s_]['stage'])], v),
                          station=s_, site=cfg['stations'][s_]['site'])
    shares = test_time_shares(cfg)
    arr = t[(t['arrive'] >= cal_start) & (t['arrive'] < end)]
    known = arr['route'].where(arr['route'].isin(cfg['routes']))
    if cfg['route_by'] == 'home':
        routes = known.value_counts(normalize=True).reindex(list(cfg['routes']), fill_value=0).to_dict()
    else:
        done = t[(first_of(t, ['tc_start', 'ship_arrive', 'fw_start']) >= cal_start)]['route']
        routes = done.value_counts(normalize=True).reindex(list(cfg['routes']), fill_value=0).to_dict()
    cal = pd.DataFrame([{k: v for k, v in p.items() if k not in ('K', 'service_days', 'gaps', 'events', 'waits')}
                        for p in params.values()])
    cal.round(3).to_csv(f"{OUTPUT}/sim_{key}_stations.csv", index=False)
    print(f"\n===== {key.upper()}: calibrated {cal_start:%Y-%m-%d} .. {data_date}, split {({k: round(v, 2) for k, v in routes.items()})}")
    print(cal[['station', 'kind', 'active', 'n', 'skip_frac', 'p_weekday', 'p_weekend', 'K_observed_mean', 'K_mean',
               'binding_day_frac', 'capacity_pm', 'gap_median_d', 'fail_frac', 'mean_queue']].round(2).to_string(index=False))

    # replay with actual arrivals and WIP
    base = REPLAY
    kf = k_factors(cfg, params, base, shares)
    n_days = (end - cal_start).days
    arrivals = list(zip(((arr['arrive'] - cal_start).dt.days).values,
                        [r if cfg['route_by'] in ('home', 'path') and isinstance(r, str)
                         else (f'{h}>' if cfg['route_by'] == 'path' else None) for r, h in zip(known, arr['home'])]))
    st_in = stock[(stock['arrive'] >= cal_start) & (stock['arrive'] < end)]
    arrivals += list(zip(((st_in['arrive'] - cal_start).dt.days).values, stock_routes(cfg, st_in)))
    init = initial_wip(t, cfg, params, cal_start, routes, np.random.default_rng(11))
    segs = calibrate_periods(t, cfg, cal_start, end, params)
    for _, _, par in segs:
        for s_ in cfg.get('fixed_params', {}):
            par[s_] = params[s_]
    plot_capacity_trend(key, cfg, segs, params, data_date)
    seg_days = [((q0 - cal_start).days, par) for q0, q1, par in segs]
    if TUNE_ITERS:
        fac = tune_waits(cfg, params, seg_days, kf, routes, arrivals, n_days, cal_start, init)
        segs = [(q0, q1, par) for (q0, q1, _), (_, par) in zip(segs, seg_days)]
        print("Wait-matching factors on working-day rates:", {k: round(v, 2) for k, v in fac.items()})
        cal['tune_factor'] = cal['station'].map(fac)
        cal.round(3).to_csv(f"{OUTPUT}/sim_{key}_stations.csv", index=False)
    rep = run_many(cfg, params, kf, routes, arrivals, n_days, cal_start, base, N_RUNS, initial=init, segments=seg_days)
    act, sims = plot_validation(key, t, rep, cal_start, end, data_date)
    sv, series, months = stage_validation(cfg, params, rep, cal_start, end)
    sv.round(2).to_csv(f"{OUTPUT}/sim_{key}_stage_validation.csv", index=False)
    plot_stage_validation(key, sv, series, months, data_date, cal_start)
    print(f"\nReplay: FINAL COLD actual {act.sum()}, simulated {np.median(sims.sum(axis=1)):.0f}. Per step:")
    print(sv.drop(columns='stations').round(1).to_string(index=False))

    # scenarios at current capacity
    # current capacity: per station the better of the last two periods. A drop in the latest one is a supply or
    # recording gap (e.g. Japan: no bare modules Jun-Aug 2026, parylene records thinning), not lost capability.
    # Compared per module that does the step: capacity / (1 - skip), as sites record some steps for part of
    # their modules only (GL masking: 12/month with 76% unrecorded beats 11/month with all recorded).
    eff = lambda p_: p_.get('capacity_pm', 0) / max(1 - p_.get('skip_frac', 0), 0.05)
    cur = dict(segs[-1][2])
    if len(segs) > 1:
        for s_, p_ in segs[-2][2].items():
            if p_.get('active') and eff(p_) > eff(cur[s_]):
                cur[s_] = p_
    # ... and at least what the station did in its best 30 days of the window (sites starved of bare modules)
    for s_, p_ in cur.items():
        pk = params[s_].get('peak30_pm', 0)
        if p_.get('active') and params[s_]['kind'] == 'session' and pk > p_.get('capacity_pm', 0) > 0:
            tune = p_.get('tune', 1.0)
            cur[s_] = dict(apply_tune(dict(p_, K_max=np.inf), pk / p_['capacity_pm']), tune=tune, peak_floor=True)
    # ... but tests after parylene no faster than FQC_CAP x their best 30 days: bulk sign-offs of these tests (many
    # modules entered on one day) inflate the daily capacity, and steps that follow the previous one in the same
    # session have no capacity of their own, so a backlog there would clear in a few days
    for s_, p_ in cur.items():
        pk = params[s_].get('peak30_pm', 0)
        if not p_.get('active') or not pk:
            continue
        if params[s_]['kind'] == 'follow':
            cur[s_] = dict(p_, follow_cap=FQC_CAP * pk / 30.44)
        elif cfg['stations'][s_]['stage'] in FQC_STAGES and p_.get('capacity_pm', 0) > FQC_CAP * pk:
            cur[s_] = dict(apply_tune(p_, FQC_CAP * pk / p_['capacity_pm']), tune=p_.get('tune', 1.0), fqc_cap=True)
    # assumptions about current capacity given by the sites (not in the records yet)
    for s_, v in cfg.get('current_overrides', {}).items():
        cur[s_] = dict(fixed_station(cur[s_], v), tune=cur[s_].get('tune', 1.0), override=True,
                       rate_pm=cur[s_].get('rate_pm', 0.0))
    latest = [(0, cur)]
    rs, rp, rlog = reuse_factors(cfg, cur)
    sk = cfg.setdefault('scenario_k', {})
    base_fw = sk.get('skip FINAL WARM', {})
    sk[REUSE_STANDS], sk[REUSE_PEOPLE] = dict(base_fw, **rs), dict(base_fw, **rp)
    if rlog:
        pd.DataFrame(rlog).round(1).to_csv(f"{OUTPUT}/sim_{key}_reuse.csv", index=False)
        print("Freed FINAL WARM time reused:")
        print(pd.DataFrame(rlog).round(1).to_string(index=False))
    with open(f"{OUTPUT}/sim_{key}_model.json", 'w') as fh:   # for the report: routes and current station parameters
        json.dump({'routes': cfg['routes'], 'route_split': routes, 'cal_start': str(cal_start.date()), 'data_date': str(data_date),
                   'stations': {k: {'site': v['site'], 'stage': v['stage'], 'kind': params[k]['kind'],
                                    'active': bool(params[k]['active']), 'n': int(params[k]['n']),
                                    'rate_pm_year': params[k]['n'] / (n_days / 30.44),
                                    'rate_pm_current': float(cur[k].get('rate_pm', np.nan)),
                                    'capacity_pm_current': float(cur[k].get('capacity_pm', np.nan)),
                                    'peak30_pm': float(params[k].get('peak30_pm', np.nan)),
                                    'peak_floor': bool(cur[k].get('peak_floor', False)),
                                    'fqc_cap': bool(cur[k].get('fqc_cap', False)),
                                    'follow_cap_pm': float(cur[k].get('follow_cap', np.nan)) * 30.44,
                                    'override': bool(cur[k].get('override', False)),
                                    'skip_frac': float(cur[k].get('skip_frac', 0)), 'fail_frac': float(cur[k].get('fail_frac', 0)),
                                    'wait_median_d': float(params[k]['waits'].median()) if len(params[k]['waits']) else None,
                                    'tune': float(params[k].get('tune', 1.0))}
                                for k, v in cfg['stations'].items()}}, fh, indent=1, default=float)
    print(f"\nScenarios use per station the better capacity of the last two periods (at least its best 30 days) "
          f"({segs[-2][0] if len(segs) > 1 else segs[-1][0]:%Y-%m-%d} .. {segs[-1][1]:%Y-%m-%d}).")
    days = SIM_MONTHS * 30 + WARMUP_DAYS
    rows, queues, load = [], {}, None
    for sc in cfg['scenarios']:
        rts = sc.routes or routes
        kf = k_factors(cfg, params, sc, shares)
        res = run_many(cfg, params, kf, rts, [], days, end, sc, max(N_RUNS // 2, 10), seed=3, top_up=STOCK_TOPUP,
                       segments=latest)
        stocked = res
        sm = summarise(res, days)
        util = utilisation(cfg, latest[0][1], kf, sc, res, days, struct=params)
        row = {'scenario': sc.name, 'stocked_rate': sm['rate'], 'stocked_rate_p10': sm['rate_p10'],
               'stocked_rate_p90': sm['rate_p90'], 'bottleneck': bottlenecks(cfg, util)}
        span = (days - WARMUP_DAYS) / 30.44
        for r in cfg['routes']:
            row[f'stocked_rate_{r}'] = float(np.median([sum(1 for d, _, rr in done if rr == r and WARMUP_DAYS <= d < days)
                                                         / span for done, _, _ in res]))
        if load is None:
            load = LOAD_FRAC * sm['rate']
        rng = np.random.default_rng(7)
        a = sorted(int(d) for d in rng.uniform(0, days, int(load * days / 30.44)))
        names = list(rts)
        pr = np.array([rts[r] for r in names], dtype=float)
        a = [(d, names[rng.choice(len(names), p=pr / pr.sum())] if cfg['route_by'] == 'home' else None) for d in a]
        res = run_many(cfg, params, kf, rts, a, days, end, sc, N_RUNS, seed=3, segments=latest)
        sm = summarise(res, days)
        row.update({'load_rate': sm['rate'], 'load_tt': sm['tt'], 'load_tt_p75': sm['tt_p75']})
        queues[sc.name] = sm['queues']
        rows.append(row)
        if sc.name == 'baseline':
            qs = pd.DataFrame([r[2] for r in stocked]).mean().sort_values(ascending=False).head(4)
            print('  fully stocked, longest queues:', ', '.join(f"{k} {v:.0f} (cap {latest[0][1][k]['capacity_pm']:.0f}/mo, "
                                                                f"rate {latest[0][1][k].get('rate_pm', 0):.0f}/mo)" for k, v in qs.items()))
        print(f"  {sc.name}: max {row['stocked_rate']:.0f}/mo [{row['bottleneck']}]; at {load:.0f}/mo: "
              f"{row['load_rate']:.0f}/mo, median {row['load_tt']:.0f} d")
    tab = pd.DataFrame(rows)
    tab.round(2).to_csv(f"{OUTPUT}/sim_{key}_scenarios.csv", index=False)
    plot_scenarios(key, tab, data_date, load, cal_start)
    plot_queues(key, cfg, queues, data_date, load)
    if cfg.get('plan') and all(os.path.exists(e[0]) for e in cfg['plan']):
        print(f"\nProjection with the bare module delivery plan ({', '.join(f'{e[1]} row of {e[0]}' for e in cfg['plan'])}):")
        extra = []
        for sc in cfg['scenarios']:
            if cfg['route_by'] in ('home', 'downstream') and sc.name in ('baseline', 'skip FINAL WARM') and not sc.routes:
                r_ = tab.loc[tab['scenario'] == sc.name, [f'stocked_rate_{r}' for r in cfg['routes']]].iloc[0]
                c = copy.copy(sc)
                c.name, c.routes = f'{sc.name}, supply split by site capacity', {r: float(r_[f'stocked_rate_{r}']) for r in cfg['routes']}
                extra.append(c)
        project_plan(key, cfg, t, params, latest, shares, routes, stock, end, data_date, cfg['scenarios'] + extra)


# ---------------------------------------------------------------- all clusters

def summarise_all(data_date=None):
    """Combine the saved projections (output/sim_<key>_projection_runs.pkl) of every cluster model: per cluster and
    in total, the month the 'required to deliver' count is reached and the modules done by Apr / Dec 2027, per
    QC scenario run in every cluster. Runs are independent across clusters, so totals add them run by run."""
    saved = {}
    for key in CLUSTERS:
        f = f"{OUTPUT}/sim_{key}_projection_runs.pkl"
        if os.path.exists(f):
            with open(f, 'rb') as fh:
                saved[key] = pickle.load(fh)
    if not saved:
        print("no saved projections")
        return
    groups = {lab: g for sv in saved.values() for lab, g in sv['groups'].items()}
    months = next(iter(saved.values()))['months']
    scen = [sc.name for sc in COMMON_SCENARIOS if all(sc.name in g['comp'] for g in groups.values())]
    n = min(len(g['comp'][sc]) for g in groups.values() for sc in scen)
    apr, dec = months.get_loc(pd.Period('2027-04', 'M')), len(months) - 1
    rows = []
    for lab, g in list(groups.items()) + [('All quad clusters', None)]:
        for sc in scen:
            if g is None:
                comp = sum(x['comp'][sc][:n] for x in groups.values())
                done0, tgt = sum(x['done_before'] for x in groups.values()), sum(x['deliver'] for x in groups.values())
            else:
                comp, done0, tgt = g['comp'][sc][:n], g['done_before'], g['deliver']
            cum = done0 + comp.cumsum(axis=1)
            reach, frac = _reach(cum, months, tgt)
            rows.append({'cluster': lab, 'scenario': sc, 'done_at_data_date': done0, 'required_to_deliver': tgt,
                         'done_by_2027-04': float(np.median(cum[:, apr])), 'done_by_2027-12': float(np.median(cum[:, dec])),
                         'frac_of_target_by_2027-12': float(np.median(cum[:, dec])) / tgt,
                         'target_reached': reach, 'frac_runs_reaching_target': frac})
    tab = pd.DataFrame(rows)
    tab.round(3).to_csv(f"{OUTPUT}/sim_summary_projection.csv", index=False)
    wide = tab.pivot(index='cluster', columns='scenario', values='target_reached')
    order = list(groups) + ['All quad clusters']
    print("\nMonth the 'required to deliver' count is reached (median of runs):")
    print(wide.reindex(index=order, columns=scen).to_string())
    print("\nDone by Dec 2027 / required to deliver:")
    print(tab.pivot(index='cluster', columns='scenario', values='frac_of_target_by_2027-12')
          .reindex(index=order, columns=scen).round(2).to_string())
    plot_summary(tab, groups, [sc for sc in scen if sc not in PLOT_HIDE], months, order, n, data_date)
    return tab


def plot_summary(tab, groups, scen, months, order, n, data_date):
    m_idx = {str(m): i for i, m in enumerate(months)}
    short = {'baseline': 'baseline', 'baseline, assembly at demonstrated pace': 'assembly at\ndemonstrated pace',
             'skip FINAL WARM': 'skip\nFINAL WARM', REUSE_STANDS: 'skip FW, stand\ntime to IW/PPW',
             REUSE_PEOPLE: 'skip FW, time also\nto (un)masking',
             'IV-only FINAL WARM': 'IV-only\nFINAL WARM', 'FINAL COLD without pixel failure analysis': 'FINAL COLD\nwithout PFA',
             'IV-only INITIAL WARM': 'IV-only\nINITIAL WARM', 'reference: coating 2x as often': 'reference:\ncoating 2x'}
    # 1. when the deliver target is reached
    val = np.full((len(order), len(scen)), np.nan)
    txt = [['' for _ in scen] for _ in order]
    for i, lab in enumerate(order):
        for j, sc in enumerate(scen):
            r = tab[(tab['cluster'] == lab) & (tab['scenario'] == sc)].iloc[0]
            if r['target_reached'] in m_idx:
                val[i, j] = m_idx[r['target_reached']]
                txt[i][j] = pd.Period(r['target_reached']).strftime('%b %y')
            else:
                txt[i][j] = f"not by\n{months[-1].strftime('%b %y')}\n({np.floor(100 * r['frac_of_target_by_2027-12']):.0f}%)"
    fig, ax = plt.subplots(figsize=(1.55 * len(scen) + 3.5, 0.62 * len(order) + 2.6))
    cmap = plt.get_cmap('YlGnBu').copy()
    cmap.set_bad('#eeede9')
    im = ax.imshow(np.ma.masked_invalid(val), cmap=cmap, vmin=0, vmax=len(months) - 1, aspect='auto')
    for i in range(len(order)):
        for j in range(len(scen)):
            dark = not np.isnan(val[i, j]) and val[i, j] > 0.55 * (len(months) - 1)
            ax.text(j, i, txt[i][j], ha='center', va='center', fontsize=9 if '\n' in txt[i][j] else 10.5,
                    color='white' if dark else INK, fontweight='bold' if order[i] == 'All quad clusters' else None)
    ax.axhline(len(order) - 1.5, color='white', lw=4)
    ax.set_xticks(range(len(scen)))
    ax.set_xticklabels([short.get(s_, s_) for s_ in scen], fontsize=10)
    ax.xaxis.tick_top()
    ax.set_yticks(range(len(order)))
    ax.set_yticklabels([f"{lab}  ({tab[(tab['cluster'] == lab)].iloc[0]['required_to_deliver']:.0f})" for lab in order],
                       fontsize=10.5)
    ax.tick_params(length=0)
    for sp_ in ax.spines.values():
        sp_.set_visible(False)
    ax.grid(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.025, pad=0.02)
    tk = list(range(0, len(months), 3))
    cb.set_ticks(tk)
    cb.set_ticklabels([months[k].strftime('%b %y') for k in tk])
    cb.set_label('month the target is reached', fontsize=10)
    ax.set_title("Month each cluster reaches 'required to deliver' (installed + spares; in brackets), per QC scenario",
                 fontsize=13, color=INK, pad=48, loc='left')
    fig.text(0.01, 0.005, f"Median of {n} runs. Supply: work in progress + bare modules on hand + the bare module delivery plan; "
             "current capacities (best of the last two quarters, at least the best 30 days), no further growth; flexes assumed available.\nGrey: not reached by "
             f"{months[-1].strftime('%b %Y')} (share of the target done by then). See simulate_production.py.",
             fontsize=9, color=INK_MUTED, va='bottom')
    add_data_timestamp(fig, data_date or '')
    fig.tight_layout(rect=(0, 0.05, 1, 1))
    fig.savefig(f"{OUT_DIR}/summary_target_reached.png")
    plt.close(fig)

    # 2. all clusters together: cumulative per scenario, and baseline by cluster
    fig, axes = plt.subplots(1, 2, figsize=(17, 6.8))
    x = np.arange(len(months))
    labels = [m.strftime('%b\n%Y') if m.month == 1 or i == 0 else (m.strftime('%b') if m.month % 3 == 1 else '')
              for i, m in enumerate(months)]
    ax = axes[0]
    done0 = sum(g['done_before'] for g in groups.values())
    tgt = sum(g['deliver'] for g in groups.values())
    cols = [BLUE, ORANGE, '#1baf7a', '#e87ba4', '#6250d6', '#008300', '#eda100', '#e34948']
    marks = ['o', 's', '^', 'D', 'v', 'P', 'X', '*']
    lost0 = sum(g.get('lost_before', 0) for g in groups.values())
    for sc, c, mk in zip(scen, cols, marks):     # all completed: passed FINAL COLD or lost
        cum = done0 + lost0 + sum(g['comp'][sc][:n] + g['lost'][sc][:n] for g in groups.values()).cumsum(axis=1)
        lo, med, hi = np.percentile(cum, [10, 50, 90], axis=0)
        if sc == 'baseline':
            ax.fill_between(x, lo, hi, color=c, alpha=0.15, lw=0)
        ax.plot(x, med, color=c, lw=2, marker=mk, ms=4, label=sc)
    lcum = lost0 + np.median(sum(g['lost']['baseline'][:n] for g in groups.values()).cumsum(axis=1), axis=0)
    ax.plot(x, lcum, color=LOST, lw=1.6, ls='--', marker='x', ms=4, label='lost: UNHAPPY / GRAVEYARD (baseline)')
    ax.axhline(tgt, color=INK_MUTED, lw=1.2, ls=':')
    ax.text(len(months) - 1, tgt, f'required to deliver, all quad clusters: {tgt:.0f}', va='bottom', ha='right',
            fontsize=9.5, color=INK_MUTED)
    bld = sum(g['build'] for g in groups.values())
    ax.axhline(bld, color=INK_MUTED, lw=1.2, ls='-.')
    ax.text(0, bld, f'required to build (with yield): {bld:.0f}', va='bottom', fontsize=9.5, color=INK_MUTED)
    ax.set_ylim(top=max(ax.get_ylim()[1], 1.08 * bld))
    ax.set_title('All quad clusters: all modules completed (passed FINAL COLD or lost), cumulative', fontsize=13,
                 color=INK, loc='left')
    ax.set_ylabel('cumulative modules', fontsize=12)
    ax.legend(loc='lower right', bbox_to_anchor=(1.0, 0.12), fontsize=9, frameon=False)
    ax = axes[1]
    base = np.zeros(len(months))
    palette = ['#2a78d6', '#eb6834', '#1baf7a', '#eda100', '#e87ba4', '#008300', '#6250d6', '#e34948', '#6b6a66']
    for (lab, g), c in zip(groups.items(), palette):
        med = g['done_before'] + np.median(g['comp']['baseline'][:n].cumsum(axis=1), axis=0)
        ax.fill_between(x, base, base + med, color=c, alpha=0.85, lw=0, edgecolor='white')
        ax.plot(x, base + med, color='white', lw=1)
        ax.text(len(months) - 0.6, base[-1] + med[-1] / 2, f"{lab} {med[-1] / g['deliver']:.0%}", va='center',
                fontsize=9, color=INK)
        base = base + med
    ax.axhline(tgt, color=INK_MUTED, lw=1.2, ls=':')
    ax.axhline(bld, color=INK_MUTED, lw=1.2, ls='-.')
    ax.set_ylim(top=max(ax.get_ylim()[1], 1.08 * bld))
    ax.set_xlim(-0.5, len(months) + 3.2)
    ax.set_title('Baseline, by cluster (label: share of its target by the end)', fontsize=13, color=INK, loc='left')
    for a in axes:
        a.set_xticks(x[:len(months)])
        a.set_xticklabels(labels, fontsize=9.5)
        a.grid(axis='x', visible=False)
        for side in ('top', 'right'):
            a.spines[side].set_visible(False)
    fig.text(0.01, -0.02, f"Median (band: 10-90% of runs, baseline) of {n} runs per cluster, added run by run. Starts from the "
             "modules already passed (left: also those lost) at the data date. Left: all completed = passed FINAL COLD + lost to "
             "UNHAPPY / GRAVEYARD; right: passed only.", fontsize=9, color=INK_MUTED)
    add_data_timestamp(fig, data_date or '')
    fig.tight_layout()
    fig.savefig(f"{OUT_DIR}/summary_cumulative.png")
    plt.close(fig)


def main():
    os.makedirs(OUT_DIR, exist_ok=True)
    os.makedirs(OUTPUT, exist_ok=True)
    pd.set_option('display.width', 250)
    pd.set_option('display.max_columns', 30)
    args = sys.argv[1:] or list(CLUSTERS) + ['crosscheck']
    if 'crosscheck' in args:
        r = signoff_crosscheck()
        print("Record coverage / sign-off within 2 days, per cluster and step:")
        print(r.pivot(index='step', columns='cluster', values='record_coverage').round(2).to_string())
    for key in [a for a in args if a in CLUSTERS]:
        run_cluster(key)
    if 'summary' in args or sum(a in CLUSTERS for a in args) > 1:
        summarise_all(pq.read_metadata(f'{DATA}/df_pixel_modules.parquet').metadata.get(b'timestamp', b'').decode()[:10])


if __name__ == "__main__":
    main()
