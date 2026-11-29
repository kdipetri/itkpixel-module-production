"""Stage-history helpers (MODULE.stages / *.locations entries)."""

from itkprod.clusters import institution_lookup


PIPELINE_RANK = {s: i for i, s in enumerate([
    'MODULE/INIT',
    'MODULE/ASSEMBLY',
    'MODULE/TAB_CUTTING',
    'MODULE/WIREBONDING',
    'MODULE/WIREBOND_PROTECTION',
    'MODULE/INITIAL_WARM',
    'MODULE/INITIAL_COLD',
    'MODULE/PARYLENE_MASKING',
    'MODULE/PARYLENE_COATING',
    'MODULE/PARYLENE_UNMASKING',
    'MODULE/POST_PARYLENE_WARM',
    'MODULE/POST_PARYLENE_COLD',
    'MODULE/THERMAL_CYCLES',
    'MODULE/LONG_TERM_STABILITY_TEST',
    'MODULE/FINAL_WARM',
    'MODULE/FINAL_COLD',
    'MODULE/FINAL_METROLOGY',
    'MODULE/QC_STATUS',
    'MODULE/QC_CROSSCHECK',
    'MODULE/RECEPTION',
    'MODULE/COMPLETE',
])}


def get_stage_institution(institution_code, locations, target_stage):
    """Return the institution where target_stage was signed off.

    Uses MODULE.locations: each entry records the institution a module arrived at
    and the last stage completed before shipping (stage field), meaning all stages
    AFTER that rank were performed at the new institution.
    """
    target_rank = PIPELINE_RANK.get(target_stage, -1)
    if target_rank < 0:
        return institution_code
    inst = institution_code
    for loc in sorted(locations, key=lambda l: PIPELINE_RANK.get(l.get('stage', ''), 999)):
        loc_rank = PIPELINE_RANK.get(loc.get('stage', ''), 999)
        if loc_rank < target_rank:
            inst = loc['institution']
        else:
            break
    return inst


def get_latest_stage_timestamp(stage_list, stage_name):
    timestamps = [s['dateTime'] for s in stage_list if s['code'] == stage_name]
    return max(timestamps) if timestamps else None


def get_earliest_stage_timestamp(stage_list, stage_name):
    if isinstance(stage_name, str):
        stage_name = [stage_name]
    timestamps = [s['dateTime'] for s in stage_list
                  if s.get('code') in stage_name or s.get('stage') in stage_name]
    return min(timestamps) if timestamps else None


def get_bm_reception_ts(stages, locations, cluster_code):
    """Return the bare-module reception timestamp.

    Primary: earliest BAREMODULERECEPTION entry in stages.
    Fallback: dateTime of the *last* BAREMODULEASSEMBLY location entry whose
    institution maps to the BM's own cluster.  This covers sites that stopped
    registering a separate BAREMODULERECEPTION stage and only record
    BAREMODULEASSEMBLY; using the last entry at the home cluster skips
    CERN_TRANSIT and other intermediate hops.
    """
    ts = get_earliest_stage_timestamp(stages, 'BAREMODULERECEPTION')
    if ts is not None:
        return ts
    lookup = institution_lookup()
    last_home = None
    for loc in (locations if locations is not None else []):
        if loc.get('stage') == 'BAREMODULEASSEMBLY' and lookup.get(loc.get('institution')) == cluster_code:
            last_home = loc.get('dateTime')
    return last_home


def fmt_stage(name):
    return name.replace('MODULE/', '').replace('_', ' ')
