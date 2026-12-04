---
name: intersect-yellow-blob-fix
description: Bug fix — _intersect_yellow_blob rewrite to correctly handle UG missing-data and FC below-threshold modules
metadata: 
  node_type: memory
  type: project
  originSessionId: b00ea6c9-db07-4bec-bbfc-7e74e13b2b24
  modified: 2026-09-15T09:59:10.181Z
---

## Problem (Sep 2026)

After the Disabled Columns prefix fix ([[disabled-columns-prefix-fix]]), 7 France modules
remained as "Non-electrical":
- 6 UG/Graveyard modules: all profile blobs were `data_unavailable` → empty intersection → blob=None → "Non-electrical"
- 1 FC module (cross-profile): marginal_trims failed only on DC ≤ 6144 (below threshold); UpTo2CC failed only on AR_VDDD_TRIM → empty intersection → blob=None → "Non-electrical"

Additionally, 72 FC modules with DC ≤ 6144 as only failure were flowing through `classify_module`
correctly in old code (returning Python None → excluded from plot) but would be broken by
naive approaches.

## Fix applied to `analyze_quad_yield.py`

### `_apply_failure_filter(d: dict) -> dict`
New helper that strips below-threshold entries from a profile blob dict.
**Deliberately does NOT strip `data_unavailable`** — that's handled separately in
`_intersect_yellow_blob` so the two failure modes can be treated differently.

### `_intersect_yellow_blob` rewrite (two-step per profile)

**Step 1:** Strip `data_unavailable` entries → if profile becomes empty: `had_unavailable_only = True`, skip  
**Step 2:** Strip below-threshold entries via `_apply_failure_filter` → if now empty: `had_below_threshold = True`, save `real_entries` as `below_threshold_blob`, skip  
Otherwise: add filtered profile to `profile_dicts` for intersection.

**When `profile_dicts` is empty at end:**
- `had_below_threshold`: return `json.dumps(below_threshold_blob)` — the unstripped blob with DC keys.
  `classify_module` then applies its own value filter, finds nothing passes, returns Python `None`.
  Plot code (`if cat is None: continue`) correctly drops module. **Do NOT return bare `None`** —
  `classify_module(None)` returns the STRING "Non-electrical", not Python None.
- `had_unavailable_only` (only): return synthetic `{"_missing": {"reason": "data_unavailable"}}`.
  `classify_module` returns "Missing data only".
- Neither: return `None` (no applicable profiles at all).

## Final France results (Sep 15 2026)

| Outcome | Count |
|---|---|
| Non-electrical | 0 ✅ |
| Missing data only | 9 |
| Excluded (classify_module→None) | 76 (72 FC DC≤6144 + 4 UG) |

## Key insight

`classify_module(None)` returns the STRING `"Non-electrical"` — not Python `None`.
`classify_module(blob_with_only_below_threshold_keys)` returns Python `None`.
The plot code at line 558 uses `if cat is None: continue`, which catches Python None but NOT the string "Non-electrical". So returning bare `None` from `_intersect_yellow_blob` is wrong for below-threshold cases.

[[disabled-columns-prefix-fix]] [[data-model]]
