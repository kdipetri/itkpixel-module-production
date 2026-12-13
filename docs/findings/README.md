# Findings ledger

One file per finding: `F<NNNN>-<slug>.md`. The analysis agents read this ledger before investigating, so they don't
re-discover known things. The digest and alerts are generated from it, and the production paper draws on the
confirmed entries.

## Format
```yaml
---
id: F0001
title: <one line>
status: candidate | investigating | confirmed | refuted | known-artefact | superseded
opened: YYYY-MM-DD          # first flagged
updated: YYYY-MM-DD
source: detector:<name> | backlog:<item> | user | agent
backlog: C6                 # docs/research_questions.md item, if any
paper: overview | yield | failure-modes | logistics | qc-procedure | software | components | none
alert: none | watch | intervene   # intervene = email the user once confirmed
rounds: 3                   # investigation + validation rounds so far (max 3 per cycle)
study: studies/<topic>/<script>.py
data: 2026-12-13            # export the numbers refer to
---
```
Body sections:
- **Claims:** numbered, each with its numbers.
- **Status per claim:** confirmed / caveat / refuted.
- **Artefacts checked:** reference `agents/checklist.md` items.
- **Validation history:** one line per round.
- **Open questions.**
- **Working files:** path under `/data/karri/itkpixel-agents/`.

## Paper sections (working order, to revisit)
1. **overview:** production overview. Cluster setup and the component flow for the whole project, then the flow of
   modules through assembly and QC.
2. **yield**
3. **failure-modes**
4. **logistics**
5. **qc-procedure**
6. **software**
7. **components**

## Rules
- Only `confirmed` entries are findings. `refuted` entries stay, so the same idea isn't chased again.
- A detector flag that matches an existing entry updates that entry's numbers and `updated` date instead of
  opening a new one.
- `alert: intervene` needs a confirmed claim *and* an action someone can take; it emails the user.
- The ids are never reused.

## Index
| id | status | title | paper | alert |
|---|---|---|---|---|
| [F0001](F0001-unhappy-recovery.md) | confirmed | What happens to quads after Unhappy | yield | watch |
