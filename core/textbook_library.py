"""core/textbook_library.py — Markdown-first Syllabus & Textbook Library.

Stores every imported syllabus or textbook chapter as clean, human-readable
Markdown (`.md`) under `memory/library/<board>/<grade>/<subject>/`, while
accepting `.pdf`, `.md`, and `.txt` uploads:
  - PDFs are converted once via PyMuPDF (with font-size heading detection,
    running header/footer stripping, and honest scanned-page warnings) into
    an editable `.md` draft so teachers can glance at formulas before saving.
  - Headings (`# Chapter`, `## Topic`, `- Subtopic`) sync directly into
    `core.school_hub.syllabus_topics` for automatic pacing & next-topic alerts.
  - `get_teaching_context()` returns only the compact matching section snippet
    so Veridic stays strictly grounded in the school's own book without
    dumping entire textbooks into LLM prompts.
"""
from __future__ import annotations

import io
import re
import sys
import threading
from collections import Counter
from datetime import datetime
from pathlib import Path
from typing import Any

_LOCK = threading.RLock()
_ROOT_OVERRIDE: Path | None = None
_SKIP_TOPIC_TITLES = {
    "table of contents", "contents", "preface", "acknowledgements",
    "acknowledgments", "references", "bibliography", "index", "notes",
    "answer key", "answers", "key",
}


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def get_library_root() -> Path:
    if _ROOT_OVERRIDE is not None:
        _ROOT_OVERRIDE.mkdir(parents=True, exist_ok=True)
        return _ROOT_OVERRIDE
    p = _base_dir() / "memory" / "library"
    p.mkdir(parents=True, exist_ok=True)
    return p


def set_library_root(path: Path | str | None) -> None:
    """Override the library folder (primarily for isolated tests)."""
    global _ROOT_OVERRIDE
    _ROOT_OVERRIDE = Path(path) if path is not None else None
    if _ROOT_OVERRIDE is not None:
        _ROOT_OVERRIDE.mkdir(parents=True, exist_ok=True)


def _safe_seg(value: str, fallback: str = "General") -> str:
    s = re.sub(r"[^A-Za-z0-9._-]+", "_", str(value or "").strip()).strip("._-")
    return s[:64] if s else fallback


def _safe_filename(name: str, chapter_no: int | None = None, doc_type: str = "chapter") -> str:
    if doc_type == "syllabus":
        return "syllabus.md"
    stem = Path(str(name or "chapter")).stem
    slug = re.sub(r"[^a-z0-9]+", "_", stem.lower()).strip("_")[:56] or "chapter"
    if chapter_no is not None and chapter_no > 0 and not re.match(r"^ch\d+", slug):
        return f"ch{int(chapter_no):02d}_{slug}.md"
    return f"{slug}.md"


def _resolve_safe_relpath(rel_path: str) -> Path:
    root = get_library_root().resolve()
    raw = str(rel_path or "").strip().replace("\\", "/")
    if not raw or raw.startswith("/") or ".." in raw.split("/"):
        raise ValueError("Invalid library path.")
    target = (root / raw).resolve()
    if not str(target).startswith(str(root)):
        raise ValueError("Library path escapes library root.")
    return target


def _normalize_grade_label(grade: str) -> str:
    s = str(grade or "").strip()
    m = re.search(r"(\d{1,2})", s)
    return f"Grade {m.group(1)}" if m else (s or "General")


# ── Frontmatter ─────────────────────────────────────────────────────────────

def _split_frontmatter(md_text: str) -> tuple[dict[str, str], str]:
    txt = str(md_text or "").replace("\r\n", "\n")
    if not txt.startswith("---\n"):
        return {}, txt
    end = txt.find("\n---\n", 4)
    if end < 0:
        return {}, txt
    meta: dict[str, str] = {}
    for line in txt[4:end].splitlines():
        if ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    return meta, txt[end + 5:].lstrip("\n")


def _join_frontmatter(meta: dict[str, Any], body: str) -> str:
    lines = ["---"]
    for k in ("board", "grade", "subject", "doc_type", "chapter_no", "chapter", "source_file", "updated_at"):
        val = meta.get(k)
        if val is not None and str(val).strip() != "":
            lines.append(f"{k}: {str(val).strip()}")
    lines.append("---")
    return "\n".join(lines) + "\n\n" + str(body or "").strip() + "\n"


# ── PDF / MD / TXT Extraction ───────────────────────────────────────────────

def _clean_pdf_line(s: str) -> str:
    t = str(s or "").replace("\u00a0", " ")
    for src, dst in (
        ("ﬁ", "fi"), ("ﬂ", "fl"), ("ﬀ", "ff"), ("ﬃ", "ffi"), ("ﬄ", "ffl"),
        ("−", "-"), ("–", "-"), ("—", "-"), ("“", '"'), ("”", '"'), ("’", "'"),
    ):
        t = t.replace(src, dst)
    return re.sub(r"[ \t]+", " ", t).strip()


def _extract_pdf_pymupdf(raw_bytes: bytes) -> tuple[str, int, list[str]]:
    import pymupdf

    warnings: list[str] = []
    doc = pymupdf.open(stream=raw_bytes, filetype="pdf")
    try:
        page_count = len(doc)
        if page_count == 0:
            return "", 0, ["PDF contains no pages."]

        font_sizes: list[float] = []
        raw_pages: list[list[tuple[float, bool, str]]] = []
        line_counts: Counter[str] = Counter()

        for p_idx, page in enumerate(doc):
            d = page.get_text("dict")
            page_lines: list[tuple[float, bool, str]] = []
            seen_on_page: set[str] = set()
            for blk in d.get("blocks", []):
                if blk.get("type") != 0:
                    continue
                for ln in blk.get("lines", []):
                    spans = ln.get("spans", [])
                    if not spans:
                        continue
                    text = _clean_pdf_line("".join(sp.get("text", "") for sp in spans))
                    if not text:
                        continue
                    max_sz = max(float(sp.get("size", 11.0)) for sp in spans)
                    is_bold = any(bool(sp.get("flags", 0) & 16) for sp in spans)
                    page_lines.append((max_sz, is_bold, text))
                    font_sizes.append(round(max_sz, 1))
                    if len(text) <= 80 and text.lower() not in seen_on_page:
                        seen_on_page.add(text.lower())
                        line_counts[text.lower()] += 1
            if sum(len(t) for _, _, t in page_lines) < 25:
                warnings.append(f"Page {p_idx + 1} has very little text (may be scanned/image-only).")
            raw_pages.append(page_lines)

        if not font_sizes:
            return "", page_count, warnings or ["No extractable text found in PDF."]

        # Median body size for heading detection
        sorted_sz = sorted(font_sizes)
        body_sz = sorted_sz[len(sorted_sz) // 2]
        # Running headers/footers appearing on >= 3 pages (and >= 40% of pages)
        min_rep = max(3, int(page_count * 0.4)) if page_count >= 3 else 999
        repeated = {txt for txt, cnt in line_counts.items() if cnt >= min_rep}

        md_blocks: list[str] = []
        for p_idx, page_lines in enumerate(raw_pages):
            if page_count > 1:
                md_blocks.append(f"<!-- page {p_idx + 1} -->")
            for sz, is_bold, text in page_lines:
                if text.lower() in repeated:
                    continue
                if re.fullmatch(r"\d{1,4}", text):
                    continue
                if sz >= body_sz * 1.38 and len(text) <= 100:
                    md_blocks.append(f"\n# {text}\n")
                elif (sz >= body_sz * 1.15 or (is_bold and re.match(r"^\d+\.\d+\s+", text))) and len(text) <= 110:
                    md_blocks.append(f"\n## {text}\n")
                elif is_bold and re.match(r"^(?:example|exercise|activity|summary|theorem|note)\b", text, re.I) and len(text) <= 80:
                    md_blocks.append(f"\n### {text}\n")
                elif re.match(r"^[•●▪]\s*", text):
                    md_blocks.append(f"- {re.sub(r'^[•●▪]\s*', '', text)}")
                else:
                    md_blocks.append(text)
        md = re.sub(r"\n{3,}", "\n\n", "\n".join(md_blocks)).strip()
        return md, page_count, warnings
    finally:
        doc.close()


def _extract_pdf_pypdf(raw_bytes: bytes) -> tuple[str, int, list[str]]:
    from pypdf import PdfReader

    reader = PdfReader(io.BytesIO(raw_bytes))
    warnings: list[str] = []
    parts: list[str] = []
    for i, page in enumerate(reader.pages):
        txt = _clean_pdf_line(page.extract_text() or "")
        if len(txt) < 25:
            warnings.append(f"Page {i + 1} has very little text (may be scanned/image-only).")
        if len(reader.pages) > 1:
            parts.append(f"<!-- page {i + 1} -->")
        if txt:
            parts.append(txt)
    return "\n\n".join(parts).strip(), len(reader.pages), warnings


def _refine_markdown_with_gemini(raw_md: str, board: str, grade: str, subject: str,
                                 chapter: str) -> tuple[str | None, str]:
    try:
        from core import gemini
        sample = raw_md[:18000]
        prompt = (
            "Clean up this extracted school textbook/syllabus text into well-structured Markdown.\n"
            f"Board: {board} | Grade: {grade} | Subject: {subject} | Chapter: {chapter or 'infer'}\n"
            "RULES:\n"
            "- Preserve ALL actual definitions, formulas, examples, and exercise questions faithfully.\n"
            "- Do NOT invent missing content or add extra chapters.\n"
            "- Use `#` for the chapter title, `##` for numbered/main topics, `###` for Examples/Exercises, and `-` for bullets.\n"
            "- Write math cleanly using ASCII powers like `ax^2 + bx + c = 0`, `sqrt(...)`, `+/-`, `!=`.\n"
            "- Return ONLY the clean Markdown body (no code fences, no commentary)."
        )
        out = gemini.text(prompt + "\n\nSOURCE TEXT:\n" + sample)
        cleaned = str(out or "").strip()
        if cleaned.startswith("```"):
            cleaned = re.sub(r"^```[a-zA-Z]*\n|\n```$", "", cleaned).strip()
        if len(cleaned) >= max(40, int(len(sample) * 0.25)):
            return cleaned, ""
        return None, "AI cleanup returned too little text; kept direct PDF extraction."
    except Exception as exc:
        return None, f"AI cleanup skipped ({type(exc).__name__}: {exc}); kept direct PDF extraction."


def extract_document_to_markdown(
    filename: str,
    raw_bytes: bytes,
    *,
    board: str = "NCERT",
    grade: str = "Grade 10",
    subject: str = "",
    chapter: str = "",
    doc_type: str = "chapter",
    refine_with_ai: bool = False,
) -> dict[str, Any]:
    """Convert an uploaded `.pdf`, `.md`, or `.txt` into an editable Markdown draft."""
    ext = Path(str(filename or "doc.md")).suffix.lower()
    warnings: list[str] = []
    page_count = 1
    method = "direct_text"

    if ext == ".pdf":
        try:
            body, page_count, pdf_warns = _extract_pdf_pymupdf(raw_bytes)
            method = "pymupdf"
            warnings.extend(pdf_warns)
        except Exception as exc:
            try:
                body, page_count, pdf_warns = _extract_pdf_pypdf(raw_bytes)
                method = "pypdf"
                warnings.extend(pdf_warns)
                warnings.append(f"PyMuPDF fallback ({type(exc).__name__}).")
            except Exception as exc2:
                return {"ok": False, "error": f"Could not read PDF: {exc2}"}
        if refine_with_ai and body:
            refined, ai_warn = _refine_markdown_with_gemini(body, board, grade, subject, chapter)
            if refined:
                body = refined
                method = f"{method}+gemini"
            elif ai_warn:
                warnings.append(ai_warn)
    else:
        try:
            body = raw_bytes.decode("utf-8")
        except UnicodeDecodeError:
            body = raw_bytes.decode("latin-1", errors="replace")
        meta_in, stripped_body = _split_frontmatter(body)
        if meta_in:
            chapter = chapter or meta_in.get("chapter", "")
            subject = subject or meta_in.get("subject", "")
            grade = grade or meta_in.get("grade", "")
            board = board or meta_in.get("board", "")
            body = stripped_body
        if ext == ".txt" and not re.search(r"^#{1,3}\s+", body, re.M):
            head = chapter or Path(filename).stem.replace("_", " ").title()
            body = f"# {head}\n\n{body.strip()}"

    body = body.strip()
    if not body:
        return {"ok": False, "error": "No readable text found in the uploaded file.", "warnings": warnings}

    parsed_topics = parse_topics_from_markdown(body, chapter_fallback=chapter or Path(filename).stem)
    inferred_chapter = chapter or (parsed_topics[0]["chapter"] if parsed_topics else Path(filename).stem.replace("_", " ").title())
    ch_no_m = re.search(r"(?:ch(?:apter)?\s*[_\-]?\s*)(\d{1,2})", f"{filename} {inferred_chapter}", re.I)
    ch_no = int(ch_no_m.group(1)) if ch_no_m else None

    if ext == ".pdf":
        warnings.append("Quick check recommended: verify math powers, roots, and fractions before saving.")

    return {
        "ok": True,
        "markdown": body,
        "suggested_filename": _safe_filename(filename, chapter_no=ch_no, doc_type=doc_type),
        "chapter": inferred_chapter,
        "chapter_no": ch_no,
        "doc_type": doc_type,
        "topics": parsed_topics,
        "page_count": page_count,
        "method": method,
        "warnings": warnings,
    }


# ── Topic Parsing & School Hub Sync ─────────────────────────────────────────

def parse_topics_from_markdown(md_text: str, chapter_fallback: str = "") -> list[dict[str, Any]]:
    """Extract ordered syllabus topics from `# Chapter` / `## Topic` / `- Subtopic` headings."""
    _, body = _split_frontmatter(md_text)
    current_chapter = str(chapter_fallback or "").strip()
    topics: list[dict[str, Any]] = []
    cur_topic: dict[str, Any] | None = None
    in_exercise = False

    for raw_ln in body.splitlines():
        s = raw_ln.strip()
        if not s or s.startswith("<!--"):
            continue
        m_h1 = re.match(r"^#\s+(.+)$", s)
        if m_h1:
            current_chapter = m_h1.group(1).strip()
            cur_topic = None
            in_exercise = False
            continue
        m_h2 = re.match(r"^##\s+(.+)$", s)
        if m_h2:
            title = m_h2.group(1).strip()
            low = title.lower()
            if low in _SKIP_TOPIC_TITLES:
                cur_topic = None
                in_exercise = False
                continue
            in_exercise = low.startswith(("exercise", "questions", "worksheet"))
            cur_topic = {
                "chapter": current_chapter,
                "topic_title": title,
                "subtopics": [],
            }
            topics.append(cur_topic)
            continue
        m_h3 = re.match(r"^###\s+(.+)$", s)
        if m_h3 and cur_topic is not None and not in_exercise:
            sub = m_h3.group(1).strip()
            if sub.lower() not in _SKIP_TOPIC_TITLES:
                cur_topic["subtopics"].append(sub)
            continue
        m_bul = re.match(r"^[-*]\s+(.+)$", s)
        if m_bul and cur_topic is not None and not in_exercise and len(cur_topic["subtopics"]) < 12:
            item = m_bul.group(1).strip()
            if len(item) <= 90:
                cur_topic["subtopics"].append(item)

    # Fallback: plain numbered lines (e.g. simple pasted syllabus outline)
    if not topics:
        for raw_ln in body.splitlines():
            m_num = re.match(r"^\d{1,2}[.)]\s+(.+)$", raw_ln.strip())
            if m_num:
                title = m_num.group(1).strip()
                if title and title.lower() not in _SKIP_TOPIC_TITLES:
                    topics.append({"chapter": current_chapter, "topic_title": title, "subtopics": []})

    for idx, t in enumerate(topics, start=1):
        t["seq"] = idx
    return topics


def save_markdown_doc(
    markdown: str,
    *,
    board: str = "NCERT",
    grade: str = "Grade 10",
    subject: str = "General",
    filename: str = "",
    chapter: str = "",
    chapter_no: int | None = None,
    doc_type: str = "chapter",
    source_file: str = "",
    sync_syllabus: bool = True,
) -> dict[str, Any]:
    """Save clean Markdown atomically under `memory/library/<board>/<grade>/<subject>/`."""
    _, body = _split_frontmatter(markdown)
    if not body.strip():
        raise ValueError("Markdown content cannot be empty.")
    clean_board = _safe_seg(board or "NCERT", "NCERT")
    clean_grade_lbl = _normalize_grade_label(grade)
    clean_grade_dir = _safe_seg(clean_grade_lbl, "Grade_10")
    clean_subj_lbl = str(subject or "General").strip() or "General"
    clean_subj_dir = _safe_seg(clean_subj_lbl, "General")
    dt = "syllabus" if str(doc_type).lower() == "syllabus" else "chapter"

    fname = _safe_filename(filename or chapter or dt, chapter_no=chapter_no, doc_type=dt)
    folder = get_library_root() / clean_board / clean_grade_dir / clean_subj_dir
    with _LOCK:
        folder.mkdir(parents=True, exist_ok=True)
        out = folder / fname
        meta = {
            "board": clean_board,
            "grade": clean_grade_lbl,
            "subject": clean_subj_lbl,
            "doc_type": dt,
            "chapter_no": chapter_no or "",
            "chapter": chapter or Path(fname).stem.replace("_", " ").title(),
            "source_file": source_file or "",
            "updated_at": datetime.now().isoformat(timespec="seconds"),
        }
        full_md = _join_frontmatter(meta, body)
        tmp = out.with_suffix(".md.tmp")
        tmp.write_text(full_md, encoding="utf-8")
        tmp.replace(out)

    rel_path = out.resolve().relative_to(get_library_root().resolve()).as_posix()
    parsed = parse_topics_from_markdown(body, chapter_fallback=meta["chapter"])
    synced = 0
    if sync_syllabus and parsed:
        synced = sync_library_to_syllabus(board=clean_board, grade=clean_grade_lbl, subject=clean_subj_lbl)

    return {
        "rel_path": rel_path,
        "board": clean_board,
        "grade": clean_grade_lbl,
        "subject": clean_subj_lbl,
        "doc_type": dt,
        "chapter": meta["chapter"],
        "chapter_no": chapter_no,
        "topic_count": len(parsed),
        "synced_topics": synced,
        "bytes": out.stat().st_size,
    }


def list_library(board: str = "", grade: str = "", subject: str = "") -> list[dict[str, Any]]:
    root = get_library_root().resolve()
    out: list[dict[str, Any]] = []
    b_f = board.strip().lower()
    g_f = _normalize_grade_label(grade).lower() if grade.strip() else ""
    s_f = subject.strip().lower()
    for p in sorted(root.rglob("*.md")):
        try:
            txt = p.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        meta, body = _split_frontmatter(txt)
        parts = p.resolve().relative_to(root).parts
        rec_board = meta.get("board") or (parts[0] if len(parts) > 0 else "")
        rec_grade = meta.get("grade") or (parts[1].replace("_", " ") if len(parts) > 1 else "")
        rec_subj = meta.get("subject") or (parts[2].replace("_", " ") if len(parts) > 2 else "")
        if b_f and rec_board.lower() != b_f:
            continue
        if g_f and _normalize_grade_label(rec_grade).lower() != g_f:
            continue
        if s_f and rec_subj.lower() != s_f:
            continue
        topics = parse_topics_from_markdown(body, chapter_fallback=meta.get("chapter") or p.stem)
        ch_no = int(meta["chapter_no"]) if str(meta.get("chapter_no", "")).isdigit() else 999
        out.append({
            "rel_path": p.resolve().relative_to(root).as_posix(),
            "filename": p.name,
            "board": rec_board,
            "grade": rec_grade,
            "subject": rec_subj,
            "doc_type": meta.get("doc_type") or ("syllabus" if p.name == "syllabus.md" else "chapter"),
            "chapter": meta.get("chapter") or p.stem,
            "chapter_no": None if ch_no == 999 else ch_no,
            "source_file": meta.get("source_file", ""),
            "updated_at": meta.get("updated_at", ""),
            "topic_count": len(topics),
            "bytes": p.stat().st_size,
        })
    return out


def read_chapter(rel_path: str) -> dict[str, Any]:
    p = _resolve_safe_relpath(rel_path)
    if not p.is_file():
        raise FileNotFoundError(f"Library document not found: {rel_path}")
    txt = p.read_text(encoding="utf-8", errors="replace")
    meta, body = _split_frontmatter(txt)
    return {
        "rel_path": rel_path.replace("\\", "/"),
        "meta": meta,
        "markdown": body,
        "raw": txt,
        "topics": parse_topics_from_markdown(body, chapter_fallback=meta.get("chapter") or p.stem),
    }


def delete_chapter(rel_path: str) -> bool:
    p = _resolve_safe_relpath(rel_path)
    if not p.is_file():
        return False
    p.unlink()
    return True


def sync_library_to_syllabus(board: str = "", grade: str = "", subject: str = "") -> int:
    """Push ordered topics from `syllabus.md` (preferred) or chapter headings into SQLite `syllabus_topics`."""
    from core import school_hub

    docs = list_library(board=board, grade=grade, subject=subject)
    groups: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for d in docs:
        key = (d["board"], _normalize_grade_label(d["grade"]), d["subject"])
        groups.setdefault(key, []).append(d)

    total = 0
    for (_b, grd, subj), items in groups.items():
        syl = [it for it in items if it["doc_type"] == "syllabus"]
        ordered_sources = syl if syl else sorted(items, key=lambda x: (x["chapter_no"] or 999, x["filename"]))
        seq = 0
        for src in ordered_sources:
            doc = read_chapter(src["rel_path"])
            for t in doc["topics"]:
                seq += 1
                school_hub.upsert_syllabus_topic(
                    grade=grd,
                    subject=subj,
                    seq=seq,
                    topic_title=t["topic_title"],
                    chapter=t.get("chapter") or src.get("chapter") or "",
                    subtopics=t.get("subtopics") or [],
                )
                total += 1
    return total


# ── Focused Section Retrieval (No Whole-Book Prompt Dumps) ──────────────────

def _split_sections(md_text: str) -> list[dict[str, str]]:
    _, body = _split_frontmatter(md_text)
    sections: list[dict[str, str]] = []
    chapter = ""
    heading = "Overview"
    buf: list[str] = []

    def _flush() -> None:
        txt = "\n".join(buf).strip()
        if txt:
            sections.append({"chapter": chapter, "heading": heading, "content": txt})

    for ln in body.splitlines():
        m1 = re.match(r"^#\s+(.+)$", ln.strip())
        if m1:
            _flush()
            buf.clear()
            chapter = m1.group(1).strip()
            heading = chapter
            continue
        m2 = re.match(r"^##\s+(.+)$", ln.strip())
        if m2:
            _flush()
            buf.clear()
            heading = m2.group(1).strip()
            continue
        buf.append(ln)
    _flush()
    return sections


def search_library(
    query: str,
    *,
    board: str = "",
    grade: str = "",
    subject: str = "",
    limit: int = 5,
) -> list[dict[str, Any]]:
    q = str(query or "").strip().lower()
    q_tokens = set(re.findall(r"[a-z0-9]{2,}", q))
    if not q or not q_tokens:
        return []
    hits: list[dict[str, Any]] = []
    for doc_meta in list_library(board=board, grade=grade, subject=subject):
        try:
            doc = read_chapter(doc_meta["rel_path"])
        except Exception:
            continue
        for sec in _split_sections(doc["raw"]):
            hay = f"{sec['chapter']} {sec['heading']} {sec['content']}".lower()
            s_tokens = set(re.findall(r"[a-z0-9]{2,}", hay))
            overlap = len(q_tokens & s_tokens)
            if overlap == 0:
                continue
            phrase_bonus = 4 if q in hay else 0
            heading_bonus = 2 * len(q_tokens & set(re.findall(r"[a-z0-9]{2,}", f"{sec['chapter']} {sec['heading']}".lower())))
            score = overlap + phrase_bonus + heading_bonus
            snippet = sec["content"][:520].strip()
            hits.append({
                "score": score,
                "rel_path": doc_meta["rel_path"],
                "board": doc_meta["board"],
                "grade": doc_meta["grade"],
                "subject": doc_meta["subject"],
                "chapter": sec["chapter"] or doc_meta["chapter"],
                "heading": sec["heading"],
                "snippet": snippet,
            })
    hits.sort(key=lambda h: h["score"], reverse=True)
    return hits[:max(1, min(15, int(limit or 5)))]


def get_teaching_context(
    topic: str,
    *,
    grade: str = "",
    subject: str = "",
    board: str = "",
    max_chars: int = 2200,
) -> str:
    """Return a compact, grounded textbook excerpt for `live_teacher` or quiz generation."""
    hits = search_library(topic, board=board, grade=grade, subject=subject, limit=3)
    if not hits:
        return ""
    parts: list[str] = []
    used = 0
    for h in hits:
        chunk = f"[{h['board']} {h['grade']} {h['subject']} — {h['chapter']} / {h['heading']}]\n{h['snippet']}"
        if used + len(chunk) > max_chars and parts:
            break
        parts.append(chunk)
        used += len(chunk) + 2
    return "\n\n".join(parts)[:max_chars]
