"""Render the segment report into a self-contained, re-openable HTML page."""

from __future__ import annotations

import html
import json
from pathlib import Path


def _badge(passes: bool, active: bool) -> str:
    if not active:
        cls, text = "vacuous", "VACUOUS (inactive)"
    elif passes:
        cls, text = "pass", "PROVED"
    else:
        cls, text = "fail", "REJECTED"
    return f'<span class="badge {cls}">{text}</span>'


def _evidence_block(record: dict) -> str:
    rows = []
    for sentence in record["sentences"]:
        code = html.escape(sentence["code"])
        msgs = "".join(
            f'<pre class="msg">{html.escape(m)}</pre>'
            for m in sentence["messages"]
            if not m.startswith("[Loading ML file"))
        goals = "".join(
            "<pre class=\"goal\">" + html.escape(g["conclusion"]) + "</pre>"
            for g in sentence["goals"])
        rows.append(
            f'<details><summary><code>{code}</code></summary>'
            f'{goals}{msgs}</details>')
    return "\n".join(rows)


CSS = """
:root { color-scheme: light; }
body { font-family: 'IBM Plex Sans', system-ui, sans-serif; margin: 2rem;
       max-width: 1100px; line-height: 1.45; }
h1 { margin-bottom: .2rem; }
table { border-collapse: collapse; width: 100%; margin: 1rem 0; }
th, td { border: 1px solid #ccc; padding: .45rem .6rem; text-align: left;
         vertical-align: top; font-size: .92rem; }
th { background: #f4f4f7; }
td.num { font-variant-numeric: tabular-nums; text-align: right; }
.badge { padding: .15rem .5rem; border-radius: 999px; font-size: .78rem;
         font-weight: 600; color: #fff; white-space: nowrap; }
.badge.pass { background: #1a7f37; }
.badge.fail { background: #c0392b; }
.badge.vacuous { background: #6c757d; }
details { margin: .35rem 0; }
summary { cursor: pointer; }
code, pre { font-family: 'Fira Code', ui-monospace, monospace; }
pre { background: #f6f6fa; padding: .4rem .6rem; border-radius: 6px;
      overflow-x: auto; margin: .25rem 0; font-size: .82rem; }
pre.goal { border-left: 3px solid #2f6fdb; }
pre.msg { border-left: 3px solid #c0392b; white-space: pre-wrap; }
.meta { color: #555; font-size: .85rem; }
.total { font-size: 1.1rem; font-weight: 600; }
"""


def render(report: dict, out_path: Path, snippets_html: str = "") -> None:
    head = (
        f"<!doctype html><html><head><meta charset='utf-8'>"
        f"<title>{html.escape(report['lesson_id'])}</title>"
        f"<style>{CSS}</style></head><body>")
    parts = [head]
    parts.append(f"<h1>Segmented signed corrections — "
                 f"{html.escape(report['lesson_id'])}</h1>")
    parts.append(
        f"<p class='meta'>source: {html.escape(report['source'])} · "
        f"{report['segment_count']} segments · "
        f"cache {report['cache_hits']} hits / {report['cache_misses']} misses · "
        f"built in {report['elapsed_seconds']}s · "
        f"toolchain: {html.escape(report['toolchain_root'])}</p>")
    parts.append(f"<p class='total'>Grand total (whole-stream fold): "
                 f"{report['grand_total']}</p>")
    parts.append(
        "<table><thead><tr>"
        "<th>#</th><th>Label</th><th>Condition (this segment only)</th>"
        "<th>Owned inputs</th><th>Sum</th><th>Contribution</th>"
        "<th>Verdict</th><th>Reason / citable proof</th>"
        "</tr></thead><tbody>")
    for record in report["segments"]:
        inputs = "[" + "; ".join(str(x) for x in record["inputs"]) + "]"
        parts.append(
            "<tr>"
            f"<td class='num'>{record['segment']}</td>"
            f"<td>{html.escape(record['label'])}</td>"
            f"<td>{html.escape(record['condition'])}</td>"
            f"<td><code>{html.escape(inputs)}</code></td>"
            f"<td class='num'>{record['computed_sum']}</td>"
            f"<td class='num'>{record['contribution']}</td>"
            f"<td>{_badge(record['passes'], record['active'])}</td>"
            f"<td>{html.escape(record['verdict_reason'])}"
            f"<div class='meta'>hash "
            f"<code>{record['content_hash']}</code></div></td>"
            "</tr>")
    parts.append("</tbody></table>")

    parts.append("<h2>Per-segment proof state (isolated prover sessions)</h2>")
    for record in report["segments"]:
        parts.append(
            f"<h3>Segment {record['segment']} — "
            f"{html.escape(record['label'])} {_badge(record['passes'], record['active'])}"
            f"</h3>")
        parts.append(_evidence_block(record))
    if snippets_html:
        parts.append("<h2>Native Alectryon annotation of the generated lesson</h2>")
        parts.append(snippets_html)
    parts.append("</body></html>")
    out_path.write_text("\n".join(parts), encoding="utf-8")
