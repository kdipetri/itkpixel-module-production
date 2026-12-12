#!/usr/bin/env python3
"""Convert cluster reports (markdown) to self-contained HTML and PDF.

    python3 studies/cluster_report/md_to_pdf.py output/cluster_report/UK_2026-11-28.md [more.md ...]
    python3 studies/cluster_report/md_to_pdf.py --all       # every report in output/cluster_report/

Images are inlined (base64), so the .html and .pdf can be sent on their own. The PDF is printed
by headless Google Chrome (A4 landscape). No third-party Python packages: the converter handles
the markdown subset cluster_report.py writes (headings, bullets, pipe tables, images,
**bold** / _italic_ / `code`, HTML comments, \\newpage). Consecutive images on adjacent lines
are laid out as a 2-column grid; a single image gets its alt text as caption.
"""
from __future__ import annotations

import argparse
import base64
import html
import mimetypes
import re
import shutil
import subprocess
import sys
from pathlib import Path

from itkprod.paths import study_output

OUTPUT = study_output(__file__)
CHROME_CANDIDATES = [
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Chromium.app/Contents/MacOS/Chromium",
    "google-chrome", "chromium", "chromium-browser",
]

CSS = """
@page { size: A4 landscape; margin: 11mm 12mm; }
body { font-family: -apple-system, "Helvetica Neue", Helvetica, Arial, sans-serif; font-size: 10pt;
       color: #1a1a1a; line-height: 1.35; }
h1 { font-size: 19pt; margin: 0 0 4pt; }
h2 { font-size: 13.5pt; margin: 0 0 6pt; padding-bottom: 2pt; border-bottom: 1.5px solid #4c96d7;
     break-after: avoid; }
h3 { font-size: 11pt; margin: 12pt 0 4pt; break-after: avoid; }
p { margin: 4pt 0; }
ul { margin: 4pt 0 4pt 16pt; padding: 0; }
li { margin: 2pt 0; }
code { font-family: Menlo, monospace; font-size: 8.5pt; background: #f3f3f3; padding: 0 2px; }
table { border-collapse: collapse; font-size: 8pt; margin: 6pt 0; break-inside: auto; }
thead { display: table-header-group; }
tr { break-inside: avoid; }
th, td { border: 1px solid #d6d6d6; padding: 1.5px 5px; vertical-align: top; }
th { background: #eef3f9; text-align: left; }
td.r, th.r { text-align: right; }
td.c, th.c { text-align: center; }
tbody tr:nth-child(even) td { background: #fafafa; }
figure { margin: 8pt 0; break-inside: avoid; text-align: center; }
figure img { max-width: 100%; max-height: 105mm; }
figcaption { font-size: 8.5pt; color: #555; font-style: italic; margin-top: 2pt; }
.grid { display: grid; gap: 4pt 10pt; align-items: end; margin: 4pt 0; }
.grid figure { margin: 0; }
.grid figure img { max-height: 64mm; }
h1 + p { margin-bottom: 8pt; }
.pagebreak { break-before: page; }
.tablefig { display: grid; grid-template-columns: auto 1fr; gap: 12pt; align-items: start; }
.tablefig figure { margin: 6pt 0 0; }
.tablefig figure img { max-height: 120mm; }
"""


def _inline(text: str) -> str:
    t = text.replace("<", "&lt;").replace(">", "&gt;")  # keep &nbsp; etc.
    t = re.sub(r"`([^`]+)`", r"<code>\1</code>", t)
    t = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", t)
    t = re.sub(r"(?<![\w*])\*(?!\s)(.+?)(?<!\s)\*(?![\w*])", r"<i>\1</i>", t)
    t = re.sub(r"(?<![\w])_(?!\s)(.+?)(?<!\s)_(?![\w])", r"<i>\1</i>", t)
    return t


def _data_uri(src: str, base: Path) -> str:
    path = (base / src).resolve()
    if not path.exists():
        print(f"  warning: image not found: {path}", file=sys.stderr)
        return src
    mime = mimetypes.guess_type(path.name)[0] or "image/png"
    return f"data:{mime};base64,{base64.b64encode(path.read_bytes()).decode()}"


IMG = re.compile(r"^!\[(.*?)\]\((.+?)\)\s*$")


def _figure(alt: str, src: str, base: Path) -> str:
    cap = f"<figcaption>{_inline(alt)}</figcaption>" if alt else ""
    return f'<figure><img src="{_data_uri(src, base)}" alt="{html.escape(alt)}">{cap}</figure>'


def _table(rows: list[str]) -> str:
    cells = [[c.strip() for c in r.strip().strip("|").split("|")] for r in rows]
    head, sep, body = cells[0], cells[1], cells[2:]
    align = ["r" if s.endswith(":") and not s.startswith(":") else "c" if s.startswith(":") and s.endswith(":")
             else "" for s in sep]
    def row(cs, tag):
        return "<tr>" + "".join(f'<{tag} class="{align[i] if i < len(align) else ""}">{_inline(c)}</{tag}>'
                                for i, c in enumerate(cs)) + "</tr>"
    return ("<table><thead>" + row(head, "th") + "</thead><tbody>"
            + "".join(row(r, "td") for r in body) + "</tbody></table>")


def md_to_html(md: str, base: Path, title: str) -> str:
    out, lines, i = [], md.splitlines(), 0
    while i < len(lines):
        ln = lines[i]
        s = ln.strip()
        if not s:
            i += 1
            continue
        if s.startswith("<!--"):
            while i < len(lines) and "-->" not in lines[i]:
                i += 1
            i += 1
            continue
        if s == "\\newpage":
            out.append('<div class="pagebreak"></div>')
            i += 1
            continue
        m = re.match(r"^(#{1,4})\s+(.*)$", s)
        if m:
            n = len(m.group(1))
            out.append(f"<h{n}>{_inline(m.group(2))}</h{n}>")
            i += 1
            continue
        if IMG.match(s):
            imgs = []
            while i < len(lines) and IMG.match(lines[i].strip()):
                imgs.append(IMG.match(lines[i].strip()).groups())
                i += 1
            figs = "".join(_figure(a, src, base) for a, src in imgs)
            if len(imgs) > 1:
                cols = 2  # as the website's overview grids
                out.append(f'<div class="grid g{cols}" style="grid-template-columns: repeat({cols}, 1fr)">'
                           f'{figs}</div>')
            else:
                out.append(figs)
            continue
        if s.startswith("|"):
            # tables (optionally with short bold labels between them) followed by exactly one image: the tables in a
            # left column, the image on the right (e.g. the yield tables + the yield-by-cluster plot)
            blocks, j = [], i
            while True:
                while j < len(lines) and not lines[j].strip():
                    j += 1
                if j < len(lines) and lines[j].strip().startswith("|"):
                    rows = []
                    while j < len(lines) and lines[j].strip().startswith("|"):
                        rows.append(lines[j])
                        j += 1
                    blocks.append(_table(rows))
                elif blocks and j < len(lines) and lines[j].strip().startswith("**") \
                        and j + 2 < len(lines) and lines[j + 2].strip().startswith("|"):
                    blocks.append(f"<p>{_inline(lines[j].strip())}</p>")
                    j += 1
                else:
                    break
            single = (j < len(lines) and IMG.match(lines[j].strip())
                      and not (j + 1 < len(lines) and IMG.match(lines[j + 1].strip())))
            if single:
                a, src = IMG.match(lines[j].strip()).groups()
                out.append(f'<div class="tablefig"><div>{"".join(blocks)}</div>{_figure(a, src, base)}</div>')
                i = j + 1
                continue
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                rows.append(lines[i])
                i += 1
            out.append(_table(rows))
            continue
        if re.match(r"^[-*]\s+", s):
            items = []
            while i < len(lines) and lines[i].strip():
                t = lines[i].strip()
                if re.match(r"^[-*]\s+", t):
                    items.append(re.sub(r"^[-*]\s+", "", t))
                elif items:  # continuation line
                    items[-1] += " " + t
                i += 1
            out.append("<ul>" + "".join(f"<li>{_inline(x)}</li>" for x in items) + "</ul>")
            continue
        para = []
        while i < len(lines) and lines[i].strip() and not (
                lines[i].strip().startswith(("|", "#", "<!--", "\\newpage")) or IMG.match(lines[i].strip())
                or re.match(r"^[-*]\s+", lines[i].strip())):
            para.append(lines[i])
            i += 1
        txt = "\n".join(para)
        txt = "<br>".join(_inline(p.rstrip()) for p in re.split(r" {2,}\n", txt))
        out.append(f"<p>{txt}</p>")
    return (f"<!DOCTYPE html><html><head><meta charset='utf-8'><title>{html.escape(title)}</title>"
            f"<style>{CSS}</style></head><body>{''.join(out)}</body></html>")


def find_chrome() -> str | None:
    for c in CHROME_CANDIDATES:
        p = c if Path(c).exists() else shutil.which(c)
        if p:
            return p
    return None


def convert(md_path: Path, chrome: str | None) -> None:
    md = md_path.read_text()
    title = next((ln[2:] for ln in md.splitlines() if ln.startswith("# ")), md_path.stem)
    html_path = md_path.with_suffix(".html")
    html_path.write_text(md_to_html(md, md_path.parent, title))
    print("Saved:", html_path)
    if chrome is None:
        print("  Chrome not found: open the .html in a browser and print to PDF", file=sys.stderr)
        return
    pdf_path = md_path.with_suffix(".pdf")
    subprocess.run([chrome, "--headless=new", "--disable-gpu", "--no-pdf-header-footer",
                    "--allow-file-access-from-files", f"--print-to-pdf={pdf_path}", html_path.as_uri()],
                   check=True, capture_output=True, timeout=180)
    print("Saved:", pdf_path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reports", nargs="*", type=Path, help="markdown report(s)")
    ap.add_argument("--all", action="store_true", help=f"every *.md in {OUTPUT}")
    args = ap.parse_args()
    paths = sorted(p for p in OUTPUT.glob("*.md") if not p.stem.endswith("_points")) if args.all else args.reports
    if not paths:
        ap.error("give report paths or --all")
    chrome = find_chrome()
    for p in paths:
        convert(p.resolve(), chrome)


if __name__ == "__main__":
    main()
