"""Real static source analysis of generated HTML/JS apps (the `source_only` repair view).

This analyzer sees ONLY the source text of `index.html`: it parses the HTML into elements,
extracts `getElementById(...)` / `querySelector(...)` / `bind(...)` literals from the inline
script, and cross-checks them against the spec's control contract. It has deliberately NO CSS
engine and NO browser: it cannot compute where an element ends up inside a 1440x900 viewport,
so defects that only exist in computed geometry (CSS `left`/`translate` pushing a button
off-screen, a parent with `overflow:hidden` clipping a child) are invisible to it. That is
exactly the information gap that SoftwareGym's `source_only` ablation measures.
"""

from __future__ import annotations

import re
from html.parser import HTMLParser

from pydantic import BaseModel

from factory.spec import FunctionContract, SoftwareSpec

SourceFindingKind = str  # UNDEFINED_ID | UNDEFINED_SELECTOR | MISSING_CONTROL | MISSING_LISTENER | UNDEFINED_HANDLER


class SourceFinding(BaseModel):
    kind: SourceFindingKind
    detail: str
    ctrl: str = ""


class _ElementIndex(HTMLParser):
    """Collects every element's attributes (HTML parse only, no style computation)."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.elements: list[tuple[str, dict[str, str]]] = []
        self.script_chunks: list[str] = []
        self._in_script = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        self.elements.append((tag, {k: (v or "") for k, v in attrs}))
        if tag == "script":
            self._in_script = True

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False

    def handle_data(self, data: str) -> None:
        if self._in_script:
            self.script_chunks.append(data)


_CTRL_RE = re.compile(r"\[data-ctrl=['\"]([\w-]+)['\"]\]")
_ATTR_ONLY_RE = re.compile(r"^\[(data-[\w-]+)\]$")
_GET_ID_RE = re.compile(r"getElementById\(\s*[\"']([\w-]+)[\"']\s*\)")
_QUERY_LIT_RE = re.compile(r"querySelector(?:All)?\(\s*\"([^\"]+)\"\s*\)")
_BIND_RE = re.compile(r"\b(bind|bindAll)\(\s*\"([^\"]+)\"\s*,\s*\"(\w+)\"\s*,\s*(\w+)\s*\)")
_BIND_DOC_RE = re.compile(r"\bbindDoc\(\s*\"(\w+)\"\s*,\s*(\w+)\s*\)")
_FUNC_DEF_RE = re.compile(r"function\s+(\w+)\s*\(")


def _ctrl_of(selector: str) -> str:
    m = _CTRL_RE.search(selector)
    return m.group(1) if m else ""


def _required_events(fn: FunctionContract) -> list[tuple[str, str]]:
    """(selector, event) pairs the spec requires to be wired for `fn` to be operable."""
    if fn.action_type == "fill":
        return [(fn.selector, "input")]
    if fn.action_type == "click_after_input":
        comp = fn.companion_selector or "[data-ctrl='apply-verify']"
        return [(comp, "click")]
    if fn.action_type == "key_press":
        return [(fn.selector, "keydown")]
    return [(fn.selector, "click")]


def analyze_app_source(spec: SoftwareSpec, html_source: str) -> list[SourceFinding]:
    """Return source-visible defects (undefined ids/selectors, missing controls, unbound handlers)."""
    idx = _ElementIndex()
    idx.feed(html_source)
    script = "\n".join(idx.script_chunks)

    html_ids = {a["id"] for _, a in idx.elements if a.get("id")}
    html_ctrls = {a["data-ctrl"] for _, a in idx.elements if a.get("data-ctrl")}
    html_attrs = {k for _, a in idx.elements for k in a}

    findings: list[SourceFinding] = []
    seen: set[tuple[str, str]] = set()

    def add(kind: str, detail: str, ctrl: str = "") -> None:
        key = (kind, detail)
        if key not in seen:
            seen.add(key)
            findings.append(SourceFinding(kind=kind, detail=detail, ctrl=ctrl))

    spec_ctrls: set[str] = set()
    for fn in spec.functions:
        spec_ctrls.add(_ctrl_of(fn.selector))
        if fn.companion_selector:
            spec_ctrls.add(_ctrl_of(fn.companion_selector))
    spec_ctrls.discard("")

    # 1) getElementById literals that resolve to nothing in the HTML
    for m in _GET_ID_RE.finditer(script):
        if m.group(1) not in html_ids:
            add("UNDEFINED_ID", m.group(1))

    # 2) querySelector / bind() selector literals that resolve to nothing in the HTML
    def check_selector(sel: str) -> None:
        ctrl = _ctrl_of(sel)
        attr_only = _ATTR_ONLY_RE.match(sel)
        if ctrl:
            if ctrl not in html_ctrls:
                # Contract-known control that is simply absent => missing control; otherwise a typo'd selector.
                add("MISSING_CONTROL" if ctrl in spec_ctrls else "UNDEFINED_SELECTOR", ctrl, ctrl)
        elif attr_only and attr_only.group(1) not in html_attrs:
            add("UNDEFINED_SELECTOR", sel)

    for m in _QUERY_LIT_RE.finditer(script):
        check_selector(m.group(1))
    for m in _BIND_RE.finditer(script):
        check_selector(m.group(2))

    # 3) spec-required controls absent from HTML source
    for fn in spec.functions:
        for sel in filter(None, [fn.selector, fn.companion_selector]):
            c = _ctrl_of(sel)
            if c and c not in html_ctrls:
                add("MISSING_CONTROL", c, c)

    # 4) handler references that are not defined, and spec controls with no listener bound
    defined = set(_FUNC_DEF_RE.findall(script))
    bound: list[tuple[str, str]] = []  # (selector, event)
    doc_events: set[str] = set()
    for m in _BIND_RE.finditer(script):
        _, sel, evt, handler = m.groups()
        bound.append((sel, evt))
        if handler not in defined:
            add("UNDEFINED_HANDLER", handler)
    for m in _BIND_DOC_RE.finditer(script):
        doc_events.add(m.group(1))
        if m.group(2) not in defined:
            add("UNDEFINED_HANDLER", m.group(2))

    ctrl_attrs: dict[str, dict[str, str]] = {a["data-ctrl"]: a for _, a in idx.elements if a.get("data-ctrl")}

    def covered(ctrl: str, event: str) -> bool:
        if event in doc_events and event == "keydown":
            return True
        attrs = ctrl_attrs.get(ctrl, {})
        for sel, evt in bound:
            if evt != event:
                continue
            if _ctrl_of(sel) == ctrl:
                return True
            m = _ATTR_ONLY_RE.match(sel)
            if m and m.group(1) in attrs:
                return True
        return False

    for fn in spec.functions:
        for sel, evt in _required_events(fn):
            c = _ctrl_of(sel)
            if c and c in html_ctrls and not covered(c, evt):
                add("MISSING_LISTENER", f"{c}:{evt}", c)
    return findings


def finding_to_fault(spec: SoftwareSpec, finding: SourceFinding) -> str | None:
    """Map a source finding to the generator defect-slot that repairs it (None = no known patch)."""
    slots = spec.fault_slots
    if finding.kind == "UNDEFINED_ID":
        return "undefined_filter_id"
    if finding.kind == "UNDEFINED_SELECTOR":
        return "broken_verify_binding"
    if finding.kind == "MISSING_CONTROL" and finding.ctrl == slots.get("apply"):
        return "missing_apply_btn"
    if finding.kind == "MISSING_LISTENER":
        if finding.ctrl == slots.get("safety"):
            return "missing_safety_handler"
        if finding.ctrl == slots.get("apply"):
            return "broken_verify_binding"
    return None
