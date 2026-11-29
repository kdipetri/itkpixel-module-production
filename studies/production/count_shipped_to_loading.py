#!/usr/bin/env python3
"""
Count production modules (by flavor) currently located at loading sites.

A module is counted if it:
  1. Passes production filters (SN regex, not pre-production, production design version).
  2. Has MODULE/FINAL_COLD in its stage history.
  3. Has its most-recent location entry at a loading-site institution.

Run:
  python3 count_shipped_to_loading.py
"""

from pathlib import Path
import pandas as pd
from itkprod.io import parquet_to_df
from itkprod.paths import DATA

# ---------------------------------------------------------------------------
# Configuration — add institution codes here as more loading sites are confirmed
# ---------------------------------------------------------------------------

LOADING_SITES = {'RAL', 'OX', 'INFN_LECCE', 'SLAC', 'CPPM', 'LPSC', 'CERN', 'UNIGE', 'BUW'}

MODULE_COLS = [
    'MODULE.serialNumber',
    'MODULE.IS_PREPRODUCTION_MODULE',
    'PCB_0.PCB_DESIGN_VERSION',
    'MODULE.type_code',
    'MODULE.stages',
    'MODULE.locations',
]

FLAVOR_MAP = {
    'OUTER_SYSTEM_QUAD_MODULE':    'OS Quad',
    'L1_QUAD_MODULE':              'IS Quad',
    'TRIPLET_L0_RING0_MODULE':     'Triplet R0',
    'TRIPLET_L0_RING0.5_MODULE':   'Triplet R0.5',
    'TRIPLET_L0_STAVE_MODULE':     'Triplet Stave',
}

# Production design version(s) accepted per type_code
PRODUCTION_DESIGN = {
    'OUTER_SYSTEM_QUAD_MODULE':    {'4'},
    'L1_QUAD_MODULE':              {'5'},
    'TRIPLET_L0_RING0_MODULE':     {'5'},
    'TRIPLET_L0_RING0.5_MODULE':   {'5'},
    'TRIPLET_L0_STAVE_MODULE':     {'5'},
}

FLAVOR_ORDER = ['OS Quad', 'IS Quad', 'Triplet R0', 'Triplet R0.5', 'Triplet Stave']

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _has_final_cold(stages):
    if not hasattr(stages, '__len__'):
        return False
    return any(s.get('code') == 'MODULE/FINAL_COLD' for s in stages)


def _current_institution(locs):
    """Return the institution from the most-recent location entry, or None."""
    if not hasattr(locs, '__len__') or len(locs) == 0:
        return None
    valid = [l for l in locs if isinstance(l, dict) and l.get('dateTime')]
    if not valid:
        return None
    return max(valid, key=lambda l: l['dateTime'])['institution']


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main():
    df, data_date = parquet_to_df(Path(f'{DATA}/df_pixel_modules.parquet'), columns=MODULE_COLS)
    print(f"Data as of {data_date}\n")

    # Production filter: SN regex, not pre-production, known type, production design version
    sn_mask      = df['MODULE.serialNumber'].str.contains('20UP[IG]M[0125S][345]', na=False)
    preprod_mask = df['MODULE.IS_PREPRODUCTION_MODULE'].ne(True)
    type_mask    = df['MODULE.type_code'].isin(FLAVOR_MAP)
    df = df[sn_mask & preprod_mask & type_mask].copy()

    design_ok = df.apply(
        lambda r: r['PCB_0.PCB_DESIGN_VERSION'] in PRODUCTION_DESIGN.get(r['MODULE.type_code'], set()),
        axis=1,
    )
    df = df[design_ok].copy()

    # Require FINAL_COLD signed off
    df = df[df['MODULE.stages'].apply(_has_final_cold)].copy()

    df['current_inst'] = df['MODULE.locations'].apply(_current_institution)
    df['flavor']       = df['MODULE.type_code'].map(FLAVOR_MAP)

    total_fc = len(df)
    no_loc   = df['current_inst'].isna().sum()

    print(f"Production modules with FINAL_COLD: {total_fc}  (no location history: {no_loc})\n")

    # ------------------------------------------------------------------
    # Full institution breakdown — helps identify additional loading sites
    # ------------------------------------------------------------------
    print("=== Current institution for all FINAL_COLD production modules ===")
    inst_counts = (
        df.groupby('current_inst', dropna=False)
        .size()
        .sort_values(ascending=False)
        .rename('count')
    )
    print(inst_counts.to_string())
    print()

    # ------------------------------------------------------------------
    # Modules at known loading sites
    # ------------------------------------------------------------------
    at_loading = df[df['current_inst'].isin(LOADING_SITES)].copy()
    print(f"=== Modules at loading sites {sorted(LOADING_SITES)} ===\n")

    # Per-site × per-flavor pivot
    pivot = (
        at_loading.groupby(['current_inst', 'flavor'])
        .size()
        .unstack(fill_value=0)
        .reindex(columns=[f for f in FLAVOR_ORDER if f in at_loading['flavor'].unique()], fill_value=0)
    )
    pivot['Total'] = pivot.sum(axis=1)
    print(pivot.to_string())
    print()

    # Totals row
    totals = at_loading.groupby('flavor').size().reindex(
        [f for f in FLAVOR_ORDER if f in at_loading['flavor'].unique()], fill_value=0
    )
    totals['Total'] = totals.sum()
    print("--- Total across all loading sites ---")
    print(totals.to_string())
    print()

    # Grand total
    print(f"Grand total at loading sites: {len(at_loading)}")


if __name__ == '__main__':
    main()
