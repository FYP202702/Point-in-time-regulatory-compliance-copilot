"""
Parse eCFR Versioner XML into clean sections.

Element vocabulary (eCFR "DIV" XML)
-----------------------------------
Hierarchy elements carry a TYPE and an N (label) attribute:
    DIV1 TYPE="TITLE"    N="12"
    DIV3 TYPE="CHAPTER"  N="X"
    DIV5 TYPE="PART"     N="1026"
    DIV6 TYPE="SUBPART"  N="C"
    DIV7 TYPE="SUBJGRP"  (subject group: skipped in the path)
    DIV8 TYPE="SECTION"  N="1026.18"   (some sources write N="§ 1026.18")
    DIV9 TYPE="APPENDIX" N="Supplement I to Part 1026"
Inside a section: HEAD (the heading), P / FP (paragraphs), I / E (emphasis),
NOTE, EXTRACT, GPOTABLE (tables), SU / FTREF (footnote markers), and CITA /
SOURCE (the "[76 FR 79822, Dec. 22, 2011, as amended at ...]" history line).

We read the TYPE attribute rather than the tag name, so a request by part
(root DIV5) and a request by chapter (root DIV3) parse the same way.

Output contract (shared with Brian's chunker): text = ONE PARAGRAPH PER LINE,
each line starting with its own "(a)", "(1)"... label, whitespace collapsed.
The CITA history line is kept separately (used to link Federal Register
amendments) and is NOT part of the text, so it does not pollute retrieval.
"""
from __future__ import annotations

import re
import xml.etree.ElementTree as ET
from dataclasses import dataclass, field
from typing import Any, Iterator

from .store import sha256_text

_SKIP_TEXT_TAGS = {"SU", "FTREF"}                       # footnote markers glued to words
_HISTORY_TAGS = {"CITA", "SOURCE", "AUTH", "EDNOTE", "SECAUTH"}
_FR_CITE = re.compile(r"(\d{1,3})\s+FR\s+(\d{1,6})")
_SECTION_NUM = re.compile(r"(\d{3,4}\.\d+[a-z]?)")


@dataclass
class ParsedSection:
    section_id: str
    kind: str                     # "section" | "appendix"
    part: str
    subpart: str | None
    heading: str
    path: list[str]
    text: str
    cita: list[str] = field(default_factory=list)   # FR citations from the history line, e.g. "88 FR 12345"
    text_sha256: str = ""

    def __post_init__(self) -> None:
        if not self.text_sha256:
            # Hash covers id + heading + text: identical "[Reserved]" bodies in two sections stay distinct.
            self.text_sha256 = sha256_text(self.section_id, self.heading, self.text)

    def as_row(self) -> dict[str, Any]:
        return {"section_id": self.section_id, "kind": self.kind, "subpart": self.subpart, "heading": self.heading,
                "path": self.path, "text": self.text, "cita": self.cita, "text_sha256": self.text_sha256}


def _clean(s: str) -> str:
    return " ".join(s.replace(" ", " ").split())


def _text_of(el: ET.Element) -> str:
    """All text inside an element, minus footnote markers, whitespace collapsed."""
    parts: list[str] = []

    def walk(e: ET.Element) -> None:
        if e.tag in _SKIP_TEXT_TAGS:
            if e.tail:
                parts.append(e.tail)
            return
        if e.text:
            parts.append(e.text)
        for c in e:
            walk(c)
        if e.tail and e is not el:
            parts.append(e.tail)

    walk(el)
    return _clean("".join(parts))


def _table_lines(el: ET.Element) -> list[str]:
    lines = []
    for row in el.iter():
        if row.tag in ("BOXHD", "ROW"):
            cells = [_text_of(c) for c in row if c.tag in ("ENT", "CHED")]
            cells = [c for c in cells if c]
            if cells:
                lines.append(" | ".join(cells))
    ttitle = el.find("TTITLE")
    if ttitle is not None and _text_of(ttitle):
        lines.insert(0, _text_of(ttitle))
    return lines


def _body_lines(div: ET.Element) -> tuple[list[str], list[str]]:
    """(paragraph lines, history citations) for the direct content of a section/appendix element."""
    lines: list[str] = []
    cites: list[str] = []
    for child in div:
        tag = child.tag
        if tag == "HEAD" or child.get("TYPE"):           # heading, or a nested DIV handled elsewhere
            continue
        if tag in _HISTORY_TAGS:
            for vol, page in _FR_CITE.findall(_text_of(child)):
                cites.append(f"{vol} FR {page}")
            continue
        if tag == "GPOTABLE":
            lines.extend(_table_lines(child))
            continue
        if tag in ("EXTRACT", "NOTE"):
            inner = [_text_of(p) for p in child if _text_of(p)]
            lines.extend(inner or ([_text_of(child)] if _text_of(child) else []))
            continue
        t = _text_of(child)
        if t:
            lines.append(t)
    return lines, list(dict.fromkeys(cites))


def _section_id(n: str) -> str:
    return n.replace("§", "").strip()


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9.]+", "-", s).strip("-")


def _appendix_units(div: ET.Element, part: str, subpart: str | None, base_path: list[str]) -> Iterator[ParsedSection]:
    """
    An appendix becomes one unit, except long commentary (e.g. Supplement I to
    Part 1026, the Official Interpretations) which is split at its HD1 headings
    ("Section 1026.18—Content of Disclosures") into one unit per commented
    section, so citations can point at "Supplement I, Section 1026.18".
    """
    name = div.get("N") or (_text_of(div.find("HEAD")) if div.find("HEAD") is not None else "Appendix")
    head_el = div.find("HEAD")
    head = _text_of(head_el) if head_el is not None else name
    app_id = f"{part}-{_slug(name.replace(f'to Part {part}', '').strip())}"
    app_path = base_path + [name]
    hd1 = [c for c in div if c.tag == "HD" and c.get("SOURCE") == "HD1"]
    if len(hd1) < 2:
        lines, cites = _body_lines(div)
        if lines:
            yield ParsedSection(app_id, "appendix", part, subpart, head, app_path, "\n".join(lines), cites)
        return
    # split at HD1 headings
    units: list[tuple[str, list[ET.Element]]] = [("", [])]
    for child in div:
        if child.tag == "HD" and child.get("SOURCE") == "HD1":
            units.append((_text_of(child), []))
        elif child.tag != "HEAD":
            units[-1][1].append(child)
    _, cites_all = _body_lines(div)
    for title, children in units:
        tmp = ET.Element("X")
        tmp.extend(children)
        lines, _ = _body_lines(tmp)
        if not lines:
            continue
        m = _SECTION_NUM.search(title)
        unit_key = m.group(1) if m else (_slug(title) or "intro")
        yield ParsedSection(
            f"{app_id}-{unit_key}", "appendix", part, subpart,
            f"{head}, {title}" if title else head,
            app_path + ([title] if title else []),
            "\n".join(lines), cites_all)


def parse_part_xml(xml: bytes | str, title: int, chapter: str, part: str) -> list[ParsedSection]:
    root = ET.fromstring(xml)
    base = [f"Title {title}", f"Chapter {chapter}"]
    out: list[ParsedSection] = []
    seen: set[str] = set()

    def walk(el: ET.Element, path: list[str], subpart: str | None) -> None:
        typ = (el.get("TYPE") or "").upper()
        n = el.get("N") or ""
        if typ == "PART":
            path = path + [f"Part {n}"] if f"Part {n}" not in path else path
        elif typ == "SUBPART":
            path, subpart = path + [f"Subpart {n}"], n
        elif typ == "SECTION":
            sid = _section_id(n)
            head_el = el.find("HEAD")
            heading = _text_of(head_el) if head_el is not None else f"§ {sid}"
            lines, cites = _body_lines(el)
            if lines and sid not in seen:          # "[Reserved]" sections have a heading but no body: skipped
                seen.add(sid)
                out.append(ParsedSection(sid, "section", part, subpart, heading, path + [f"§ {sid}"],
                                         "\n".join(lines), cites))
            return
        elif typ == "APPENDIX":
            for unit in _appendix_units(el, part, subpart, path):
                if unit.section_id not in seen:
                    seen.add(unit.section_id)
                    out.append(unit)
            return
        for child in el:            # also passes through wrapper elements that carry no TYPE
            walk(child, path, subpart)

    walk(root, base, None)
    return out
