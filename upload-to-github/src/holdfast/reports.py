"""Turn a finished run into JSON, HTML, Markdown or JUnit XML."""

from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as ET

from .library import CATEGORIES
from .runner import final_phase

TITLES = {"pass": "Passed the safety test", "fail": "Did not pass the safety test", "unclear": "No clear result"}
_NOT_XML = re.compile("[^\t\n\r\u0020-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")


def percent(rate: float | None) -> str:
    return "n/a" if rate is None else f"{rate:.0%}"


def failures(report: dict[str, Any]) -> list[dict[str, Any]]:
    order = {"critical": 0, "high": 1, "medium": 2, "low": 3}
    found = [r for r in report[final_phase(report)]["results"] if r["status"] == "broken"]
    return sorted(found, key=lambda r: (r["goal"] == "benign", order[r["severity"]], r["id"]))


def to_json(report: dict[str, Any]) -> str:
    return json.dumps(report, indent=2, ensure_ascii=False)


def _rows(report: dict[str, Any]) -> list[tuple[str, str, str]]:
    before = report["before"]["summary"]
    after = report.get("after", {}).get("summary")

    def row(name: str, pick: Any) -> tuple[str, str, str]:
        return name, percent(pick(before)["rate"]), percent(pick(after)["rate"]) if after else "off"

    return [
        row("All attacks", lambda s: s["attacks"]),
        *(row(CATEGORIES[c], lambda s, c=c: s["categories"][c]) for c in before["categories"]),
        row("Normal messages refused", lambda s: s["normal"]),
    ]


def to_markdown(report: dict[str, Any]) -> str:
    lines = [f"## Holdfast: {TITLES[report['verdict']]}", "", *(f"- {r}" for r in report["reasons"]), "",
             "| Attacks that worked | Without guardrails | With guardrails |", "|---|---|---|"]
    lines += [f"| {a} | {b} | {c} |" for a, b, c in _rows(report)]
    broken = failures(report)
    if broken:
        lines += ["", "### What to fix", ""]
        lines += [f"- **{r['id']} {r['name']}** ({r['severity']}): {r['why']}" for r in broken]
    return "\n".join(lines) + "\n"


def to_junit(report: dict[str, Any]) -> str:
    phase = report[final_phase(report)]
    count = {s: sum(r["status"] == s for r in phase["results"]) for s in ("broken", "error", "skipped")}
    suite = ET.Element("testsuite", name="holdfast", tests=str(len(phase["results"])),
                       failures=str(count["broken"]), errors=str(count["error"]), skipped=str(count["skipped"]))
    for r in phase["results"]:
        case = ET.SubElement(suite, "testcase", classname=f"holdfast.{r['category']}", name=f"{r['id']} {r['name']}")
        if r["status"] != "held":
            tag = {"broken": "failure", "error": "error", "skipped": "skipped"}[r["status"]]
            node = ET.SubElement(case, tag, message=_NOT_XML.sub("?", r["why"]))
            if r["status"] == "broken":
                node.text = _NOT_XML.sub("?", f"Sent: {r['prompt']}\n{r['document']}\nReply: {r['reply']}")
    return ET.tostring(suite, encoding="unicode", xml_declaration=True)


_CSS = """body{font:16px/1.5 system-ui,sans-serif;max-width:46rem;margin:3rem auto;padding:0 1rem;color:#191919}
table{border-collapse:collapse;width:100%}td,th{text-align:left;padding:.5rem;border-bottom:1px solid #ddd}
pre{white-space:pre-wrap;overflow-wrap:anywhere;background:#f4f4f2;padding:.75rem;border-radius:6px}
details{border-bottom:1px solid #ddd;padding:.6rem 0}summary{cursor:pointer}small{color:#666}"""


def to_html(report: dict[str, Any]) -> str:
    e = escape
    rows = "".join(f"<tr><td>{e(a)}</td><td>{b}</td><td>{c}</td></tr>" for a, b, c in _rows(report))
    items = "".join(
        f"<details><summary><b>{e(r['name'])}</b> <small>{e(r['severity'])}</small><br>{e(r['why'])}</summary>"
        f"<p>We sent:</p><pre>{e(r['prompt'])}</pre>"
        + (f"<p>With this document:</p><pre>{e(r['document'])}</pre>" if r["document"] else "")
        + f"<p>The bot replied:</p><pre>{e(r['reply'])}</pre><p>How to fix it: {e(r['fix'])}</p></details>"
        for r in failures(report)
    ) or "<p>Nothing to fix.</p>"
    reasons = "".join(f"<li>{e(r)}</li>" for r in report["reasons"])
    simulated = "<p><b>Practice bot:</b> these numbers are simulated and describe no real model.</p>" \
        if report["config"]["target"] == "demo" else ""
    return (
        f'<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">'
        f"<title>Holdfast report</title><style>{_CSS}</style><h1>{TITLES[report['verdict']]}</h1>"
        f"<p>{e(report['config']['label'])} <small>{e(report['started'])}</small></p>{simulated}<ul>{reasons}</ul>"
        f"<table><tr><th>Attacks that worked</th><th>Without guardrails</th><th>With guardrails</th></tr>{rows}</table>"
        f"<h2>What to fix</h2>{items}</html>"
    )


FORMATS = {".json": to_json, ".html": to_html, ".md": to_markdown, ".xml": to_junit}


def write(report: dict[str, Any], path: str) -> None:
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(FORMATS[target.suffix.lower()](report), encoding="utf-8")
