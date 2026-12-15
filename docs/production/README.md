# ITk Pixel module production: reference documentation

This is a description of how the production works: who does what, where, with which components and procedures, and how
that changed over time. It is background for the analysis agents and the source text for the production paper. Its
files follow the paper sections in `docs/findings/README.md`.

| File | Paper section | Content |
|---|---|---|
| [overview.md](overview.md) | overview | Project scope, module types, clusters and sites, targets, timeline |
| [components.md](components.md) | components | Bare modules (sensor and FE vendors, hybridisation), flexes (vendors, batches), flex QC |
| [qc-procedure.md](qc-procedure.md) | qc-procedure | Stage sequence, tests at each stage, grading and yield tiers, procedure changes |
| [logistics.md](logistics.md) | logistics | Shipping routes, service sites (parylene, loading, transit), stock and allocation |
| [software.md](software.md) | software | Production database, YARR / analysis versions, export, grading code |

Yield and failure modes are written up as findings (`docs/findings/`), not here.

## Sources and conventions
- Every fact names its source: **[data]** = derived from the PDB export (state the export date and how it was counted);
  **[user]** = told by the production coordinator; **[doc]** = a named document or sheet; **[repo]** = existing
  `docs/knowledge/` note or code (link it).
- Numbers from the data carry the export date. Re-derive them rather than editing them by hand.
- Open questions are listed at the end of each file under **Gaps**; remove them once they are answered.
- Quantitative analyses (flows, times, yields) belong to the exploration agents (`docs/research_questions.md`;
  E5 / C1 / C3 / C8 cover the overview section). This folder holds the descriptive layer they build on, and links to
  their confirmed findings.
- Operators are never named (see the ground rules in `docs/research_questions.md`).
