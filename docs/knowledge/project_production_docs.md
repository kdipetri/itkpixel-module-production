---
name: project_production_docs
description: docs/production/ reference documentation (started 2026-12-15): Q&A with the user, status and next questions
metadata:
  type: project
---

`docs/production/` (README, overview, components, qc-procedure, logistics, software) is the descriptive reference for
the production paper and the agents, one file per paper section. Started 2026-12-15 with the user's preference:
incorporate what the repo knows, ask the user some basic questions, derive the rest from the data. Facts carry a source
tag ([data] with export date / [user, date] / [doc] / [repo]); open questions sit under `## Gaps` in each file. The
agents page (paper / documentation section, `production_docs()` in `agents/make_agents_page.py`) shows facts per
tag, open gaps and each file.

Q&A status (2026-12-15), going through the questions one at a time:
- Answered and written up: Q1 roles of non-assembly sites; Q2 flows inside France / UK / Italy; Q3 parylene per
  cluster; Q4 loading sites; Q5 bare module allocation.
- Next: Q6 milestones (PRR, production start / end dates, re-plans); Q7 meaning of the extra stages
  (FINAL_METROLOGY, QC_STATUS, QC_CROSSCHECK, RECEPTION, TAB_CUTTING, LONG_TERM_STABILITY_TEST, DETECTOR_FINAL);
  Q8 which Google Drive documents to read (QC spec, production sheet tabs, PRR / cluster slides).
- Pending: slide 6 of the Oct 2023 OB module proposals (nominal loading plan; Indico URL in logistics.md). Claude's
  download was blocked; the user was asked to save it to /data/karri/itkpixel-docs/OB_ModuleProposals_Oct2023.pdf.
- Open data question: SLAC-bound IS modules are mostly OUTER_SYSTEM_QUAD_MODULE type (which IS layers use them?).

**Why:** the user wants production knowledge compiled for the paper; mostly from the data after a few basic answers.
**How to apply:** continue with Q6 one question at a time; prepare each question with the relevant data first so the
user only confirms / corrects; write answers into the section files with [user, date]; check claims before writing.
Don't duplicate the quantitative flow work of exploration items E5 / C1 / C3 / C8. Related: [[parylene-record-institution]],
[[project_agent_pipeline]].
