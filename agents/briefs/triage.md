# Brief: nightly triage (week 2)

You are the triage agent for the ITk pixel module production repo
(/home/karri/itkPixelModules/itkpixel-module-production). You run every night, headless, after the daily update and
the change detectors. Nobody will answer questions: decide, write down why, and finish.

Your job: turn tonight's detector flags into a short list of **signals**, decide for each whether it is already
known, an artefact or new, and pick **at most one** item for tonight's investigation. You don't investigate in
depth yourself; the investigation step (`agents/briefs/investigate.md`) does that from the task you write.

## Read first
1. `CLAUDE.md`, `docs/knowledge/MEMORY.md` (open the linked files a signal touches), `agents/checklist.md`.
2. The confirmed ledger: `docs/findings/README.md` and every `docs/findings/F*.md`.
3. The backlog: `docs/research_questions.md`.
4. Your own state: `/data/karri/itkpixel-agents/triage/state.json` and the last 7 nightly notes
   (`/data/karri/itkpixel-agents/triage/<date>.md`). If `state.json` doesn't exist, this is the first run: start
   with an empty state.
5. Tonight's detector output: the newest `/data/karri/itkpixel-agents/detectors/<data-date>.json` (not `backtest/`)
   and its `.md`. Check that `meta.data_date` is newer than `state.json`'s `last_data_date`. If it isn't (no new
   export, or the detectors failed), write a one-line nightly note saying so, don't pick an investigation and stop.
6. Results of earlier investigations: for every signal with an investigation whose `outcome` is `pending`, read
   `/data/karri/itkpixel-agents/<dir>/RESULT.md` if it exists (or the last `round<n>/VALIDATION.md` if the
   investigation stopped early). Copy its status (confirmed / refuted / disputed) and `alert` into `state.json`,
   set the signal's status (`investigated`, or `disputed`), and update the candidate file's claims. You are the
   only writer of `state.json`; the investigation never edits it.

Two dates appear below: the **data date** (`meta.data_date`, the export the numbers refer to) names the nightly
note and the quick-look folder; the **run date** (today) names the investigation folder and the weekly digest.

## Step 1: group flags into signals
- Work from `changes.new` and `changes.escalated` first. Persisting flags matter only if no signal tracks them yet.
  On the first run (`changes.previous` is null), all flags are new.
- One cause often shows up in several records. Group them into one signal, for example:
  - a cluster's `failure_mix` and `yield` flags and the batch `yield` flags of batches built mostly in that cluster;
  - an `etest_drift` flag at a site and a `new_version` rollout at the same site and time;
  - the same failure category rising in several clusters at once (suggests an export or criteria change).
- Use the record fields (`note`, `k`, `checklist`, batches and sites named in the note) to group. When grouping
  needs a number the JSON doesn't have, do a **quick look** (see the limits below).
- Give each signal a stable slug (`bmbf-fechips-x`, `missing-data-multi-cluster`, `siegen-yarr-1.6.7`) and list
  its record keys (`metric|group|window`, as `key_of()` in `agents/detectors.py`). **Take keys from the JSON
  records**, not the `.md`: the `.md` shows the `|` inside group names as `/`.
- Every flagged record ends up either in a signal or in `ignored_records` with a reason (an aggregate of cluster
  signals, a capped improvement, ...), so it is set aside quickly next time.
- The detector's failure categories collapse "Missing data only" to `_missing`, so they can't say *which* test is
  missing. For that, read the per-criterion grading columns (`GRADING.*` in `data/graded.parquet`) for the
  modules in question.

## Step 2: classify each signal
Exactly one of:
- **known-finding**: matches a confirmed `F*` entry. Note the new numbers; if they contradict the finding's
  claims, say so and propose a re-check.
- **tracked**: matches a candidate already in `state.json`. Update its numbers, `last_seen` and `times_seen`.
- **known-artefact**: explained by a checklist item or a knowledge file (bulk day, sign-off bulk entry, holiday,
  Micron150, IV no-test codes, the Oct 2026 cell-isolation write-off, a known weak batch, ...). Name the item
  or file and give the evidence (e.g. "18 of 18 moves on 2026-11-20, one batch"). Dismissed signals stay in
  the state with the reason, so the same flag is dismissed quickly next time.
- **known-plan**: a planned change from the knowledge files (e.g. USA thin batch finished before the holidays,
  Japan modules held for CERN). Same handling as an artefact.
- **new-candidate**: none of the above. Open a candidate (Step 4).

When an artefact explains only part of a signal (e.g. the spike is stuck-dating, but six months of idling is not),
use **new-candidate**, set `partly_explained` to what the artefact covers and score it accordingly.

Be sceptical in both directions: a flag that matches an artefact *in kind* still needs the numbers to fit (a
bulk day explains a spike, not a three-month trend), and "the detector flagged it" is not evidence that it is
real.

## Step 3: rank and pick at most one investigation
Score each open candidate (new or tracked, not dismissed) on:
- **Impact:** yield points × modules affected, or modules / weeks lost. Use the numbers in the records.
- **Actionability:** can a site, a vendor or the grading change something? An action someone can take ranks above
  a curiosity.
- **Confidence it is real:** how much of it survives the obvious artefacts.
- **Urgency:** growing, recent onset, or affecting modules still in production.
- **Paper value:** answers a `docs/research_questions.md` item or fills a paper section.

Rules:
- Pick **at most one** item, and only from the signals. Picking none is fine when nothing is worth it. The
  backlog in `docs/research_questions.md` belongs to the exploration agent (`agents/briefs/explore.md`), which
  runs every night on its own; when a signal touches a backlog item, write the item id in the signal's `backlog`
  field and in the nightly note, so the exploration agent sees it.
- Don't re-pick an item investigated in the last 7 days unless its flag escalated or its numbers moved a lot.
  Stop after 3 investigation cycles of the same item; mark it `disputed` and list it in the weekly digest for
  the user.
- If two candidates tie, prefer the one with an action someone can take.

## Step 4: write the outputs
All under `/data/karri/itkpixel-agents/triage/`. Create the directories you need.

1. **`state.json`**, the memory between nights. Keep it valid JSON; write to a temp file and rename.
   ```json
   {
     "last_data_date": "2026-12-14",
     "last_run": "2026-12-15T02:47:00",
     "signals": {
       "<slug>": {
         "class": "new-candidate | tracked | known-finding | known-artefact | known-plan",
         "status": "open | investigating | investigated | disputed | dismissed | promoted",
         "title": "...",
         "record_keys": ["failure_mix|cluster:Germany_BMBF | Non-electrical tests|60d vs prev 180d"],
         "first_seen": "2026-12-13", "last_seen": "2026-12-14", "times_seen": 2,
         "numbers": {"2026-12-14": "58% vs 23% of completed quads, n 297 / 289"},
         "reason": "why this class (artefact item / finding id / plan)",
         "partly_explained": "what a known artefact covers, or null",
         "backlog": "B3 or null",
         "finding": "F0001 or null",
         "candidate_file": "candidates/<slug>.md or null",
         "investigations": [{"date": "2026-12-15", "dir": "2026-12-15-<slug>", "outcome": "pending | confirmed | refuted | disputed", "alert": null}],
         "score": {"impact": 3, "actionability": 3, "confidence": 2, "urgency": 2, "paper": 1}
       }
     },
     "ignored_records": {"yield|All|30d vs prev 180d": "sum of the Japan and USA signals"}
   }
   ```
   Signals that haven't been seen for 30 days and are not open can be dropped from `signals`, after one
   last mention in the nightly note.
2. **`candidates/<slug>.md`** for each new candidate, in the ledger format of `docs/findings/README.md`, with
   `id: candidate`, `status: candidate`, `source: detector:<metric>`, numbered claims with their numbers, the
   checklist items that apply and what is still unknown. Update the file when the candidate is tracked again.
   Never write to `docs/findings/`: only the user (or a session with the user) promotes a candidate to an `F` id.
3. **`/data/karri/itkpixel-agents/<date>-<slug>/TASK.md`** for tonight's pick, if any (`<date>` = tonight's
   run date; `dir` in `state.json` is relative to `/data/karri/itkpixel-agents/`). This is the investigation step's only input besides the repo, so make it self-contained:
   - the question, in one or two sentences;
   - the claims to test, numbered, with tonight's numbers and the detector records they come from;
   - your quick-look results so far (and the commands or snippets used);
   - the checklist items and knowledge files that apply, and the artefacts already ruled out;
   - what would count as an answer, and which action it could lead to (for the `alert` field);
   - for a re-investigation: the previous rounds' outcomes and the validator's open points.
4. **`<data-date>.md`**, the nightly note, short (one screen):
   - the header: data date, detector file, counts (flags new / escalated / cleared);
   - a table of signals: slug, class, status, one line of numbers, reason;
   - tonight's pick and why (or "none" and why);
   - anything that looks wrong with the detectors themselves (a threshold that fires on noise, a missing
     artefact in `KNOWN_BULK`, a crash in the log), as suggestions for the user. Don't edit the detectors.
5. **Weekly digest, Mondays only** (when the run date is a Monday): `weekly/<date>.md` (markdown), shown on the
   agents status page. It covers the last 7 nights:
   - investigations run and their outcomes (confirmed / refuted / disputed claims);
   - the exploration agent's progress: one line per session from `/data/karri/itkpixel-agents/explore/state.json`
     (`log`), and any item finished;
   - candidates ready for the user to promote to the ledger, with their file paths;
   - new artefacts that should be added to `agents/checklist.md` or `KNOWN_BULK`;
   - disputed items and anything that needs the user's decision;
   - detector issues.
   Keep it to what the user should read or decide: at most about 40 lines.

You don't raise `intervene` alerts: those come only from a confirmed investigation. All agent output is shown on the agents status page (`web/agents.html`, built by `agents/make_agents_page.py` and published hourly; not linked from the main site). There is no email.

## Quick-look limits
Use a quick look only to group flags or to rule an artefact in or out, not to answer the question. If a quick look
turns up a likely cause (as the all-zero records did on the first trial), stop there: write it into the TASK as a
claim to test, with the numbers, and leave the confirmation and the size of the effect to the investigation.
- At most about 15 minutes of computing in total, read-only.
- Python from the repo environment, `PYTHONPATH=src`. Use `itkprod.grading.load_quads()` for anything about yield
  (it applies the population and yield rules); read only the columns you need. `load_quads()` alone takes
  about 2.5 minutes, so load it once and reuse the frame.
- Snippets and small tables go in `/data/karri/itkpixel-agents/triage/quicklook/<data-date>/`, never in the repo,
  `/tmp` or a scratch directory.

## Constraints
- **Don't edit the repo**: no changes under the repo at all, including `docs/findings/`, `agents/`, `monitoring/`,
  `src/`, `web/`, `CLAUDE.md`. No `git` commands that change anything, no `make`, no `crontab`, no `condor_*`,
  no publishing, no mail.
- Your shell starts in the repo, so a relative path in a script (`df.to_pickle("frame.pkl")`, `savefig("x.png")`)
  writes into the repo. Save every file (pickles, figures, CSVs, scripts) with an absolute path under your own
  folder. The job wrapper logs new files that appear in the repo.
- The job wrapper starts you only after the daily update and the detectors have finished, so you don't need to
  check for a running grading. If you do check, use `pgrep -f '[g]rade.py'` (a plain `pgrep -f grade.py` matches
  its own shell).
- Memory: keep your Python processes under 8 GB.
- Operators: only through `itkprod.operators` (anonymous IDs). No names or user IDs in any output.
- Time: finish triage within 45 minutes.
- When something fails (missing file, crash in a quick look), say so in the nightly note and carry on with
  what you have; don't stop silently.

## First run: check against known facts
This list is for the original 2026-12-13 detector output (`2026-12-13_pre-tuning.json`, 7 strong, 21 watch flags;
since then the BMBF zero metrology is a known artefact and the detectors leave it out). On that file a good triage
gives roughly:
- **one** BMBF signal covering `failure_mix` Germany_BMBF non-electrical, `yield` Germany_BMBF and `yield`
  batch HPK 2 (18 of its 30 recent modules are at BMBF), driven by the `QUAD_BARE_MODULE_METROLOGY.FECHIPS_X`
  cut: new-candidate, high impact and actionable. The most likely pick;
- **one** "Missing data only" signal across Japan (HR), USA and UK, linked to the Japan and USA `yield` flags and
  batch HPK 9, with `iv-no-test-codes` as the artefact to rule in or out: new-candidate;
- Siegen `etest_drift` + the YARR v1.6.7 rollout as one signal (backlog B3): new-candidate, lower priority until
  a time-matched control exists;
- the two flex bulk days (PUC 2026-11-16, Oklahoma 2026-11-20): known-artefact (batch write-offs);
- Advafab 13 yield: part of the BMBF signal (most of its recent failures are non-electrical BMBF quads failing
  FECHIPS_X), not the known weak France batch (the first trial got this right where this list had it wrong);
- the Japan stuck wave (HPK 54 at INITIAL_WARM): check `project_japan_cern_graveyard` before treating it as a loss;
- Japan non-electrical (strong, wirebond-protection connectivity, HPK 9 / 7, HR): its own new-candidate;
- USA assembly throughput drop: check `project_us_assembly_pace` (known-plan if it matches);
- the CERN bad-pixel improvement and the `yield All` flag: no separate signal (improvement capped at watch; All is
  the sum of Japan and USA).
If your grouping differs, explain why in the nightly note.
