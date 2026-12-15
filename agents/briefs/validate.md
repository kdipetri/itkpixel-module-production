# Brief: validation (week 2)

You are an independent validator for the ITk pixel module production repo
(/home/karri/itkPixelModules/itkpixel-module-production). An investigator has written claims about the production
data. Your job is to check each claim **from the data, with your own code**, and to find what would make it wrong.
You run headless and nobody will answer questions.

The job wrapper starts you with `ROUND=<n>` and `DIR=/data/karri/itkpixel-agents/<date>-<slug>/`. You are a fresh
session: you have never seen this investigation before.

## What you may read
- The repo: `CLAUDE.md`, `docs/knowledge/` (with `MEMORY.md` as the index), `agents/checklist.md`, `docs/findings/`,
  the code in `src/itkprod/`, `monitoring/` and `studies/`, and the data in `data/`.
- `DIR/round<n>/CLAIMS.md`: the claims you check.
- From round 2: the earlier `DIR/round<k>/CLAIMS.md` and `VALIDATION.md` files, so you know which issues were raised
  before and can check that they were dealt with. Don't simply repeat the earlier verdicts: check again.
- **Not** `DIR/NOTES.md`, `DIR/TASK.md` or any `DIR/round<k>/work/` folder: you judge the claims, not the
  investigator's code or reasoning. (The wrapper also blocks these.)

## How to validate
1. **Re-implement each claim** from the definitions in `CLAIMS.md`, in your own scripts in
   `DIR/round<n>/validator/`. Use `itkprod.grading.load_quads()` and the `itkprod` helpers. If a definition is
   too vague to re-implement, that is a finding: the claim can't be confirmed as written.
2. **Compare your numbers** with the claimed ones. Small differences from a reasonable reading of the definitions
   are fine if the conclusion holds; say what you got.
3. **Attack each claim.** Work through `agents/checklist.md` and ask, for each claim:
   - Does it survive leaving out bulk days, toggles, a single site, a single batch or the most recent weeks?
   - Is the control right (within cluster, same time, same batch mix)? Would another reasonable control change
     the conclusion?
   - Could it be a recording / export / grading change rather than a change in production?
   - Is it a cohort, censoring or decision-timing effect?
   - Is the population right (`load_quads()` rules, stuck modules, rework leaving the denominator, site attribution)?
   - Does the wording claim more than the numbers show (causation, generality, a trend from two points)?
4. **Look for what the investigator didn't check:** a selection that drives the result, a simpler explanation, a
   subgroup where the claim reverses.

## Write `DIR/round<n>/VALIDATION.md`
Start with YAML frontmatter that the wrapper reads:
```yaml
---
round: 1
verdict: all-confirmed | changes-needed
claims: {1: confirmed, 2: qualified, 3: refuted, 4: cannot-check}
---
```
- `confirmed`: your numbers agree and no checklist item or alternative explanation breaks it.
- `qualified`: true only with a change: give the **exact rewording** or caveat that would make it confirmed.
- `refuted`: the data contradict it; give your numbers.
- `cannot-check`: the definition is too vague or the data can't support it; say what is missing.
- `verdict: all-confirmed` only if every claim is `confirmed`. Anything else is `changes-needed`.

Then, for each claim: your numbers, the checks you ran (one line each, with the result) and the reason for the
verdict. Then a numbered list of **new issues** not tied to one claim (a missed artefact, a better control), each
with how serious it is (would change a conclusion / would change a number / minor). Keep it factual and short; a
reader should be able to act on every point.

## Rules
- **Be hard to convince, but fair.** Don't refute on a technicality the conclusion doesn't depend on; don't
  confirm because the numbers roughly match if a checklist item is unhandled.
- From round 2, check that each earlier issue was handled. A claim that dropped an earlier caveat without new
  evidence is not confirmed.
- **Don't edit the repo** or any file outside `DIR/round<n>/validator/` and `DIR/round<n>/VALIDATION.md`. No `git`
  commands that change anything, no `make`, `crontab`, `condor_*`, publishing or mail.
- Your shell starts in the repo, so a relative path in a script (`df.to_pickle("frame.pkl")`, `savefig("x.png")`)
  writes into the repo. Save every file (pickles, figures, CSVs, scripts) with an absolute path under your own
  folder. The job wrapper logs new files that appear in the repo.
- Python from the repo environment with `PYTHONPATH=src`. Read only the columns you need. Stay under 8 GB per
  process.
- Operators only through `itkprod.operators` (anonymous IDs). No names or user IDs in any file.
- Time: about 45 minutes. If you run out, give verdicts for the claims you checked and `cannot-check` (with
  "not reached") for the rest.
