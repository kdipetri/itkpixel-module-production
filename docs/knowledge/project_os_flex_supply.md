---
name: project-os-flex-supply
description: "Flex supply facts from the user: OS 11,900 NCAB+Tecnomec bare ordered / 9,441 to assemble (2026-11-19); IS 500 ordered / 370 to assemble (2026-12-07), 1,648 bare for N12b/N13/N13b not yet in DB; sheet 'Good (Non-Japan)' = assembled"
metadata:
  node_type: memory
  type: project
  originSessionId: af1ecf46-6efe-4471-8582-3c1a0a6d2503
  modified: 2026-11-19T13:49:21.936Z
---

The user gave these flex supply numbers on 2026-11-19. They're used in plot_flex_status.py (`web/plots/flex_status_L2.png`, titled "OS Flexes (Technomec-Norbit + NCAB-GO)"):
- 11,900 NCAB + Tecnomec bare flexes ordered. The user first said 11,600 and then corrected it to 11,900.
- 9,441 to assemble.
- 1,648 bare flexes for N12b (630), N13 (748) and N13b (270) have not been registered in the DB yet, so the plot has no bare line.
- The DB has about 578 older unpopulated production bare PCBs (about 460 at GL). Their purpose is unknown.

Plot scope: production NCAB and Tecnomec batches (GO0–GO3, N1–N12a, plus the Chile N4+N5 dummy batch). HR batches are left out "for simplicity".

**Why:** none of this can be derived from the DB. The order total and the to-assemble target come only from the user.

**How to apply:** if bare PCBs for N12b/N13 show up in a later parquet, offer to bring back the bare line.

Production sheet *OS Flex by batches* tab (gid 398693213):
- Its "Good (Non-Japan)" column is really the number assembled into modules, and it lags by a couple of weeks. Its percentages are not QC yield.
- Its planned QC splits for GO2 and GO3 are wrong. Lecce was planned 297 and 200 but QC-ed 119 and 0; the rest went to Siegen and UK.
- 151 GO2 flexes were forwarded Lecce → Siegen without QC.
- GO3's Lecce location entries are same-day bare-shipment paperwork, not real stops.

Plot style the user approved: the cumulative_pipeline layout (8×5 figure, legend with a count column, grey `_plot_targets` lines), but with solid lines in C4/C3/C1/C2/C0 rather than the quad plot's dotted component lines. Related: [[project-us-assembly-pace]], [[project-flex-inventory-debug]].

**IS (L1) flexes** (user, 2026-12-07): 500 ordered, 370 to assemble. Used with the OS numbers as dotted target
lines on the Flexes page *Number of Flexes* cumulative plots (`analysis_pcb.FLEX_TARGETS`; OS + IS = the sums,
12,400 / 9,811). All 496 IS flexes in the DB are the Norbit batch with no number (`NA_…_29052026`), delivered to
Oklahoma in one shipment on 2026-06-01.
