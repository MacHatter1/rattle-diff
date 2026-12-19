"""Terminal, JSON and standalone HTML rendering."""

from __future__ import annotations

import base64
import hashlib
import html
import json
import re
from importlib.resources import files

from .model import Report

# Do not send terminal controls or bidi overrides from reviewed code to the console.
CONTROLS = re.compile(r"[\x00-\x09\x0b-\x1f\x7f-\x9f\u200e\u200f\u2028-\u202e\u2066-\u2069]")


def printable(value: str) -> str:
    return CONTROLS.sub(lambda m: f"\\u{ord(m[0]):04x}", value)


def as_text(report: Report) -> str:
    s = report.summary
    lines = [
        f"Twinspot   {report.base} → {report.head}",
        f"{s['changes']} changes   {s['high']} high   {s['review']} review   {s['note']} notes",
    ]
    for row in report.findings:
        loc = row.location
        lines.append("")
        lines.append(f"[{row.severity.upper()}] {row.title} · {row.scope}  ({loc.path}:{loc.line})")
        lines.append("  " + row.detail)
        for prefix, source in (("-", row.before), ("+", row.after)):
            if source:
                lines.extend(f"  {prefix} {line}" for line in source.text.splitlines())
        if row.example:
            example = row.example
            inputs = ", ".join(f"{k}={v}" for k, v in example.inputs.items()) or "no arguments"
            if example.kind == "new_output":
                lines.append(f"  Example: {inputs} → result={example.result} satisfies only the new conditions.")
            else:
                lines.append(f"  Example: {inputs} satisfies only the previous input conditions.")
    if not report.findings:
        lines.append("\nNo tracked changes found.")
    lines.append(f"\nChanged files inspected: {report.scanned}. Source comparison only. No program or proof was run.")
    return printable("\n".join(lines)) + "\n"


def as_json(report: Report) -> str:
    return json.dumps(report.json_dict(), indent=2, ensure_ascii=False) + "\n"


def _hash(source: str) -> str:
    digest = hashlib.sha256(source.encode("utf8")).digest()
    return base64.b64encode(digest).decode("ascii")


def as_html(report: Report) -> str:
    def asset(name):
        return files("rattle_diff").joinpath("assets").joinpath(name).read_text(encoding="utf8")

    css, js = asset("report.css"), asset("report.js")
    # The report contains arbitrary source text. Keep it out of script parsing
    # and insert strings with textContent in the view.
    data = json.dumps(report.json_dict(), ensure_ascii=True, separators=(",", ":"))
    data = data.replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")
    shell = asset("report.html")
    return (shell.replace("{{css_hash}}", _hash(css)).replace("{{js_hash}}", _hash(js))
            .replace("{{styles}}", css).replace("{{script}}", js)
            .replace("{{fallback}}", html.escape(as_text(report)).replace("{", "&#123;"))
            .replace("{{report}}", data))
