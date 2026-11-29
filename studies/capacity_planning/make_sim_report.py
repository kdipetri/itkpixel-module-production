"""
Build plots/sim/report.html: one page to cross-check the production simulation (simulate_production.py) cluster
by cluster.

Per cluster model: the routes (which site does which step), the station table (records, demonstrated and current
capacity, waits, wait-matching), the replay validation (total and per step), the capacity trend per quarter, the
QC scenarios and queues, and the projection with the bare module delivery plan. The all-cluster summary is at the
top. Reads only saved outputs (output/sim_<key>_*.csv / .json, plots/sim/*.png); run simulate_production.py first.

    python3 make_sim_report.py
"""
import html
import json
import os

import pandas as pd

from simulate_production import CLUSTERS, STAGE_LABEL
from itkprod.paths import study_output

OUTPUT = study_output(__file__)  # output/<this folder>/

OUT = f'{OUTPUT}/sim/report.html'
TITLE = {'uk': 'UK', 'usa': 'USA', 'japan_cern': 'Japan, Japan+CERN & CERN', 'france': 'France',
         'germany_bmbf': 'Germany BMBF', 'italy': 'Italy', 'mpi': 'Germany MPI'}
NOTES = {
    'uk': "Hand-written flow: GL, LIV and OX each run their own chain; GL and LIV modules are coated at LIV, OX coats "
          "its own.",
    'usa': "Hand-written flow: ANL assembles, bonds, runs INITIAL WARM and coats; modules then finish at ANL or are "
           "shipped to UCSC or LBNL (shipping is its own step, timed from the location history). Calibrated on 6 "
           "months (the US ramped up recently).",
    'japan_cern': "Three flows in one model, because the Japan+CERN flow uses CERN's test stations, defined by where the "
                  "final QC is done: Japan (HR>HR), Japan+CERN (built at HR, final QC at CERN: HR>CERN) and CERN "
                  "(CERN>CERN). Japan uses some of the Japan/CERN bare modules (metadata/cern_japan_batches.json) for its "
                  "own flow and sends modules from any bare modules instead. Shipping follows the CERN/Jp tab of the production "
                  "plan: 40 modules that have finished the HR steps shipped in December 2026, then 70 a month to August 2027 "
                  "(600 new Japan/CERN modules; the earlier ones went to GRAVEYARD in Oct 2026 for a cell isolation issue, "
                  "since fixed, and show as lost), arriving at CERN a month later; a month HR falls short is made up later. "
                  "CERN finishes its own modules first, so Japan+CERN modules can complete late (they count under loading, "
                  "but are tracked here). Assumption: CERN runs thermal cycling daily and electrically tests one 4-module "
                  "batch a day (FINAL WARM + FINAL COLD, ~87/month); with one final test (skip FINAL WARM) it tests and "
                  "cycles two batches a day. Used for the "
                  "scenarios and the projection, not the replay.",
    'germany_bmbf': 'Germany BMBF', 'italy': 'Italy', 'mpi': 'Germany MPI'}
NOTES = {
    'uk': "Hand-written flow: GL, LIV and OX each run their own chain; GL and LIV modules are coated at LIV, OX coats "
          "its own.",
    'usa': "Hand-written flow: ANL assembles, bonds, runs INITIAL WARM and coats; modules then finish at ANL or are "
           "shipped to UCSC or LBNL (shipping is its own step, timed from the location history). Calibrated on 6 "
           "months (the US ramped up recently).",
    'japan_cern': "Three flows in one model, because the Japan+CERN flow uses CERN's test stations: Japan (built and "
                  "completed at HR, in-kind bare modules), CERN (built and completed at CERN) and Japan+CERN (built at "
                  "HR, final QC at CERN). Membership follows the production plan's Japan/CERN bare module batches (HPK "
                  "batches 1, 5, 7, 9, 10, 11, 13, 18; metadata/cern_japan_batches.json). A module tested somewhere "
                  "other than its flow's site rides a tagged copy of the route ('#'): in-kind modules sent to CERN "
                  "(HR>CERN#Japan) and CERN/Japan modules already final-tested at HR (HR>HR#Japan+CERN). Assumption: CERN runs "
                  "thermal cycling daily from now on (one 4-module run each weekday, ~87/month; it ran about once a week "
                  "with modules waiting); used for the scenarios and projection, not the replay.",
    'germany_bmbf': "The coat -> unmask time (the APS round trip) is the coater's turnaround, not a queue at "
                    "unmasking. The MPP coater (one batch a month of 30-40, back in 3-4 days) is set from the site's "
                    "numbers, not calibrated. It is part of every scenario and the projection (current practice); the replay and "
                    "'reference: APS coating only' leave it out.",
}
CSS = """
body { font-family: -apple-system, 'Segoe UI', Helvetica, Arial, sans-serif; color: #1f1f1e; margin: 0; background: #fafaf8; }
header { background: #1f1f1e; color: #fafaf8; padding: 18px 32px; }
header h1 { margin: 0; font-size: 22px; font-weight: 600; }
header p { margin: 6px 0 0; color: #c9c8c3; font-size: 13px; }
nav { position: sticky; top: 0; background: #fafaf8; border-bottom: 1px solid #ddd; padding: 10px 32px; z-index: 2; }
nav a { margin-right: 16px; color: #2a78d6; text-decoration: none; font-size: 14px; }
main { padding: 8px 32px 60px; max-width: 1500px; }
section { margin-top: 28px; padding-top: 8px; border-top: 2px solid #1f1f1e; }
h2 { font-size: 20px; margin: 10px 0 6px; }
h3 { font-size: 15px; margin: 22px 0 6px; }
p.note, p.hint { font-size: 13px; color: #6b6a66; max-width: 1100px; margin: 4px 0 10px; }
p.hint b { color: #1f1f1e; }
img { max-width: 100%; border: 1px solid #e4e3df; background: white; margin: 4px 0 8px; }
table { border-collapse: collapse; font-size: 12.5px; margin: 6px 0 12px; background: white; }
th, td { border: 1px solid #e4e3df; padding: 3px 8px; text-align: right; }
th { background: #f0efeb; font-weight: 600; }
td.l, th.l { text-align: left; }
tr.off td { color: #a3a29d; }
.chain { font-size: 13px; margin: 4px 0; display: flex; flex-wrap: wrap; gap: 3px 0; align-items: baseline; }
.chain b { min-width: 230px; }
.chain span { background: #eef4fc; border: 1px solid #cfe0f5; border-radius: 3px; padding: 1px 5px; margin-right: 3px; white-space: nowrap; }
.grid2 { display: grid; grid-template-columns: 1fr 1fr; gap: 12px; }
"""


def esc(x):
    return html.escape(str(x))


def table(df, left=(), fmt=None, row_class=None):
    fmt = fmt or {}
    head = ''.join(f'<th class="{"l" if c in left else ""}">{esc(c)}</th>' for c in df.columns)
    rows = []
    for i, r in df.iterrows():
        cls = row_class(r) if row_class else ''
        cells = []
        for c in df.columns:
            v = r[c]
            if pd.isna(v):
                s = ''
            elif c in fmt:
                s = fmt[c](v)
            elif isinstance(v, float):
                s = f'{v:.0f}' if abs(v) >= 10 else f'{v:.1f}'
            else:
                s = esc(v)
            cells.append(f'<td class="{"l" if c in left else ""}">{s}</td>')
        rows.append(f'<tr class="{cls}">{"".join(cells)}</tr>')
    return f'<table><tr>{head}</tr>{"".join(rows)}</table>'


def img(name, hint=None):
    path = f'{OUTPUT}/sim/{name}'
    if not os.path.exists(path):
        return f'<p class="note">({esc(name)} not found)</p>'
    return (f'<p class="hint">{hint}</p>' if hint else '') + f'<a href="{esc(name)}"><img src="{esc(name)}"></a>'


def stations_section(key):
    f = f'{OUTPUT}/sim_{key}_model.json'
    if not os.path.exists(f):
        return '<p class="note">(model details not saved: rerun simulate_production.py)</p>'
    m = json.load(open(f))
    st = m['stations']
    out = [f'<p class="note">Calibrated {esc(m["cal_start"])} .. {esc(m["data_date"])}. Route split (share of modules): '
           + ', '.join(f'{esc(r)} {100 * v:.0f}%' for r, v in m['route_split'].items()) + '.</p>', '<h3>Routes</h3>']
    for r, seq in m['routes'].items():
        out.append(f'<div class="chain"><b>{esc(r)}</b>' + ''.join(
            f'<span>{esc(st[s]["site"])} {esc(STAGE_LABEL[st[s]["stage"]])}</span>' for s in seq if st[s]['active'])
            + '</div>')
    rows = []
    for k, v in st.items():
        rows.append({'station': k, 'site': v['site'], 'step': STAGE_LABEL[v['stage']], 'kind': v['kind'],
                     'records (window)': v['n'], 'done / month (window)': v['rate_pm_year'],
                     'done / month (current)': v['rate_pm_current'],
                     'best 30 days / month': v.get('peak30_pm'),
                     'capacity / month (current)': (v['capacity_pm_current'] if v['kind'] == 'session'
                                                    else v.get('follow_cap_pm')),
                     'adjusted': ('set (assumption)' if v.get('override') else 'raised to best 30 days' if v.get('peak_floor')
                                  else 'capped at 1.2x best 30 days' if v.get('fqc_cap')
                                  else 'daily cap 1.2x best 30 days' if v['kind'] == 'follow' and v.get('follow_cap_pm') == v.get('follow_cap_pm')
                                  else ''),
                     'unrecorded %': 100 * v['skip_frac'], 'fail %': 100 * v['fail_frac'],
                     'median wait (d)': v['wait_median_d'], 'wait-matching factor': v['tune'] if v['kind'] == 'session' else None,
                     'active': v['active']})
    df = pd.DataFrame(rows)
    out.append('<h3>Stations</h3><p class="hint"><b>session</b> = works on some days with a daily capacity (a queue '
               'can build); <b>follow</b> = done right after the previous step (no capacity of its own in the replay). <b>current</b> = '
               'per station the better of the last two quarters, and at least its <b>best 30 days</b> in the window (sites short of '
               'bare modules rarely show their capacity otherwise). Tests after parylene (post-parylene warm, thermal cycling, '
               'FINAL WARM, FINAL COLD) are capped at 1.2x their best 30 days, as bulk sign-offs inflate their daily capacity, '
               'and follow steps get a daily cap of 1.2x their best 30 days, so a backlog there cannot clear in a few days. '
               'Used by the scenarios and the projection, not by the replay. '
               '<b>unrecorded</b>: modules that skip the step in the records (bridged). <b>wait-matching factor</b>: '
               'scaling of the working-day rate so simulated waits match the observed ones. Grey: too few records '
               '(left out).</p>')
    out.append(table(df.drop(columns='active'), left=('station', 'site', 'step', 'kind'),
                     fmt={'wait-matching factor': lambda v: f'{v:.2f}', 'unrecorded %': lambda v: f'{v:.0f}',
                          'fail %': lambda v: f'{v:.1f}', 'records (window)': lambda v: f'{v:.0f}'},
                     row_class=lambda r: '' if df.loc[r.name, 'active'] else 'off'))
    return '\n'.join(out)


def cluster_section(key):
    cfg = CLUSTERS[key]
    out = [f'<section id="{key}"><h2>{esc(TITLE.get(key, key))}</h2>']
    if key in NOTES:
        out.append(f'<p class="note">{esc(NOTES[key])}</p>')
    out.append(stations_section(key))

    out.append('<h3>1. Replay validation</h3>')
    sv = f'{OUTPUT}/sim_{key}_stage_validation.csv'
    if os.path.exists(sv):
        v = pd.read_csv(sv).drop(columns='stations')
        v['sim / actual'] = v['sim_total_median'] / v['actual_total']
        v = v.rename(columns={'stage': 'step', 'actual_total': 'actual', 'sim_total_median': 'simulated',
                              'sim_total_p10': 'sim p10', 'sim_total_p90': 'sim p90',
                              'actual_wait_median_d': 'wait actual (d)', 'sim_wait_median_d': 'wait sim (d)',
                              'actual_wait_p75_d': 'wait p75 actual', 'sim_wait_p75_d': 'wait p75 sim',
                              'record_coverage': 'records cover'})
        out.append('<p class="hint">The model replays the calibration window from the actual bare module arrivals and '
                   'the work in progress at its start. <b>Check</b>: modules per step (sim/actual near 1) and median '
                   'waits. A step whose records cover few modules undercounts in the actual column.</p>')
        out.append(table(v, left=('step',), fmt={'sim / actual': lambda x: f'{x:.2f}',
                                                 'records cover': lambda x: f'{100 * x:.0f}%'}))
    out.append(img(f'{key}_stage_validation.png'))
    out.append(img(f'{key}_validation.png', 'FINAL COLD per month and the time from assembly to FINAL COLD, actual vs '
                                           'simulated.'))

    out.append('<h3>2. Capacity per quarter</h3>')
    out.append(img(f'{key}_capacity_trend.png', 'Modules done per month and calibrated capacity, per station and '
                                               'quarter. <b>Check</b>: do the capacities match what you know of the '
                                               'sites (stands, people, batch sizes)?'))

    out.append('<h3>3. QC scenarios (current capacity)</h3>')
    sc = f'{OUTPUT}/sim_{key}_scenarios.csv'
    if os.path.exists(sc):
        s = pd.read_csv(sc)
        cols = ['scenario', 'stocked_rate'] + [c for c in s.columns if c.startswith('stocked_rate_') and
                                               c not in ('stocked_rate_p10', 'stocked_rate_p90') and '#' not in c] + \
               ['bottleneck', 'load_rate', 'load_tt']
        s = s[cols].rename(columns={'stocked_rate': 'max / month'} | {
            c: f'max {c[len("stocked_rate_"):]}' for c in cols if c.startswith('stocked_rate_')} |
            {'bottleneck': 'limit when fully stocked (per route)', 'load_rate': 'done / month at 110% supply',
             'load_tt': 'median days at 110% supply'})
        out.append('<p class="hint"><b>max</b>: modules passing FINAL COLD per month when every route is kept '
                   'supplied. <b>limit</b>: the most downstream step at full use on each route. <b>110% supply</b>: the same fixed '
                   'supply for every scenario, 10% above the baseline maximum (queues grow, so days depend on the 12-month '
                   'run).</p>')
        out.append(table(s, left=('scenario', 'limit when fully stocked (per route)')))
    out.append(img(f'{key}_scenarios.png'))
    out.append(img(f'{key}_queues.png', 'Where modules wait, per scenario, at a fixed supply.'))

    out.append('<h3>4. Projection with the bare module delivery plan</h3>')
    pp = f'{OUTPUT}/sim_{key}_plan_projection.csv'
    if os.path.exists(pp):
        p = pd.read_csv(pp)
        cols = ['scenario', 'completed_before', 'projected_by_2027-04', 'projected_by_2027-12', 'in_pipeline_2027-04-30',
                'peak_monthly'] + [c for c in p.columns if c.endswith('deliver target reached')]
        p = p[cols].rename(columns={'completed_before': 'done at data date', 'projected_by_2027-04': '+ by Apr 2027',
                                    'projected_by_2027-12': '+ by Dec 2027', 'in_pipeline_2027-04-30': 'in pipeline 30 Apr 2027',
                                    'peak_monthly': 'peak / month'})
        p.columns = [c.replace(': deliver target reached', ': reaches deliver target') for c in p.columns]
        out.append('<p class="hint">From the data date: work in progress + bare modules on hand + planned deliveries '
                   '(mid-month), at current capacity. <b>Check</b>: the supply bars against what has really arrived and '
                   'is planned, and whether the projected monthly output is credible next to the recent months.</p>')
        out.append(table(p, left=('scenario',) + tuple(c for c in p.columns if 'reaches' in c)))
    out.append(img(f'{key}_plan_projection.png'))
    if len(cfg.get('groups', [])) > 1:
        out.append('<h3>4b. Projection per flow</h3><p class="hint">The same runs, split by flow. Each flow has its own '
                   'supply (plan rows), completions and target.</p>')
        for lab, _, _ in cfg['groups']:
            out.append(img(f"{key}_{lab.lower().replace('+', '_').replace(' ', '_')}_plan_projection.png"))
    out.append('</section>')
    return '\n'.join(out)


def main():
    keys = [k for k in CLUSTERS if os.path.exists(f'{OUTPUT}/sim_{k}_stage_validation.csv')]
    dd = ''
    for k in keys:
        f = f'{OUTPUT}/sim_{k}_model.json'
        if os.path.exists(f):
            dd = json.load(open(f))['data_date']
    parts = [f'<!doctype html><html><head><meta charset="utf-8"><title>Production simulation: cross-check</title>'
             f'<style>{CSS}</style></head><body>',
             f'<header><h1>Quad module production simulation: cross-check by cluster</h1><p>Data {esc(dd)} · '
             'simulate_production.py · capacities from test and process records; supply from bare module arrivals '
             'and the delivery plan</p></header>',
             '<nav><a href="#summary">Summary</a>' + ''.join(f'<a href="#{k}">{esc(TITLE.get(k, k))}</a>' for k in keys)
             + '</nav><main>',
             '<section id="summary"><h2>All quad clusters</h2>',
             img('summary_target_reached.png', "Month each cluster reaches 'required to deliver' (installed + spares) "
                                               "under each QC scenario."),
             img('summary_cumulative.png')]
    if os.path.exists(f'{OUTPUT}/sim_summary_projection.csv'):
        t = pd.read_csv(f'{OUTPUT}/sim_summary_projection.csv')
        w = t.pivot(index='cluster', columns='scenario', values='target_reached')
        order = list(dict.fromkeys(t['cluster']))
        w = w.reindex(index=order, columns=list(dict.fromkeys(t['scenario']))).reset_index()
        parts.append(table(w, left=tuple(w.columns)))
    parts.append('</section>')
    parts += [cluster_section(k) for k in keys]
    parts.append('</main></body></html>')
    with open(OUT, 'w') as fh:
        fh.write('\n'.join(parts))
    print(f'wrote {OUT} ({len(keys)} clusters)')


if __name__ == '__main__':
    main()
