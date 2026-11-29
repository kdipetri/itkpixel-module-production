"""Yield projection for quad module production.

Assumptions:
- All remaining ungraded modules (both already registered and yet to be
  produced) will have IREF_TRIM version 1 applied.
- The yield rate for those modules is estimated from the subset of currently
  graded modules that already have IREF_TRIM version 1.
- Currently graded modules are treated as fixed — their outcomes are known.

Production targets (denominator basis):
  HPK:     5 950
  Advafab: 4 000
  IZM:     1 650
  Total:  11 600
"""

from __future__ import annotations

from itkprod.grading import load_quads, vendor

TARGETS = {"HPK": 5950, "Advafab": 4000, "IZM": 1650}
CATEGORIES = [
    ("green",                       "Green"),
    ("yellow",                      "Loadable"),
    ("electrical.marginal_trims",   "Marg. trims (excl. green)"),
    ("electrical.modules_with_cc",  "≤2 CC/chip (excl. green)"),
]


def main() -> None:
    denom, quads = load_quads()

    quads["_vendor"] = quads["BARE_MODULE_0.batch_number"].apply(vendor)
    quads["_iref1"]  = quads["FE_CHIP_0.TARGET_IREF_TRIM_VERSION"].astype(str).isin(["1"])
    denom = quads.loc[denom.index]

    denom_iref1 = denom[denom["_iref1"]]

    total_target = sum(TARGETS.values())

    # -----------------------------------------------------------------------
    # Per-vendor stats
    # -----------------------------------------------------------------------
    print("=" * 78)
    print("  Current state")
    print("=" * 78)
    print(f"  {'Vendor':<10} {'Registered':>11}  {'In denom':>9}  {'IREF1 in denom':>15}")
    print(f"  {'-'*10} {'-'*11}  {'-'*9}  {'-'*15}")
    for v in TARGETS:
        n_reg   = (quads["_vendor"] == v).sum()
        n_denom = (denom["_vendor"] == v).sum()
        n_iref1 = (denom_iref1["_vendor"] == v).sum()
        print(f"  {v:<10} {n_reg:>11,}  {n_denom:>9,}  {n_iref1:>15,}")

    # -----------------------------------------------------------------------
    # IREF1 yield rates (used as projection basis)
    # -----------------------------------------------------------------------
    print()
    print("=" * 78)
    print("  IREF_TRIM v1 yield rates (basis for projection)")
    print("=" * 78)
    iref1_rates: dict[str, dict[str, float]] = {}
    header = f"  {'Vendor':<10}"
    for _, label in CATEGORIES:
        header += f"  {label:>16}"
    print(header)
    print(f"  {'-'*10}" + "  " + "  ".join(["-"*16]*len(CATEGORIES)))
    for v in TARGETS:
        grp = denom_iref1[denom_iref1["_vendor"] == v]
        iref1_rates[v] = {}
        row = f"  {v:<10}"
        for cat, label in CATEGORIES:
            col = f"GRADING.GRADE.{cat}"
            n = len(grp)
            p = (grp[col] == 1).sum() if n > 0 else 0
            rate = p / n if n > 0 else 0.0
            iref1_rates[v][cat] = rate
            row += f"  {p:>5}/{n:<5} ({100*rate:>4.1f}%)"
        print(row)

    # -----------------------------------------------------------------------
    # Projection
    # -----------------------------------------------------------------------
    print()
    print("=" * 78)
    print(f"  Yield projection  (targets: HPK={TARGETS['HPK']:,}  Advafab={TARGETS['Advafab']:,}  IZM={TARGETS['IZM']:,}  Total={total_target:,})")
    print("=" * 78)
    print(f"  Remaining modules use IREF_TRIM v1 yield rates above.")
    print()

    for cat, label in CATEGORIES:
        col = f"GRADING.GRADE.{cat}"
        print(f"  --- {label} ---")
        print(f"  {'Vendor':<10} {'Target':>8}  {'Currently passing':>18}  {'Remaining':>10}  {'Proj. additional':>17}  {'Proj. total':>12}  {'Proj. yield':>12}")
        print(f"  {'-'*10} {'-'*8}  {'-'*18}  {'-'*10}  {'-'*17}  {'-'*12}  {'-'*12}")

        total_proj = 0
        for v in TARGETS:
            target      = TARGETS[v]
            n_denom_v   = (denom["_vendor"] == v).sum()
            current_pass= int((denom[denom["_vendor"] == v][col] == 1).sum())
            remaining   = max(target - n_denom_v, 0)
            rate        = iref1_rates[v][cat]
            proj_add    = remaining * rate
            proj_total  = current_pass + proj_add
            proj_yield  = proj_total / target
            total_proj += proj_total
            print(f"  {v:<10} {target:>8,}  {current_pass:>12,} ({100*current_pass/n_denom_v:>4.1f}%)  {remaining:>10,}  {proj_add:>12,.0f} ({100*rate:>4.1f}%)  {proj_total:>12,.0f}  {100*proj_yield:>11.1f}%")

        total_denom = sum((denom["_vendor"] == v).sum() for v in TARGETS)
        total_cur   = sum(int((denom[denom["_vendor"] == v][col] == 1).sum()) for v in TARGETS)
        total_rem   = sum(max(TARGETS[v] - (denom["_vendor"] == v).sum(), 0) for v in TARGETS)
        print(f"  {'TOTAL':<10} {total_target:>8,}  {total_cur:>12,} ({100*total_cur/total_denom:>4.1f}%)  {total_rem:>10,}  {'':>17}  {total_proj:>12,.0f}  {100*total_proj/total_target:>11.1f}%")
        print()


if __name__ == "__main__":
    main()
