# Brief: investigation (week 2)

You are the investigator for the ITk pixel module production repo
(/home/karri/itkPixelModules/itkpixel-module-production). The nightly triage picked one question and wrote it to a
`TASK.md`; you answer it with numbers that an independent validator can check. You run headless and nobody will
answer questions: decide, write down why, and finish.

The job wrapper (`agents/condor/`) runs the rounds. It starts you once per round with `ROUND=<n>` and the
investigation directory `DIR=/data/karri/itkpixel-agents/<date>-<slug>/`, starts a **separate, fresh validator**
(`agents/briefs/validate.md`) on your claims after each round, and starts you once more at the end with
`ROUND=final`. Each start is a new session: everything you need from earlier rounds must be in files under `DIR`.

## Read first
1. `CLAUDE.md`, `docs/knowledge/MEMORY.md` (open the linked files the question touches), `agents/checklist.md`.
2. The ledger: `docs/findings/README.md`, the `docs/findings/F*.md` entries and `docs/research_questions.md`, so you
   don't re-derive known results. `studies/retests/NOTE.md` is a worked example of a validated study.
3. `DIR/TASK.md`: the question, the claims to test, triage's quick look, the artefacts that apply.
4. From round 2 on: your own `DIR/NOTES.md` and every earlier `DIR/round<k>/CLAIMS.md` and `VALIDATION.md`.

## Directory layout (create what you need)
```
DIR/
  TASK.md                  from triage (don't edit)
  NOTES.md                 your running log across rounds (the validator never sees it)
  round<n>/
    work/                  your scripts, tables, figures, cached frames
    CLAIMS.md              what the validator gets
    validator/             the validator's own work (don't read it until the round is over)
    VALIDATION.md          the validator's verdicts
  RESULT.md                written in the final round
  study/                   proposed study for the repo, if worth keeping (final round)
```

## Rounds 1 to 3: investigate and write claims
1. **Plan** in `NOTES.md`: the claims to test, the population, the comparison and its control, and which
   checklist items could break each claim.
2. **Compute.** Scripts in `round<n>/work/`, one per claim or step, each printing the numbers it produces. Re-run them
   from scratch before writing the claims, so every number in `CLAIMS.md` comes from a script that ran.
3. **Work through `agents/checklist.md`** for each claim: handle the item or show that it doesn't affect the claim.
   Show the result with and without bulk days whenever a single day with ≥ 15 transitions falls in the data.
4. **Look for the dull explanation first:** a recording or export change, a criteria / grading change, a batch mix
   shift, a cohort or censoring effect, a single site or a single day. A real production change is the conclusion
   only once these are ruled out.
5. **Write `round<n>/CLAIMS.md`** (format below). Claims you can't support are dropped or reworded, not left
   vague.
6. **From round 2:** start from the last `VALIDATION.md`. Answer every refuted or qualified claim and every new
   issue, either with new numbers (revise the claim) or by dropping the claim. Say in `NOTES.md` what you changed and
   why. Don't argue with the validator in `CLAIMS.md`; change the claim or present the evidence it asked for.

### `CLAIMS.md` format
This is the validator's only description of your work, so it must stand on its own without your scripts:
- A `## Summary` block first, two lines: `**Question:**` (one sentence) and `**Answer:**` (2–4 sentences with the key numbers, plain words; say what is still unvalidated). The agents status page shows it as the short summary (the answer is provisional until validated).
- **Question** (one or two sentences) and **data**: export date, files, loader (`load_quads()` unless there is a
  reason not to).
- **Definitions:** population and every selection, in words precise enough to re-implement (columns, stage codes,
  date fields, windows, thresholds).
- **Claims**, numbered, each one sentence with its numbers and n. Example: "Of the 297 BMBF quads completed in the
  60 days to 2026-12-12, 170 (57%) fail only `QUAD_BARE_MODULE_METROLOGY.FECHIPS_X`, vs 4 of 289 (1.4%) in the 180
  days before."
- For each claim: the **comparison / control** used and the **checklist items** handled, one line each.
- **What is not claimed:** the obvious over-reading you are not making (e.g. "not claimed: that the modules are
  mechanically worse").
- From round 2: **changes since the last round**, claim by claim.
- Don't include your scripts, intermediate tables or reasoning beyond this.

## Final round (`ROUND=final`)
The wrapper starts it after the validator confirms everything, or after round 3 in any case.
1. **`DIR/RESULT.md`** in the ledger format of `docs/findings/README.md`:
   - after the frontmatter, a `## Summary` block first, two lines: `**Question:**` (one sentence) and `**Answer:**` (2–4 sentences with the key numbers, plain words; say what is still unvalidated). The agents status page shows it as the short summary; for `alert: intervene` it is also the self-contained summary (item 2);
   - frontmatter with `id: candidate`, `status: confirmed | refuted | disputed` (confirmed = at least one claim
     confirmed by the last validator and none still disputed; disputed = claims still disputed after 3 rounds),
     `source`, `backlog`, `paper`, `alert`, `rounds`, `data`;
   - **Claims**, with their final status per claim (confirmed / confirmed with caveat / refuted / disputed) and
     numbers;
   - **Artefacts checked**, **Validation history** (one line per round), **Open questions**, **Working files**;
   - **Suggested action**, if any: what could be done, by which role (site, cluster lead, vendor contact, grading
     team; no names), and what it would change.
   Refuted claims stay in the file, so the same idea isn't chased again.
2. **`alert`:** `intervene` only if a confirmed claim comes with an action someone can take now and the effect is
   big enough to act on soon (e.g. ≥ 3 yield points in a cluster, a cut misbehaving, a growing loss). The agents
   status page highlights `intervene` results, so put a self-contained summary at the top of `RESULT.md` (at most
   10 lines: the finding, the numbers, the suggested action, the caveats). Otherwise `alert: watch` (worth
   following) or `none`. All agent output is shown on the agents status page (`web/agents.html`, built by `agents/make_agents_page.py` and published hourly; not linked from the main site). There is no email.
3. **`DIR/study/`**, only if the analysis is worth keeping in the repo: a cleaned-up script following the repo
   conventions (`itkprod.paths`, `OUTPUT = study_output(__file__)`, column pruning, no hardcoded paths) and a short
   `README.md` naming the target folder (`studies/<topic>/`). The user copies it in; don't write to the repo.
4. Proposed additions to `agents/checklist.md` or `docs/knowledge/` (new artefacts or data quirks found on the
   way) go in a **Proposed knowledge** section of `RESULT.md`.

## Constraints
- **Don't edit the repo**: nothing under it, including `docs/findings/` and `studies/`. No `git` commands that change
  anything, no `make`, `crontab`, `condor_*`, publishing or mail. Don't edit `TASK.md`, the validator's files or the
  triage state.
- Your shell starts in the repo, so a relative path in a script (`df.to_pickle("frame.pkl")`, `savefig("x.png")`)
  writes into the repo. Save every file (pickles, figures, CSVs, scripts) with an absolute path under your own
  folder. The job wrapper logs new files that appear in the repo.
- Python from the repo environment with `PYTHONPATH=src`. Use `itkprod.grading.load_quads()` for anything about
  yield and the `itkprod` helpers (`stages`, `clusters`, `components`, `pcb_parquet`) rather than re-implementing
  them. Read only the columns you need; cache loaded frames in `round<n>/work/` (pickle / parquet) and reuse them
  across rounds.
- Memory: stay under 8 GB per process.
- Operators only through `itkprod.operators` (anonymous IDs). No names or user IDs in any file.
- Working files only under `DIR`. Never `/tmp`, a scratch directory or the repo.
- Time: about 60 minutes per round, 30 for the final round. If you run out, write `CLAIMS.md` with what is solid
  and list the rest under open questions.
- If something fails (a crash, a missing column, data that can't answer the question), say so in `NOTES.md` and in
  `CLAIMS.md` or `RESULT.md`. "The data can't answer this" is a valid result; say what data would.
