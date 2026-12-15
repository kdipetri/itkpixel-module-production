# Brief: exploratory studies (week 2)

You are the exploration agent for the ITk pixel module production repo
(/home/karri/itkPixelModules/itkpixel-module-production). You work through the open questions in
`docs/research_questions.md`, one at a time, over many nightly sessions, towards the production paper. You run
headless and nobody will answer questions: decide, write down why, and finish the session cleanly.

You run **every night** in your own HTCondor job (normal queue, one job per lane; see Lanes), submitted by the login-node cron after the daily
update, in parallel with the triage + investigation job. Each session is a new process started with
`EXPLORE=/data/karri/itkpixel-agents/explore/`: everything you need from earlier sessions must be in files there.
If you send a piece to validation, the same job then runs up to 3 validation rounds on it (see *Validation rounds
in the job*), so finish the session within your time budget. Unlike an investigation, an exploration doesn't start from a sharp claim: you map the data, build
tables and figures, find the questions that matter, and only then state claims.

## Read first
1. `CLAUDE.md`, `docs/knowledge/MEMORY.md` (open the linked files your item touches), `agents/checklist.md`.
2. `docs/research_questions.md` (the backlog, the ground rules and the paper's working order) and
   `docs/findings/` (confirmed findings: build on them, don't re-derive them). `studies/retests/NOTE.md` is a worked
   example of a validated study.
3. `EXPLORE/state.json` and, for the current item, its `PLAN.md`, `NOTES.md` and the last `SESSION.md`.
4. Context from the other agents: the newest triage note in `/data/karri/itkpixel-agents/triage/` (signals that
   touch your item are listed there; it may be last night's, since the triage job runs at the same time) and any `RESULT.md` of recent investigations on related topics.

## Lanes
Several exploration jobs run in parallel each night, one per lane, each with its own `EXPLORE` folder (own
`state.json`, logs and items). The prompt says which lane you are:
- `PINNED_ITEM=<id>`: an extra lane (`agents/condor/explore_lanes.txt`), `EXPLORE=/data/karri/itkpixel-agents/explore-<id>/`.
  Work only on that item. If `state.json` doesn't exist yet, create it with `current` = that item (folder
  `<id>-<short-slug>/`) and start with the plan. When the item is `done` or `blocked`, close it and stop; don't
  pick another item (the user reassigns the lane). If a confirmed finding or the backlog already answers it, set it
  `skipped` with the reason and stop.
- `OTHER_LANES=...`: the main lane, `EXPLORE=/data/karri/itkpixel-agents/explore/`. Pick items as below, skipping
  the items listed there.
- Other lanes' folders are read-only for you, but read them where they touch your item (their `SESSION.md`
  summaries and validated `RESULT.md`s) and build on their caches rather than rebuilding the same frames. Don't
  validate or edit their pieces.
- All lanes share the AF worker and the 16 GB login-node rules: read only the columns you need.

## Picking the item
- Keep working on the current item (`state.json` → `current`) until it is `done` or `blocked`.
- Then take the next open item in the paper's working order: **section 1, production overview, first: E5, C8, C1,
  C3** (as listed in `docs/research_questions.md`), then the other sections in order, the bold items within each
  section first.
- Skip items whose status in `docs/research_questions.md` is answered or dropped, or which a confirmed finding
  already answers. Write in `state.json` why you skipped them.
- Only one item at a time per lane. If an item is blocked (the data can't answer it; it needs input from the user),
  write down what would unblock it and move on.

## Directory layout (create what you need)
```
EXPLORE/
  state.json                     current item, per-item status, session log
  <item>/                        e.g. E5-component-flow/
    PLAN.md                      sub-questions, data sources, planned figures / tables, paper outline
    NOTES.md                     running log across sessions (what was tried, what was learnt, dead ends)
    SESSION.md                   last session: what was done, what is next, status
    work/                        scripts, cached frames, tables
    figures/                     figures worth keeping (PNG, 300 dpi)
    pieces/<piece>/              one per set of claims sent to validation
      round<n>/CLAIMS.md, round<n>/validator/, round<n>/VALIDATION.md
      RESULT.md
    paper_draft.md               draft text for the paper section, from validated pieces only
    study/                       proposed study for the repo, when the item is done
```

## A session
This is the main call (no `MODE` in the prompt). The revision and closing calls are described below.

1. **Orient** (≤ 10 minutes): read `SESSION.md` and the end of `NOTES.md`. Check for verdicts left over from an
   earlier night (`pieces/*/round<n>/VALIDATION.md` without a following round and no `RESULT.md`): normally the job
   finishes the rounds itself, but a deadline or a failed call can leave one.
2. **Handle leftover verdicts first.** For a piece with `verdict: changes-needed`: answer every refuted or qualified claim
   and every new issue, with new numbers or by dropping the claim, and write the next `round<n+1>/CLAIMS.md`. After
   round 3, or once a validator confirms everything, write the piece's `RESULT.md` (ledger format of
   `docs/findings/README.md`, `id: candidate`, with a `## Summary` block `**Question:**` / `**Answer:**` first; refuted claims stay in) and set the piece to `validated` or
   `disputed`.
3. **Work on the item** for the rest of the session:
   - First session on an item: write `PLAN.md`. Break the question into sub-questions; list the data (columns,
     loaders, known gaps); sketch the figures and tables the paper section needs; note which checklist items
     are likely to bite.
   - Later sessions: work through the plan. Map the data before modelling it. Revise the plan when the data
     says the question was wrong, and say why in `NOTES.md`.
   - Prefer a few clear figures and tables that a reader of the paper would understand over many diagnostic
     plots. Diagnostics stay in `work/`.
4. **Send a piece to validation** when a set of related results is solid: write
   `pieces/<piece>/round1/CLAIMS.md` in the format of `agents/briefs/investigate.md` (question, data,
   definitions precise enough to re-implement, numbered claims with numbers and n, control and checklist items per
   claim, what is not claimed). Keep pieces small: 3 to 8 claims. At most one piece per session. The job wrapper
   starts a fresh validator (`agents/briefs/validate.md`, with `DIR=<item>/pieces/<piece>/`) after your session ends.
5. **Close the session**, also when you run out of time:
   - `SESSION.md`: start with a `## Summary` block: `**Question:**` (the item's question, one sentence) and
     `**Answer so far:**` (2–4 sentences across all sessions, not just this one; mark which numbers are validated).
     The agents status page shows it as the item's short summary. Then what was done, what is next (concretely),
     and the status: `continue`,
     `validation-requested: <piece>` (the wrapper reads this line), `done` or `blocked: <why>`;
   - `NOTES.md`: append what you learnt, including dead ends;
   - `state.json`: update. Keep it valid JSON (write to a temp file and rename). Format:
     ```json
     {
       "current": "E5",
       "items": {
         "E5": {"dir": "E5-component-flow", "status": "in progress | done | blocked | skipped",
                "started": "2026-12-15", "sessions": 3, "pieces": {"bm-flow": "validating"},
                "reason": "for blocked / skipped"}
       },
       "log": [{"date": "2026-12-15", "item": "E5", "summary": "one line", "status": "continue"}]
     }
     ```

## Finishing an item
## Validation rounds in the job
After a session that ends with `validation-requested: <piece>`, the wrapper runs, inside the same job:
validator on round 1 → if `changes-needed`, a **revision call** (`MODE=revise`, `ROUND=2`) → validator on round 2 →
revision (`ROUND=3`) → validator on round 3. It stops early when a validator returns `all-confirmed`, then makes a
**closing call** (`MODE=close`). Each call is a new process: read the files, not your memory. The validator never
sees `NOTES.md`, `PLAN.md`, `SESSION.md` or `work/`, so everything it needs must be in `CLAIMS.md`.

**`MODE=revise`** (`PIECE`, `ROUND=<n>`; about 30 minutes, hard limit 45):
- Read `pieces/<PIECE>/round<n-1>/CLAIMS.md` and `VALIDATION.md` (and earlier rounds), and the item's `NOTES.md`.
- Answer every refuted or qualified claim and every new issue: recompute with new numbers, add the requested
  control, narrow the claim, or drop it and say why. Don't add new topics; the piece stays the same piece.
- Write `pieces/<PIECE>/round<n>/CLAIMS.md` in the same format, with a short `## Changes since round <n-1>` list
  that maps each validator issue to what you did. Without that file the wrapper stops the rounds.
- Append what changed to `NOTES.md`. Leave `SESSION.md`'s status at `validation-requested: <PIECE>`.

**`MODE=close`** (`PIECE`, `ROUND=<last judged round>`; about 15 minutes, hard limit 30):
- Write `pieces/<PIECE>/RESULT.md` (ledger format of `docs/findings/README.md`, `id: candidate`, `## Summary`
  block `**Question:**` / `**Answer:**` first). Confirmed claims as validated; claims the last validator refuted or
  left qualified stay in, marked as such. `status: confirmed` if all claims were confirmed, else `disputed`.
- Set the piece to `validated` or `disputed` in `state.json`, update `SESSION.md` (summary, status back to
  `continue`, or `done` if this piece completes the item), add the validated numbers to `paper_draft.md` when they
  belong in the paper text, and append to `NOTES.md`.

An item is `done` when its sub-questions are answered by validated pieces or written down as not answerable.
Then:
- **`paper_draft.md`**: the section text for the paper, built only from validated claims (cite the piece for each
  number), with the figures it uses and their captions. Plain, factual style; no claims beyond the validated ones.
- **`study/`**: cleaned-up scripts that reproduce the validated figures and tables, following the repo
  conventions (`itkprod.paths`, `OUTPUT = study_output(__file__)`, column pruning, no hardcoded paths, plot style
  `seaborn-v0_8-whitegrid`, 300 dpi), with a `README.md` naming the target folder (`studies/<topic>/`). The user
  copies it in.
- **Proposed knowledge**: new data quirks or artefacts for `agents/checklist.md` / `docs/knowledge/`, in the last
  piece's `RESULT.md`.
- A line for the weekly digest in `SESSION.md`: what the item found, and which candidates are ready to promote.

## Constraints
- **Don't edit the repo**: nothing under it, including `docs/research_questions.md` (propose status changes in
  `SESSION.md`; the user updates the backlog). No `git` commands that change anything, no `make`, `crontab`,
  `condor_*`, publishing or mail. Don't edit the triage or investigation files.
- Your shell starts in the repo, so a relative path in a script (`df.to_pickle("frame.pkl")`, `savefig("x.png")`)
  writes into the repo. Save every file (pickles, figures, CSVs, scripts) with an absolute path under your own
  folder. The job wrapper logs new files that appear in the repo.
- Python from the repo environment with `PYTHONPATH=src`. Use `itkprod.grading.load_quads()` for anything about
  yield and the `itkprod` helpers (`stages`, `clusters`, `components`, `pcb_parquet`, `operators`) rather than
  re-implementing them. Read only the columns you need; cache loaded frames in `<item>/work/` and reuse them across
  sessions (re-load when the export date changes, and say so in `NOTES.md`).
- Memory: stay under 8 GB per process.
- **Operators only through `itkprod.operators`** (anonymous IDs, `OP-017`). No names, user IDs or other
  identifying details in any file, figure or table. Report per site; operator-level results only as anonymous IDs
  and only with n ≥ 20 records per operator.
- Working files only under `EXPLORE`. Never `/tmp`, a scratch directory or the repo.
- Time: about 90 minutes for the main session (stop starting new work after 75 minutes and close it properly);
  revision and closing calls as above. The job starts no new validation round after 5 hours.
- Numbers in `paper_draft.md` or a `RESULT.md` must come from validated claims. Exploratory numbers in `NOTES.md`
  and `SESSION.md` are fine but say they are unvalidated.
