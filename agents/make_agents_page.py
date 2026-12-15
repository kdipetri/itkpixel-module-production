#!/usr/bin/env python3
"""Build web/agents.html: the status page of the nightly analysis agents (not linked from index.html, noindex).

One page per section, chosen with the tiles kept at the top (URL hash = section id; without JS all show).
Reads only the agents' output under /data/karri/itkpixel-agents/ and the repo's findings / backlog files:
  - agent jobs: state of the newest triage / explore HTCondor job (job logs);
  - detectors: the newest detector run, strong flags shown, watch flags folded;
  - triage: the nightly note and the signals (triage state.json);
  - investigations: one per <date>-<slug>/ folder with a TASK.md (rounds, verdicts, RESULT.md);
  - exploration: the backlog item in progress, session log, validated pieces, paper drafts;
  - paper / documentation status: findings per paper section, backlog status, drafts, proposed knowledge;
  - the latest weekly digest.
One self-contained file (markdown rendered inline), published on its own by agents/publish_agents.sh.

  PYTHONPATH=src python3 agents/make_agents_page.py [--out web/agents.html]
"""
from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import re
from pathlib import Path

import markdown

from itkprod.paths import ROOT

AGENTS = Path("/data/karri/itkpixel-agents")
DETECTORS = AGENTS / "detectors"
TRIAGE = AGENTS / "triage"
EXPLORE = AGENTS / "explore"
CONDOR_LOGS = Path("/home/karri/condor_logs/agents")
FINDINGS = ROOT / "docs" / "findings"
BACKLOG = ROOT / "docs" / "research_questions.md"
PAPER_SECTIONS = ["overview", "yield", "failure-modes", "logistics", "qc-procedure", "software", "components"]
INV_DIR_RE = re.compile(r"^\d{4}-\d{2}-\d{2}-.+")


# ── helpers ──────────────────────────────────────────────────────────────────
def esc(x) -> str:
    return html.escape("" if x is None else str(x))


def md(text: str) -> str:
    h = markdown.markdown(text or "", extensions=["tables", "fenced_code", "sane_lists"])
    return re.sub(r"<(/?)h[1-3]>", r"<\1h4>", h)     # embedded notes' headings stay below the page's sections


def read(p: Path) -> str:
    try:
        return p.read_text(errors="replace")
    except OSError:
        return ""


def load_json(p: Path) -> dict:
    try:
        return json.loads(p.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def frontmatter(text: str) -> tuple[dict, str]:
    """Simple 'key: value' YAML frontmatter -> (dict, body)."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    fm = {}
    for line in text[3:end].splitlines():
        m = re.match(r"^([A-Za-z_]+):\s*(.*?)\s*(#.*)?$", line)
        if m:
            fm[m.group(1)] = m.group(2).strip().strip('"')
    return fm, text[end + 4:].lstrip("\n")


def mtime(p: Path) -> str:
    try:
        return dt.datetime.fromtimestamp(p.stat().st_mtime).strftime("%Y-%m-%d %H:%M")
    except OSError:
        return "–"


def newest(paths) -> Path | None:
    paths = [p for p in paths if p.exists()]
    return max(paths, key=lambda p: p.stat().st_mtime) if paths else None


def badge(text: str) -> str:
    t = (text or "").lower()
    t = re.sub(r"^\d+\s+", "", t)          # "2 strong" -> "strong"
    t = re.sub(r"\s*\(.*\)$", "", t)        # "changes-needed (r1)" -> "changes-needed"
    cls = ("good" if t in ("confirmed", "all-confirmed", "validated", "done", "ok", "promoted", "known-artefact",
                           "known-plan", "known-finding", "dismissed", "answered")
           else "bad" if t in ("refuted", "failed", "held", "disputed", "strong", "intervene", "blocked")
           else "warn" if t in ("watch", "changes-needed", "qualified", "investigating", "in progress", "pending",
                                "open", "new-candidate", "validating", "running", "queued")
           else "")
    return f'<span class="b {cls}">{esc(text or "–")}</span>'


def details(summary: str, body_html: str, open_=False) -> str:
    return (f'<details{" open" if open_ else ""}><summary>{summary}</summary>'
            f'<div class="md">{body_html}</div></details>')


def table(head: list[str], rows: list[list[str]], cols: list[str] | None = None) -> str:
    """cols: optional CSS class per column (e.g. 'nw' = no wrap, 'sm' = small / muted, 'wide' = takes the slack)."""
    if not rows:
        return '<p class="muted">none</p>'
    cols = cols or [""] * len(head)
    c = lambda i: f' class="{cols[i]}"' if i < len(cols) and cols[i] else ""
    h = "".join(f"<th{c(i)}>{esc(x)}</th>" for i, x in enumerate(head))
    b = "".join("<tr>" + "".join(f"<td{c(i)}>{x}</td>" for i, x in enumerate(r)) + "</tr>" for r in rows)
    return f'<div class="tw"><table><thead><tr>{h}</tr></thead><tbody>{b}</tbody></table></div>'


def job_status(kind: str) -> list[str]:
    """State of the newest <kind> HTCondor job, from its job log (submit/execute/terminate events), exit code and
    stderr. A job that terminated with a non-zero exit code, or wrote anything to stderr, counts as failed."""
    log = newest(CONDOR_LOGS.glob(f"{kind}_*.log"))
    if not log:
        return [esc(kind), "–", badge("not run yet"), "–", ""]
    cluster = log.stem.split("_", 1)[1]
    ev, out, err = read(log), read(log.with_suffix(".out")), read(log.with_suffix(".err")).strip()
    lines = [l for l in out.splitlines() if l.startswith("[")]
    detail = lines[-1] if lines else ""
    rc = re.search(r"Normal termination \(return value (\d+)\)", ev)
    if re.search(r"^009 ", ev, re.M):
        state = "failed"; detail = "job aborted (removed from the queue)"
    elif rc or "Abnormal termination" in ev:
        code = int(rc.group(1)) if rc else None
        state = "ok" if code == 0 and not err else "failed"
        if state == "failed":
            first_err = err.splitlines()[0] if err else ""
            detail = f"exit {code if code is not None else 'abnormal (signal)'}" + (f"; stderr: {first_err}" if first_err else "")
    elif re.search(r"^012 ", ev, re.M) and not re.search(r"^013 ", ev, re.M):
        state = "held"; detail = "job held: check the hold reason"
    elif re.search(r"^001 ", ev, re.M):
        state = "running"
    else:
        state = "queued"
    return [esc(kind), esc(cluster), badge(state), esc(mtime(log)), esc(detail[:240])]


# ── short summaries (question / answer) ──────────────────────────────────────
def md_section(text: str, name: str) -> str:
    """Body of the '## <name>' section of a markdown text ('' if absent)."""
    m = re.search(rf"^#{{2,3}}\s+{name}\b[^\n]*\n(.*?)(?=^#{{1,3}}\s|\Z)", text or "", re.S | re.M)
    return m.group(1).strip() if m else ""


def summary_fields(text: str) -> dict:
    """'## Summary' block with 'Question:' / 'Answer…:' lines (bold or not) -> {'question': .., 'answer': ..}."""
    out, key = {}, None
    for line in md_section(text, "Summary").splitlines():
        m = re.match(r"^\s*[-*]?\s*\**\s*(Question|Answer)[^:*]*:?\**:?\s*(.*)$", line, re.I)
        if m:
            key = m.group(1).lower()
            out[key] = m.group(2).strip()
        elif key and line.strip():
            out[key] += "\n" + line.rstrip()
    return {k: v.strip() for k, v in out.items() if v.strip()}


def shorten(text: str, n: int = 320) -> str:
    text = re.sub(r"\s+", " ", text or "").strip()
    return text if len(text) <= n else text[:n].rsplit(" ", 1)[0] + " …"


def first_paragraph(text: str) -> str:
    """First plain paragraph of a markdown body (skips headings and frontmatter)."""
    _, body = frontmatter(text or "")
    for para in re.split(r"\n\s*\n", body):
        para = para.strip()
        if para and not para.startswith("#"):
            return para
    return ""


def claim_leads(claims_text: str, n: int = 6) -> list[str]:
    """One line per numbered claim of a CLAIMS.md: its bold lead (kept whole, shown plain) plus the start of the text after it."""
    sec = md_section(claims_text, "Claims") or claims_text
    out = []
    for c in re.findall(r"^\s*\d+\.\s+(.+?)(?=^\s*\d+\.\s|^\s*[-*]\s|^\s*$|^#|\Z)", sec, re.S | re.M)[:n]:
        c = re.sub(r"\s+", " ", c).strip()
        m = re.match(r"\*\*(.+?)\*\*\s*(.*)$", c)
        if m:
            lead, rest = m.group(1).strip(), m.group(2)
            out.append(lead + (" " + shorten(rest, max(60, 200 - len(lead))) if rest else ""))
        else:
            out.append(shorten(c.replace("**", ""), 220))
    return out


def done_points(session_text: str, n: int = 4) -> list[str]:
    """Top-level bullets of a SESSION.md '## Done' section, shortened; a bullet ending in ':' takes its first
    sub-bullet."""
    out = []
    for p in re.findall(r"^[-*]\s+(.+?)(?=^[-*]\s|\Z)", md_section(session_text, "Done"), re.S | re.M)[:n]:
        head, *subs = re.split(r"\n\s+[-*]\s+", p)
        head = re.sub(r"\s+", " ", head).strip()
        if head.endswith(":") and subs:
            head += " " + re.sub(r"\s+", " ", subs[0]).strip()
        out.append(shorten(head, 260))
    return out


def bullets(items: list[str]) -> str:
    return "<ul>" + "".join(f"<li>{md(i)[3:-4] if md(i).startswith('<p>') else md(i)}</li>" for i in items) + "</ul>"


def card(anchor: str, head: str, question: str, answer_html: str, detail_summary: str, detail_html: str,
         answer_label: str = "Answer") -> str:
    q = md(question) if question else '<p class="muted">–</p>'
    return (f'<div class="card" id="{esc(anchor)}"><div class="ch">{head}</div>'
            f'<div class="qa"><div class="lbl">Question</div><div class="md q">{q}</div>'
            f'<div class="lbl">{esc(answer_label)}</div><div class="md a">{answer_html}</div></div>'
            + details(detail_summary, detail_html) + "</div>")


# ── sections ─────────────────────────────────────────────────────────────────
def jobs_section() -> str:
    jobs = [job_status(kind) for kind in ("triage", "explore")]
    return ("<p class='lead'>Newest nightly HTCondor job of each kind (<code>agents/condor/</code>).</p>"
            + table(["job", "cluster", "state", "last update", "last log line / error"], jobs,
                    ["nw", "nw mono", "nw", "nw sm", "wide mono sm"]))


def detectors_section() -> str:
    out = []
    det = newest(p for p in DETECTORS.glob("????-??-??.json"))
    if det:
        d = load_json(det)
        m, ch = d.get("meta", {}), d.get("changes", {})
        n = lambda k: len(ch.get(k, []) or [])
        out.append(f"<p class='lead'>Data {esc(m.get('data_date'))}, run "
                   f"{esc(str(m.get('run_at', '')).replace('T', ' '))}: "
                   f"{badge(str(m.get('n_strong', 0)) + ' strong')} {badge(str(m.get('n_watch', 0)) + ' watch')} "
                   f"<span class='muted'>· vs previous run ({esc(ch.get('previous') or 'none')}): {n('new')} new, "
                   f"{n('escalated')} escalated, {n('cleared')} cleared</span></p>")
        head = ["flag", "metric", "group", "window", "note"]
        dcols = ["nw", "nw mono", "grp", "nw sm", "wide"]
        row = lambda r: [badge(r["flag"]), esc(r["metric"]), esc(r["group"]), esc(r["window"]),
                         esc(r.get("note", ""))]
        recs = d.get("records", [])
        strong = [row(r) for r in recs if r.get("flag") == "strong"]
        watch = [row(r) for r in recs if r.get("flag") == "watch"]
        # strong flags shown by default; watch flags behind a toggle
        out.append(table(head, strong, dcols) if strong else '<p class="muted">No strong flags.</p>')
        if watch:
            out.append(details(f"Watch flags <span class='count'>{len(watch)}</span>", table(head, watch, dcols)))
    else:
        out.append('<p class="muted">No detector run yet.</p>')
    return "\n".join(out)


def triage_section() -> str:
    out = []
    note = newest(TRIAGE.glob("????-??-??.md"))
    if note:
        out.append(details(f"Nightly note, data {note.stem}", md(read(note))))
    out.append("<h3>Signals</h3>" + signals())
    return "\n".join(out)


def signals() -> str:
    st = load_json(TRIAGE / "state.json")
    sig = st.get("signals", {})
    if not sig:
        return '<p class="muted">No triage state yet.</p>'
    order = {"investigating": 0, "open": 1, "investigated": 2, "disputed": 3, "promoted": 4, "dismissed": 5}
    rows = []
    for slug, s in sorted(sig.items(), key=lambda kv: (order.get(kv[1].get("status"), 9), kv[0])):
        nums = s.get("numbers", {})
        latest = nums[max(nums)] if nums else ""
        rows.append([f"<code>{esc(slug)}</code><br><span class='muted'>{esc(s.get('title', ''))}</span>",
                     badge(s.get("class")), badge(s.get("status")), esc(latest), esc(s.get("reason", "")),
                     esc(s.get("first_seen", "")) + " → " + esc(s.get("last_seen", "")) + f" ({esc(s.get('times_seen', ''))}×)"])
    return (f"<p class='lead'>Last triage: data {esc(st.get('last_data_date'))}, run {esc(st.get('last_run'))}. "
            "Candidates are <b>unvalidated</b> until an investigation confirms them.</p>"
            + table(["signal", "class", "status", "latest numbers", "reason", "seen"], rows,
                    ["sig", "nw", "nw", "", "wide", "nw sm"]))


def investigations() -> tuple[str, list[dict]]:
    """One card per investigation: short question / answer, the full files behind a toggle."""
    dirs = sorted((d for d in AGENTS.iterdir() if d.is_dir() and INV_DIR_RE.match(d.name) and (d / "TASK.md").exists()),
                  reverse=True) if AGENTS.exists() else []
    cards, results = [], []
    for d in dirs:
        rounds = sorted(d.glob("round*/VALIDATION.md"), key=lambda f: int(f.parent.name[5:] or 0))
        verdicts = [f"r{frontmatter(read(v))[0].get('round', v.parent.name[5:])}: "
                    f"{frontmatter(read(v))[0].get('verdict', '?')}" for v in rounds]
        claims = sorted(d.glob("round*/CLAIMS.md"), key=lambda f: int(f.parent.name[5:] or 0))
        last_claims = read(claims[-1]) if claims else ""
        task, res_text = read(d / "TASK.md"), read(d / "RESULT.md")
        fm, body = frontmatter(res_text)
        status = fm.get("status") or ("in progress" if not res_text else "?")
        alert = fm.get("alert", "")
        s_res, s_cl = summary_fields(body), summary_fields(last_claims)
        question = (s_res.get("question") or s_cl.get("question") or md_section(task, "Question")
                    or md_section(last_claims, "Question"))
        label = "Answer"
        if s_res.get("answer"):
            answer = md(s_res["answer"])
        elif res_text:
            answer = md(shorten(first_paragraph(body), 600))
        elif claims:
            rnd = claims[-1].parent.name[5:]
            label = f"Provisional answer (round {rnd} claims, unvalidated)"
            answer = (md(s_cl["answer"]) if s_cl.get("answer") else bullets(claim_leads(last_claims)))
            if verdicts:
                answer += f"<p class='muted'>Validation: {esc('; '.join(verdicts))}</p>"
        else:
            label, answer = "Answer", "<p class='muted'>No claims yet: round 1 running.</p>"
        head = (f"<b>{esc(d.name)}</b> {badge(status)}" + (f" {badge(alert)}" if alert else "")
                + f" <span class='muted'>{len(claims)} round{'s' * (len(claims) != 1)}"
                + (f" · {esc('; '.join(verdicts))}" if verdicts and res_text else "") + "</span>")
        if res_text:
            detail, dsum = md(res_text), "Details: RESULT.md"
        else:
            detail = "<h4>Task</h4>" + md(task)
            dsum = "Details: task"
            if claims:
                detail += f"<h4>Round {claims[-1].parent.name[5:]} claims</h4>" + md(last_claims)
                dsum += ", latest claims"
            if rounds:
                detail += f"<h4>Round {rounds[-1].parent.name[5:]} validation</h4>" + md(frontmatter(read(rounds[-1]))[1])
                dsum += ", latest validation"
        cards.append(card(d.name, head, shorten(question, 400), answer, dsum, detail, label))
        results.append({"dir": d, "fm": fm, "body": body})
    if not cards:
        return '<p class="muted">No investigations yet.</p>', results
    return "\n".join(cards), results


def exploration() -> tuple[str, list[dict]]:
    """One card per backlog item: short question / answer so far, the session, pieces and plan behind a toggle."""
    st = load_json(EXPLORE / "state.json")
    if not st:
        return '<p class="muted">No exploration sessions yet.</p>', []
    items = st.get("items", {})
    order = sorted(items, key=lambda k: (k != st.get("current"), k))
    cards, drafts = [], []
    for item in order:
        s_ = items[item]
        d = EXPLORE / s_.get("dir", item)
        sess, plan = read(d / "SESSION.md"), read(d / "PLAN.md")
        pieces = s_.get("pieces", {})
        piece_html = " ".join(f"{esc(p)} {badge(piece_state(d, p, v))}" for p, v in pieces.items())
        sm = summary_fields(sess)
        question = sm.get("question") or first_paragraph(plan)
        label = "Answer so far"
        parts = []
        if sm.get("answer"):
            parts.append(md(sm["answer"]))
        else:
            label = "Answer so far (from the last session, unvalidated unless a piece is validated)"
            for res in sorted(d.glob("pieces/*/RESULT.md")):
                a = summary_fields(frontmatter(read(res))[1]).get("answer")
                parts.append(f"<p><b>Piece {esc(res.parent.name)}</b> (validated): {md(shorten(a or first_paragraph(frontmatter(read(res))[1]), 400))[3:-4]}</p>")
            pts = done_points(sess)
            if pts:
                parts.append(bullets(pts))
        if not parts:
            parts.append("<p class='muted'>Nothing yet.</p>")
        status_line = re.search(r"^status:\s*(.+)$", sess, re.M)
        head = (f"<b>{esc(item)}</b> <span class='muted'>{esc(s_.get('dir', ''))}</span> {badge(s_.get('status'))}"
                + (" <span class='b'>current</span>" if item == st.get("current") else "")
                + f" <span class='muted'>session {esc(s_.get('sessions', ''))}"
                + (f" · started {esc(s_.get('started'))}" if s_.get("started") else "") + "</span>"
                + (f"<br><span class='muted'>pieces:</span> {piece_html}" if piece_html else "")
                + (f" <span class='muted'>· {esc(status_line.group(1))}</span>" if status_line else "")
                + (f"<br><span class='muted'>{esc(s_.get('reason'))}</span>" if s_.get("reason") else ""))
        detail = ""
        if sess:
            detail += "<h4>Last session</h4>" + md(sess)
        for res in sorted(d.glob("pieces/*/RESULT.md")):
            detail += f"<h4 id='{esc(piece_anchor(res.parent))}'>Piece {esc(res.parent.name)}</h4>" + md(read(res))
        if plan:
            detail += "<h4>Plan</h4>" + md(plan)
        cards.append(card(f"explore-{item}", head, shorten(question, 400), "".join(parts),
                          "Details: last session, validated pieces, plan", detail or "<p class='muted'>none</p>",
                          label))
        if (d / "paper_draft.md").exists():
            drafts.append({"item": item, "path": d / "paper_draft.md"})
    log = st.get("log", [])[-15:][::-1]
    cards.append(details("Session log (last 15)", table(["date", "item", "status", "summary"],
                         [[esc(l.get("date")), esc(l.get("item")), badge(l.get("status")), esc(l.get("summary"))]
                          for l in log], ["nw sm", "nw mono", "nw", "wide"])))
    return "\n".join(cards), drafts


def overview(results: list[dict], n_waiting: int, urgent: list[dict]) -> str:
    """One tile per page, kept at the top; clicking a tile shows that page."""
    tiles = []

    def tile(page, label, value, sub="", cls=""):
        tiles.append(f'<a class="tile {cls}" href="#{page}" data-page="{page}"><div class="tl">{esc(label)}</div>'
                     f'<div class="tv">{value}</div><div class="ts">{sub}</div></a>')

    if urgent:
        tile("intervene", "Needs action", f"{len(urgent)} <small>confirmed</small>", "alert: intervene", "bad")
    jobs = [job_status(k) for k in ("triage", "explore")]
    tile("jobs", "Agent jobs", " ".join(f"<small>{j[0]}</small> {j[2]}" for j in jobs),
         " · ".join(f"{j[0]} {j[3]}" for j in jobs),
         "bad" if any("failed" in j[2] or "held" in j[2] for j in jobs) else "")
    det = newest(p for p in DETECTORS.glob("????-??-??.json"))
    if det:
        m = load_json(det).get("meta", {})
        ns, nw = m.get("n_strong", 0), m.get("n_watch", 0)
        tile("detectors", "Detectors", f"{ns} <small>strong</small> · {nw} <small>watch</small>",
             f"data {esc(m.get('data_date'))}", "bad" if ns else "")
    else:
        tile("detectors", "Detectors", "–", "no run yet")
    st = load_json(TRIAGE / "state.json")
    sig = st.get("signals", {})
    if sig:
        sts = [x.get("status") for x in sig.values()]
        n_open = sum(x in ("open", "investigating") for x in sts)
        tile("triage", "Triage", f"{n_open} <small>open signals</small>",
             f"data {esc(st.get('last_data_date'))} · {len(sig)} tracked, {sum(x == 'dismissed' for x in sts)} dismissed")
    else:
        tile("triage", "Triage", "–", "no triage yet")
    if results:
        r = results[0]
        status = r["fm"].get("status") or "in progress"
        n_r = len(list(r["dir"].glob("round*/VALIDATION.md")))
        tile("investigations", "Investigations", esc(r["dir"].name[11:]),
             f"{badge(status)} {n_r} validation round{'s' * (n_r != 1)} · {len(results)} total")
    else:
        tile("investigations", "Investigations", "–", "none yet")
    est = load_json(EXPLORE / "state.json")
    if est.get("current"):
        item = est["items"].get(est["current"], {})
        idir = EXPLORE / item.get("dir", est["current"])
        pieces = " ".join(f"{esc(p)} {badge(piece_state(idir, p, v))}" for p, v in item.get("pieces", {}).items())
        tile("exploration", "Exploration", esc(item.get("dir", est["current"])),
             f"session {esc(item.get('sessions', ''))} · {pieces}")
    else:
        tile("exploration", "Exploration", "–", "no session yet")
    n_conf = sum(frontmatter(read(f))[0].get("status") == "confirmed" for f in FINDINGS.glob("F*.md"))
    tile("documentation", "Documentation", f"{n_conf} <small>confirmed findings</small>",
         f"{n_waiting} proposal{'s' * (n_waiting != 1)} waiting for review")
    w = newest(TRIAGE.glob("weekly/*.md"))
    tile("weekly", "Weekly digest", esc(w.stem) if w else "–", f"built {esc(mtime(w))}" if w else "none yet")
    return f'<div class="tiles">{"".join(tiles)}</div>'


def piece_state(item_dir: Path, piece: str, state_value: str) -> str:
    """A piece's status: the newest validator verdict if it is newer than state.json's value, else that value."""
    v = sorted(item_dir.glob(f"pieces/{piece}/round*/VALIDATION.md"), key=lambda f: int(f.parent.name[5:] or 0))
    verdict = frontmatter(read(v[-1]))[0].get("verdict") if v else None
    return f"{verdict} (r{v[-1].parent.name[5:]})" if verdict and state_value in ("validating", "", None) else state_value


def piece_anchor(piece_dir: Path) -> str:
    """Anchor of an exploration piece block: piece-<item>-<piece>."""
    return f"piece-{piece_dir.parent.parent.name}-{piece_dir.name}"


def study_note(fm: dict) -> Path | None:
    """The study note a finding points to: NOTE.md next to its study script, if there is one."""
    study = fm.get("study", "")
    if not study:
        return None
    p = ROOT / study
    note = (p if p.is_dir() else p.parent) / "NOTE.md"
    return note if note.exists() else None


def paper_findings(findings: list[dict]) -> str:
    """Confirmed findings grouped by paper section: id, title and dates, then two toggles that open the study note
    and the ledger entry (the finding) underneath."""
    if not findings:
        return '<h3 id="paper-findings">Findings for the paper</h3><p class="muted">No confirmed findings yet.</p>'
    out = ["<h3 id='paper-findings'>Findings for the paper <span class='muted'>(confirmed, from "
           "<code>docs/findings/</code>)</span></h3>"]
    for sec in PAPER_SECTIONS + ["none / unset"]:
        fs = [x for x in findings if (x.get("paper", "") == sec if sec != "none / unset"
                                      else x.get("paper", "") not in PAPER_SECTIONS)]
        if not fs:
            continue
        out.append(f"<h4>{esc(sec)}</h4>")
        for x in fs:
            a = esc(x["anchor"])
            meta = " · ".join(f"{k} {esc(x[k])}" for k in ("opened", "updated", "data", "rounds") if x.get(k))
            alert = f" {badge(x['alert'])}" if x.get("alert") not in (None, "", "none") else ""
            note = study_note(x)
            links, panels = [], []
            if note:
                links.append(f"<button class='tg' data-t='{a}-note'>Study note</button>")
                panels.append(f"<div class='pn md' id='{a}-note'><p class='muted'><code>"
                              f"{esc(note.relative_to(ROOT))}</code></p>{md(read(note))}</div>")
            else:
                links.append("<span class='muted sm'>no study note</span>")
            links.append(f"<button class='tg' data-t='{a}-ledger'>Finding</button>")
            panels.append(f"<div class='pn md' id='{a}-ledger'><p class='muted'><code>docs/findings/"
                          f"{esc(x['file'])}</code></p>{md(x['body'])}</div>")
            out.append(f"<div class='finding' id='{a}'><div><b>{esc(x.get('id', ''))}: {esc(x.get('title', ''))}</b>"
                       f"{alert}</div><div class='muted sm'>{meta}</div>"
                       f"<div class='tgs'>{''.join(links)}</div>{''.join(panels)}</div>")
    return "\n".join(out)


def paper_status(results: list[dict], drafts: list[dict]) -> tuple[str, int]:
    # confirmed findings in the repo ledger, by paper section
    findings = []
    for f in sorted(FINDINGS.glob("F*.md")):
        fm, body = frontmatter(read(f))
        findings.append(fm | {"file": f.name, "body": body, "anchor": f.stem})
    # candidates from investigations and exploration pieces, waiting for the user
    cands = [r for r in results if r["fm"]]
    for res in EXPLORE.glob("*/pieces/*/RESULT.md"):
        fm, body = frontmatter(read(res))
        if fm:
            cands.append({"dir": res.parent, "fm": fm, "body": body, "anchor": piece_anchor(res.parent)})
    rows = []
    for sec in PAPER_SECTIONS + ["none / unset"]:
        match = (lambda p: p == sec) if sec != "none / unset" else (lambda p: p not in PAPER_SECTIONS)
        fs = [x for x in findings if match(x.get("paper", "")) and x.get("status") == "confirmed"]
        cs = [c for c in cands if match(c["fm"].get("paper", "")) and c["fm"].get("status") == "confirmed"]
        if sec == "none / unset" and not fs and not cs:
            continue
        rows.append([esc(sec), str(len(fs)),
                     ", ".join(f"<a href='#{esc(x['anchor'])}'>{esc(x.get('id', x['file']))}</a>" for x in fs) or "–",
                     str(len(cs)),
                     ", ".join(f"<a href='#{esc(c.get('anchor', c['dir'].name))}'>{esc(c['dir'].name)}</a>"
                               for c in cs) or "–"])
    out = ["<p class='lead'>Confirmed findings are in the repo ledger (<code>docs/findings/</code>); validated candidates wait "
           "for the user to promote them.</p>",
           table(["paper section", "findings", "ids", "validated candidates", "candidates"], rows)]
    out.append(paper_findings([x for x in findings if x.get("status") == "confirmed"]))

    # backlog status per group (A-E) from docs/research_questions.md
    txt = read(BACKLOG)
    groups, cur = {}, None
    for line in txt.splitlines():
        m = re.match(r"^## ([A-E])\. (.+)", line)
        if m:
            cur = f"{m.group(1)}. {m.group(2)}"
            groups[cur] = {}
            continue
        m = re.match(r"^\|\s*([A-E]\d+\w*)\s*\|.*\|\s*([a-z ]+?)\s*\|\s*$", line)
        if cur and m:
            groups[cur][m.group(2)] = groups[cur].get(m.group(2), 0) + 1
    if groups:
        stats = sorted({s for g in groups.values() for s in g})
        out.append("<h3>Research backlog <span class='muted'>(<code>docs/research_questions.md</code>)</span></h3>"
                   + table(["group", *stats], [[esc(g), *[str(c.get(s, 0)) for s in stats]] for g, c in groups.items()]))

    # paper drafts from finished exploration items
    if drafts:
        out.append("<h3>Paper drafts <span class='muted'>(validated claims only)</span></h3>"
                   + "".join(details(f"{esc(d['item'])} draft ({mtime(d['path'])})", md(read(d["path"])))
                             for d in drafts))
    else:
        out.append('<p class="muted">No paper drafts yet.</p>')

    # documentation: proposed knowledge / checklist additions and proposed studies, waiting for review
    prop = []
    for c in cands:
        m = re.search(r"## Proposed knowledge\s*\n(.+?)(\n## |\Z)", c["body"], re.S)
        if m:
            prop.append(f"<h4>{esc(c['dir'].name)}</h4>" + md(m.group(1)))
    studies = sorted(set(AGENTS.glob("????-??-??-*/study/README.md")) | set(EXPLORE.glob("*/study/README.md")))
    doc = "".join(prop)
    if studies:
        doc += "<h4>Proposed studies</h4><ul>" + "".join(f"<li><code>{esc(s.parent)}</code></li>" for s in studies) + "</ul>"
    out.append(details(f"Documentation waiting for review ({len(prop)} knowledge proposals, {len(studies)} studies)",
                       doc or '<p class="muted">none</p>'))
    return "\n".join(out), len(prop) + len(studies)


def weekly() -> str:
    w = newest(TRIAGE.glob("weekly/*.md"))
    return details(f"Weekly digest {w.stem}", md(read(w)), open_=False) if w else '<p class="muted">No weekly digest yet.</p>'


CSS = """
:root{--bg:#f4f5f8;--card:#fff;--ink:#1c2230;--ink2:#4a5263;--muted:#7b8496;--line:#e4e7ed;--line2:#eff1f5;
--head:#162033;--accent:#2f6fde;--accent-soft:#e8f0fd;--code:#f1f3f7;--zebra:#fafbfc;
--good:#1f7a3d;--good-bg:#dcf2e3;--warn:#80600a;--warn-bg:#fcf0cc;--bad:#a12b2b;--bad-bg:#fadcdc}
@media (prefers-color-scheme:dark){:root{--bg:#11151c;--card:#1a1f29;--ink:#e3e7ee;--ink2:#b9c0cc;--muted:#8a93a3;
--line:#2c3340;--line2:#242a35;--head:#0b0f15;--accent:#7aa7ff;--accent-soft:#1f2b40;--code:#242b37;--zebra:#1d232e;
--good:#7fd69a;--good-bg:#173323;--warn:#e9c766;--warn-bg:#3a3114;--bad:#ff9a9a;--bad-bg:#3d1c1c}}
*{box-sizing:border-box}
html{scroll-behavior:smooth}
body{font:14px/1.5 -apple-system,BlinkMacSystemFont,"Segoe UI",Inter,Helvetica,Arial,sans-serif;margin:0;
background:var(--bg);color:var(--ink);-webkit-font-smoothing:antialiased}
a{color:var(--accent);text-decoration:none}a:hover{text-decoration:underline}
.top{position:sticky;top:0;z-index:10;background:var(--bg);border-bottom:1px solid var(--line);
box-shadow:0 2px 8px rgba(16,24,40,.06)}
.tin{max-width:1320px;margin:0 auto;padding:12px 28px}
main{max-width:1320px;margin:0 auto;padding:18px 28px 60px}
[id]{scroll-margin-top:140px}
html.js main>section{display:none}html.js main>section.on{display:block}
section{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 22px 14px;margin:0 0 18px;
box-shadow:0 1px 2px rgba(16,24,40,.04)}
h2{font-size:18px;font-weight:650;margin:0 0 12px;padding-bottom:8px;border-bottom:1px solid var(--line2);
display:flex;align-items:baseline;gap:12px}
h2 .built{margin-left:auto;font-size:12px;font-weight:400;color:var(--muted)}
h3{font-size:14.5px;font-weight:650;margin:18px 0 6px}h4{font-size:14px;margin:14px 0 4px}
p{margin:6px 0}.lead{color:var(--ink2)}.muted{color:var(--muted);font-weight:400}
small{font-size:.72em;font-weight:500;color:var(--muted)}
/* overview tiles */
.tiles{display:grid;grid-template-columns:repeat(auto-fit,minmax(160px,1fr));gap:10px}
@media (max-width:900px){.tiles{grid-auto-flow:column;grid-auto-columns:minmax(170px,1fr);grid-template-columns:none;
overflow-x:auto;padding-bottom:4px}}
.tile{display:block;background:var(--card);border:1px solid var(--line);border-left:4px solid var(--accent);
border-radius:10px;padding:8px 12px;color:var(--ink);box-shadow:0 1px 2px rgba(16,24,40,.04);transition:background .1s}
.tile:hover{text-decoration:none;border-color:var(--accent)}
.tile.bad{border-left-color:var(--bad)}
.tile.active{background:var(--accent-soft);border-color:var(--accent);box-shadow:0 0 0 1px var(--accent)}
.tl{font-size:11.5px;text-transform:uppercase;letter-spacing:.5px;color:var(--muted);font-weight:600}
.tv{font-size:17px;font-weight:650;margin:2px 0 1px;overflow-wrap:anywhere}
.ts{font-size:12px;color:var(--ink2)}
/* question / answer cards */
.card{border:1px solid var(--line);border-radius:10px;padding:12px 16px 6px;margin:0 0 14px;background:var(--card)}
.card .ch{font-size:14px;line-height:1.7}
.qa{display:grid;grid-template-columns:auto 1fr;column-gap:14px;row-gap:2px;margin:8px 0 4px}
.qa .lbl{font-size:11px;text-transform:uppercase;letter-spacing:.5px;color:var(--muted);font-weight:600;padding-top:3px;
max-width:130px}
.qa .md{padding:0;font-size:13.5px}.qa .md p{margin:2px 0}.qa .md ul{margin:2px 0}
.card details{margin:6px 0 8px}
.finding{padding:8px 0 4px;border-bottom:1px solid var(--line2)}.finding .sm{font-size:12px}
.tgs{display:flex;gap:8px;align-items:center;margin:6px 0 4px}
.tg{font:inherit;font-size:12.5px;font-weight:600;color:var(--accent);background:var(--accent-soft);border:1px solid transparent;
border-radius:6px;padding:2px 10px;cursor:pointer}
.tg::before{content:"▸ "}.tg.on::before{content:"▾ "}.tg.on{border-color:var(--accent)}
.pn{border:1px solid var(--line);border-radius:8px;margin:6px 0 8px;padding:6px 16px 10px}
html.js .pn{display:none}html.js .pn.on{display:block}
/* tables */
.tw{overflow-x:auto;margin:8px 0}
table{border-collapse:collapse;width:100%;font-size:13px}
th,td{border-bottom:1px solid var(--line2);padding:7px 9px;text-align:left;vertical-align:top}
th{font-size:11.5px;text-transform:uppercase;letter-spacing:.4px;color:var(--muted);font-weight:600;
border-bottom:1px solid var(--line);background:transparent}
tbody tr:nth-child(even){background:var(--zebra)}tbody tr:hover{background:var(--accent-soft)}
td.nw,th.nw{white-space:nowrap}td.sm{font-size:12px;color:var(--ink2)}
td.mono{font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace;font-size:12px}
td.wide{min-width:320px;color:var(--ink2)}td.grp{min-width:140px}td.sig{min-width:220px}
/* badges */
.b{display:inline-block;padding:1px 8px;border-radius:999px;font-size:11.5px;font-weight:600;line-height:18px;
background:var(--line2);color:var(--ink2);white-space:nowrap;vertical-align:1px}
.b.good{background:var(--good-bg);color:var(--good)}.b.warn{background:var(--warn-bg);color:var(--warn)}
.b.bad{background:var(--bad-bg);color:var(--bad)}
.count{display:inline-block;min-width:20px;padding:0 6px;border-radius:999px;background:var(--line2);font-size:11.5px;
text-align:center;margin-left:4px;color:var(--ink2)}
/* collapsibles */
details{margin:8px 0;border:1px solid var(--line);border-radius:8px;background:var(--card)}
details>summary{cursor:pointer;font-weight:600;font-size:13.5px;padding:8px 12px;list-style:none;display:flex;
align-items:center;gap:6px;flex-wrap:wrap}
details>summary::-webkit-details-marker{display:none}
details>summary::before{content:"";width:7px;height:7px;border-right:2px solid var(--muted);
border-bottom:2px solid var(--muted);transform:rotate(-45deg);margin-right:6px;transition:transform .15s;flex:none}
details[open]>summary::before{transform:rotate(45deg)}
details>summary:hover{background:var(--zebra);border-radius:8px}
details[open]>summary{border-bottom:1px solid var(--line2)}
/* markdown */
.md{font-size:13.5px;line-height:1.6;padding:6px 16px 10px;max-width:none}
.md>*{max-width:110ch}.md .tw,.md table,.md details{max-width:none}
.md ul,.md ol{padding-left:22px;margin:4px 0}.md li{margin:2px 0}
.md h4{color:var(--ink);border-bottom:1px solid var(--line2);padding-bottom:3px;margin-top:16px}
.md table{width:auto}
.md pre{background:var(--code);padding:8px 12px;border-radius:6px;overflow-x:auto;font-size:12px}
.md blockquote{margin:6px 0;padding:2px 12px;border-left:3px solid var(--line);color:var(--ink2)}
code{background:var(--code);padding:1px 4px;border-radius:4px;font-size:12px;
font-family:ui-monospace,SFMono-Regular,Menlo,Consolas,monospace}
pre code{padding:0;background:none}
footer{max-width:1320px;margin:0 auto;padding:0 28px 30px;font-size:12px;color:var(--muted)}
"""


# shows one page (section) at a time, chosen by the tiles / URL hash; a link to an element inside a page
# switches to that page, opens the <details> around it and scrolls to it
JS = """<script>
(function(){var secs=[].slice.call(document.querySelectorAll("main>section"));
var tiles=[].slice.call(document.querySelectorAll(".tile[data-page]"));
function show(id){secs.forEach(function(s){s.classList.toggle("on",s.id===id);});
tiles.forEach(function(t){t.classList.toggle("active",t.dataset.page===id);});}
document.querySelectorAll("button.tg").forEach(function(b){b.addEventListener("click",function(){
var p=document.getElementById(b.dataset.t);var on=!p.classList.contains("on");var f=b.closest(".finding");
f.querySelectorAll(".pn.on,button.tg.on").forEach(function(e){e.classList.remove("on");});
p.classList.toggle("on",on);b.classList.toggle("on",on);});});
function route(){var h=decodeURIComponent(location.hash.slice(1));var t=h&&document.getElementById(h);
if(!t){show(secs.length?secs[0].id:"");window.scrollTo(0,0);return;}
var sec=t.tagName==="SECTION"?t:t.closest("main>section");if(!sec)return;show(sec.id);
if(t===sec){window.scrollTo(0,0);return;}
for(var e=t;e;e=e.parentElement){if(e.tagName==="DETAILS")e.open=true;}
if(t.classList.contains("pn")){t.classList.add("on");var b=document.querySelector('button.tg[data-t="'+t.id+'"]');if(b)b.classList.add("on");}
var d=t.tagName==="DETAILS"?t:t.querySelector("details");if(d)d.open=true;t.scrollIntoView();}
window.addEventListener("hashchange",route);route();})();
</script>"""


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=ROOT / "web" / "agents.html")
    args = ap.parse_args()

    inv_html, results = investigations()
    exp_html, drafts = exploration()
    doc_html, n_waiting = paper_status(results, drafts)
    sections = [
        ("jobs", "Agent jobs", jobs_section()),
        ("detectors", "Detectors", detectors_section()),
        ("triage", "Triage", triage_section()),
        ("investigations", "Investigations", inv_html),
        ("exploration", "Exploration", exp_html),
        ("documentation", "Paper and documentation", doc_html),
        ("weekly", "Weekly digest", weekly()),
    ]
    urgent = [r for r in results if r["fm"].get("alert") == "intervene" and r["fm"].get("status") == "confirmed"]
    if urgent:
        sections.insert(0, ("intervene", "Needs action (confirmed, intervene)", "".join(
            f'<p>{badge("intervene")} <a href="#{esc(r["dir"].name)}">{esc(r["dir"].name)}</a></p>'
            f'<div class="md">{md(r["body"][:1500])}</div>' for r in urgent)))
    built = dt.datetime.now().strftime("%Y-%m-%d %H:%M")
    body = "".join(f'<section id="{k}"><h2>{esc(t)}<span class="built">built {built}</span></h2>{h}</section>'
                   for k, t, h in sections)
    page = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8">
<meta name="robots" content="noindex,nofollow">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ITk pixel modules: analysis agents</title><style>{CSS}</style>
<script>document.documentElement.className="js";</script></head>
<body><div class="top"><div class="tin">{overview(results, n_waiting, urgent)}</div></div>
<main>{body}</main>
<footer>ITk pixel module production · analysis agents. Built {built} from the nightly agent output on
/data/karri/itkpixel-agents/. Candidates and exploratory numbers are unvalidated unless marked confirmed. Operators
appear only as anonymous IDs.</footer>{JS}</body></html>
"""
    args.out.write_text(page)
    print(f"wrote {args.out} ({len(page) // 1024} KB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
