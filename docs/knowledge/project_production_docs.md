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
- Q6 milestones, partly answered: PRR Nov 2024 (Japan, CERN, USA, France; indico 1469410), PRR Mar 2025 (UK,
  Germany, Italy; indico 1523010); Japan started first (company contract); starts then set by production BM
  availability. MPI with BMBF in Mar 2025; triplets (Norway / Italy / Spain) a separate review;
  2027-07-31 / 2027-09-30 = milestones / targets; BM delivery much slower and production start later than planned.
  Open: re-plans (user: later), triplet review date. Claude can't fetch Indico (curl denied).
- Q7 extra stages answered (qc-procedure.md table): QC_CROSSCHECK = pre-production test validation, later ad hoc;
  LONG_TERM_STABILITY_TEST dropped (click-through); FINAL_METROLOGY required for OB; QC_STATUS optional;
  DETECTOR_FINAL unknown (maybe loaded).
- Next:
  Q8 Drive documents: in the user's Drive folder 'ITK Module Production' (id 1pqSQ8XhypL8sF1IUI2UYKjrLikiu-Wu1;
  200+ files: weekly MP Coordination / Working Group slides, production plan copies, 'PRR summaries' subfolder,
  'YieldTaskForceConclusions', QC spec AT2-IP-QA-0011 v3.6 (+ v3.7 draft), 'Module QC Stages and Tests', LHCC May 2026
  slides, AAR / P2UG 2025 slides). Read so far (2026-12-15): Stage-2 PRR report (EDMS 3212051) and the triplet PRR
  conclusions → overview.md Timeline; QC spec QA-0011 Rev 3.5 (file named v3p6) + Rev 3.7 draft,
  yield TF general recommendations, LHCC May 2026 slide → qc-procedure.md / overview.md. PAR never held; no panel
  report for the 2025 round or the triplet PRR; no formal start of full production (user). Restrict Drive searches to the folder (`'<id>' in ancestors`): unrestricted
  fullText searches return the user's personal files.
- Pending: slide 6 of the Oct 2023 OB module proposals (nominal loading plan; Indico URL in logistics.md). Claude's
  download was blocked; the user was asked to save it to /data/karri/itkpixel-docs/OB_ModuleProposals_Oct2023.pdf.
- Open data question: SLAC-bound IS modules are mostly OUTER_SYSTEM_QUAD_MODULE type (which IS layers use them?).

**Why:** the user wants production knowledge compiled for the paper; mostly from the data after a few basic answers.
**How to apply:** continue with Q6 one question at a time; prepare each question with the relevant data first so the
user only confirms / corrects; write answers into the section files with [user, date]; check claims before writing.
Don't duplicate the quantitative flow work of exploration items E5 / C1 / C3 / C8. Related: [[parylene-record-institution]],
[[project_agent_pipeline]].
