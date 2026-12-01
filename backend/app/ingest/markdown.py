"""Parse knowledge-base markdown into documents, sections and chunks.

Chunking is structure-aware: one chunk per ``##`` section, and sections longer
than ``max_words`` are split on paragraph boundaries with one paragraph of
overlap. Section anchors are stable, so eval labels (``doc_id#anchor``) survive
re-chunking.
"""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from pathlib import Path

import yaml

_FRONT_MATTER = re.compile(r"^---\n(.*?)\n---\n", re.S)
_SECTION = re.compile(r"^## (.+)$", re.M)


def slugify(heading: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", heading.lower()).strip("-")


@dataclass(frozen=True)
class Section:
    anchor: str
    heading: str
    text: str


@dataclass(frozen=True)
class ParsedDocument:
    doc_id: str
    title: str
    category: str
    markdown: str
    intro: str
    sections: list[Section] = field(default_factory=list)

    @property
    def sha256(self) -> str:
        return hashlib.sha256(self.markdown.encode()).hexdigest()


@dataclass(frozen=True)
class ChunkDraft:
    chunk_id: str
    doc_id: str
    section: str
    heading: str
    title: str
    position: int
    content: str

    def embedding_text(self) -> str:
        # Title and heading give short sections enough context to embed well.
        return f"{self.title} - {self.heading}\n{self.content}"


def parse_document(markdown: str, fallback_id: str = "") -> ParsedDocument:
    meta: dict = {}
    body = markdown
    match = _FRONT_MATTER.match(markdown)
    if match:
        meta = yaml.safe_load(match.group(1)) or {}
        body = markdown[match.end() :]
    doc_id = str(meta.get("doc_id") or fallback_id)
    if not doc_id:
        raise ValueError("document has no doc_id")
    title_match = re.search(r"^# (.+)$", body, re.M)
    title = str(meta.get("title") or (title_match.group(1).strip() if title_match else doc_id))

    parts = _SECTION.split(body)
    intro = re.sub(r"^# .+$", "", parts[0], flags=re.M).strip()
    sections: list[Section] = []
    seen: set[str] = set()
    for i in range(1, len(parts), 2):
        heading = parts[i].strip()
        anchor = slugify(heading)
        if anchor in seen:
            raise ValueError(f"{doc_id}: duplicate section anchor {anchor!r}")
        seen.add(anchor)
        sections.append(Section(anchor=anchor, heading=heading, text=parts[i + 1].strip()))
    return ParsedDocument(
        doc_id=doc_id,
        title=title,
        category=str(meta.get("category", "general")),
        markdown=markdown,
        intro=intro,
        sections=sections,
    )


def chunk_document(doc: ParsedDocument, max_words: int = 220) -> list[ChunkDraft]:
    chunks: list[ChunkDraft] = []
    position = 0
    for section in doc.sections:
        text = section.text
        if section is doc.sections[0] and doc.intro:
            text = f"{doc.intro}\n\n{text}"
        windows = _split_paragraphs(text, max_words)
        for n, window in enumerate(windows):
            suffix = "" if len(windows) == 1 else f":{n + 1}"
            chunks.append(
                ChunkDraft(
                    chunk_id=f"{doc.doc_id}#{section.anchor}{suffix}",
                    doc_id=doc.doc_id,
                    section=section.anchor,
                    heading=section.heading,
                    title=doc.title,
                    position=position,
                    content=window,
                )
            )
            position += 1
    return chunks


def _split_paragraphs(text: str, max_words: int) -> list[str]:
    paragraphs = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if sum(len(p.split()) for p in paragraphs) <= max_words:
        return ["\n\n".join(paragraphs)]
    windows: list[list[str]] = [[]]
    words = 0
    for paragraph in paragraphs:
        n = len(paragraph.split())
        if windows[-1] and words + n > max_words:
            overlap = windows[-1][-1]  # carry the previous paragraph for context
            windows.append([overlap])
            words = len(overlap.split())
        windows[-1].append(paragraph)
        words += n
    return ["\n\n".join(w) for w in windows]


def load_corpus(kb_dir: Path) -> list[ParsedDocument]:
    docs = [parse_document(p.read_text(encoding="utf-8"), fallback_id=p.stem) for p in sorted(kb_dir.glob("*.md"))]
    if not docs:
        raise FileNotFoundError(f"no markdown documents in {kb_dir}")
    return docs
