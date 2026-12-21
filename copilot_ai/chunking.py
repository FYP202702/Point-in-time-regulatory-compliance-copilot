"""
Chunking strategy: structure-aware, section-version-bounded chunks.

The written justification (also in the explanation document / SPEC.md):

1. A chunk NEVER crosses a section boundary.
   Validity intervals (valid_from / valid_to) belong to a section version.
   A chunk containing text from two sections would have no single correct
   interval, so the date filter could not be exact. Keeping chunks inside one
   section version means every chunk inherits exactly one interval.

2. Small sections stay whole.
   Most CFR sections are short. Answers are cited at section level
   ("§ 1026.18"), so one section = one chunk keeps citations clean.

3. Long sections are split at the regulation's OWN paragraph structure
   (a), (b), ... then (1), (2), ... and only as a last resort at sentence
   boundaries. Lawyers cite "§ 1026.18(b)(1)", so the unit of meaning is the
   paragraph, not an arbitrary 512-token window. A fixed window would cut a
   paragraph in half and could separate a rule from its exception.

4. Every chunk is prefixed with its section heading and paragraph label,
   and sub-paragraph chunks also carry their parent's lead-in sentence.
   "(2) The amount financed" means nothing alone; "§ 1026.18 Content of
   disclosures. (b) ... The creditor shall disclose: (2) The amount financed"
   is retrievable by both BM25 and embeddings.

5. Size bounds: max ~350 "tokens" (whitespace words, a deliberately simple
   proxy) so a handful of chunks fit in the prompt with room for the answer,
   and min ~40 so that tiny fragments are merged into their neighbour instead
   of becoming noise in the ranking. Both are settings, and are tuned with the
   evaluation harness rather than guessed.
"""
from __future__ import annotations

import re
import string

from .models import Chunk, SectionVersion

_TOP_RE = re.compile(r"^\s*\(([a-z])\)\s")
_NUM_RE = re.compile(r"^\s*\((\d{1,2})\)\s")
_SENT_SPLIT = re.compile(r"(?<=[.;:])\s+(?=[A-Z(])")


def ntokens(text: str) -> int:
    """Whitespace word count. A proxy for model tokens (~1.3 tokens per word for legal English)."""
    return len(text.split())


def _split_top_level(text: str) -> list[tuple[str | None, str]]:
    """
    Split on top-level paragraph markers (a), (b), (c)...

    Roman numerals (i), (v), (x) are also single letters, so a line starting
    with "(i)" is only treated as top level when "i" is the letter we expect
    next after the previous top-level paragraph (i.e. after "(h)").
    """
    lines = text.split("\n")
    pieces: list[tuple[str | None, list[str]]] = [(None, [])]
    expected = "a"
    for line in lines:
        m = _TOP_RE.match(line)
        if m and m.group(1) == expected:
            pieces.append((f"({m.group(1)})", [line]))
            expected = string.ascii_lowercase[min(string.ascii_lowercase.index(expected) + 1, 25)]
        else:
            pieces[-1][1].append(line)
    out = [(label, "\n".join(ls).strip()) for label, ls in pieces]
    return [(label, t) for label, t in out if t]


def _split_numbered(text: str, parent_label: str | None) -> list[tuple[str | None, str]]:
    lines = text.split("\n")
    lead_in: list[str] = []
    pieces: list[tuple[str, list[str]]] = []
    for line in lines:
        m = _NUM_RE.match(line)
        if m:
            label = f"{parent_label or ''}({m.group(1)})"
            pieces.append((label, [line]))
        elif pieces:
            pieces[-1][1].append(line)
        else:
            lead_in.append(line)
    if not pieces:
        return [(parent_label, text)]
    lead = " ".join(" ".join(lead_in).split()[:40])
    out: list[tuple[str | None, str]] = []
    if lead and ntokens(" ".join(lead_in)) > 40:
        # The lead-in itself is substantial: keep it as its own piece.
        out.append((parent_label, "\n".join(lead_in).strip()))
    for label, ls in pieces:
        body = "\n".join(ls).strip()
        out.append((label, f"{lead} {body}".strip() if lead else body))
    return out


def _pack_sentences(text: str, label: str | None, max_tokens: int) -> list[tuple[str | None, str]]:
    sentences = _SENT_SPLIT.split(text)
    out: list[tuple[str | None, str]] = []
    current: list[str] = []
    for s in sentences:
        if current and ntokens(" ".join(current + [s])) > max_tokens:
            out.append((label, " ".join(current)))
            current = []
        current.append(s)
    if current:
        out.append((label, " ".join(current)))
    return out


def _merge_small(pieces: list[tuple[str | None, str]], min_tokens: int, max_tokens: int) -> list[tuple[str | None, str]]:
    merged: list[tuple[str | None, str]] = []
    for label, text in pieces:
        if merged and ntokens(text) < min_tokens and ntokens(merged[-1][1]) + ntokens(text) <= max_tokens:
            prev_label, prev_text = merged[-1]
            merged[-1] = (prev_label or label, f"{prev_text}\n{text}")
        else:
            merged.append((label, text))
    # A tiny FIRST piece (e.g. a one-line intro) is merged forward.
    if len(merged) > 1 and ntokens(merged[0][1]) < min_tokens:
        label0, text0 = merged.pop(0)
        label1, text1 = merged[0]
        merged[0] = (label0 or label1, f"{text0}\n{text1}")
    return merged


def chunk_section(sv: SectionVersion, max_tokens: int = 350, min_tokens: int = 40) -> list[Chunk]:
    body = sv.text.strip()
    if ntokens(body) <= max_tokens:
        pieces: list[tuple[str | None, str]] = [(None, body)]
    else:
        pieces = []
        for label, t in _split_top_level(body):
            if ntokens(t) <= max_tokens:
                pieces.append((label, t))
                continue
            for sub_label, st in _split_numbered(t, label):
                if ntokens(st) <= max_tokens:
                    pieces.append((sub_label, st))
                else:
                    pieces.extend(_pack_sentences(st, sub_label, max_tokens))
        pieces = _merge_small(pieces, min_tokens, max_tokens)

    chunks: list[Chunk] = []
    for i, (label, text) in enumerate(pieces):
        header = sv.heading if not label else f"{sv.heading} {label}"
        chunks.append(
            Chunk(
                chunk_id=f"{sv.version_id}#{i}",
                version_id=sv.version_id,
                section_id=sv.section_id,
                part=sv.part,
                heading=sv.heading,
                path=list(sv.path),
                text=f"{header}\n{text}",
                valid_from=sv.valid_from,
                valid_to=sv.valid_to,
                chunk_index=i,
                paragraph_label=label,
                fr_citations=list(sv.fr_citations),
            )
        )
    return chunks
