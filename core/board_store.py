"""core/board_store.py — Persistent Smart Blackboard lesson storage & AI context index.

Stores every saved teaching session under ``memory/board_lessons/<lesson_id>/``:
  - lesson.json     (metadata, vector pages, extracted text, AI summary, paths)
  - page_01.png ... (high-DPI rendered board snapshots)
  - <slug>.pdf      (printable multi-page lesson PDF)

Also maintains ``memory/board_lessons/index.json`` so JARVIS can search and recall
taught lessons both at session start (system prompt) and live via the board_lessons tool.
"""
from __future__ import annotations

import json
import re
import shutil
import time
from datetime import datetime
from pathlib import Path
from typing import Any

from core.paths import data as _data_path

BOARD_DIR_NAME = "board_lessons"


def board_root() -> Path:
    """Return the root folder for saved Smart Blackboard lessons."""
    try:
        root = Path(_data_path(BOARD_DIR_NAME))
    except Exception:
        root = Path(__file__).resolve().parents[1] / "memory" / BOARD_DIR_NAME
    root.mkdir(parents=True, exist_ok=True)
    return root


def _index_path(root: Path | None = None) -> Path:
    return (root or board_root()) / "index.json"


def _slug(text: str, fallback: str = "lesson") -> str:
    clean = re.sub(r"[^a-zA-Z0-9]+", "-", str(text or "").strip().lower()).strip("-")
    return clean[:48] or fallback


def new_lesson_id(title: str = "") -> str:
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    return f"{ts}-{_slug(title, 'board')[:24]}"


def _load_index(root: Path | None = None) -> list[dict[str, Any]]:
    path = _index_path(root)
    if not path.is_file():
        return []
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else []
    except Exception:
        return []


def _save_index(entries: list[dict[str, Any]], root: Path | None = None) -> None:
    r = root or board_root()
    path = _index_path(r)
    tmp = path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(entries, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


def extract_plain_text(pages: list[dict[str, Any]]) -> str:
    """Collect typed/AI-written text blocks and shape annotations across pages."""
    lines: list[str] = []
    for idx, page in enumerate(pages, 1):
        p_texts: list[str] = []
        title = str(page.get("title") or "").strip()
        if title:
            p_texts.append(title)
        for item in page.get("texts") or []:
            txt = str(item.get("text") or "").strip()
            if txt:
                p_texts.append(txt)
        ai_note = str(page.get("ai_text") or "").strip()
        if ai_note:
            p_texts.append(ai_note)
        if p_texts:
            lines.append(f"Page {idx}: " + " | ".join(p_texts))
    return "\n".join(lines).strip()


def save_lesson(
    lesson_id: str,
    *,
    title: str,
    subject: str = "",
    grade: str = "",
    pages: list[dict[str, Any]],
    summary: str = "",
    bg_mode: str = "dark",
    png_paths: list[str] | None = None,
    pdf_path: str = "",
    root: Path | None = None,
) -> dict[str, Any]:
    """Persist lesson JSON + update searchable index atomically."""
    r = root or board_root()
    lid = _slug(lesson_id, new_lesson_id(title)) if not re.match(r"^[0-9]{8}-[0-9]{6}-", str(lesson_id or "")) else str(lesson_id)
    folder = r / lid
    folder.mkdir(parents=True, exist_ok=True)
    now_iso = datetime.now().isoformat(timespec="seconds")
    json_path = folder / "lesson.json"

    created_at = now_iso
    if json_path.is_file():
        try:
            old = json.loads(json_path.read_text(encoding="utf-8"))
            created_at = str(old.get("created_at") or now_iso)
            if not summary:
                summary = str(old.get("summary") or "")
        except Exception:
            pass

    text_dump = extract_plain_text(pages)
    stroke_count = sum(len(p.get("strokes") or []) for p in pages)
    shape_count = sum(len(p.get("shapes") or []) for p in pages)

    record: dict[str, Any] = {
        "id": lid,
        "title": str(title or "Untitled Lesson").strip() or "Untitled Lesson",
        "subject": str(subject or "").strip(),
        "grade": str(grade or "").strip(),
        "bg_mode": str(bg_mode or "dark"),
        "created_at": created_at,
        "updated_at": now_iso,
        "page_count": len(pages),
        "stroke_count": stroke_count,
        "shape_count": shape_count,
        "summary": str(summary or "").strip(),
        "extracted_text": text_dump,
        "folder": str(folder),
        "png_paths": list(png_paths or []),
        "pdf_path": str(pdf_path or ""),
        "pages": pages,
    }
    tmp = json_path.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(json_path)

    idx_entry = {
        "id": lid,
        "title": record["title"],
        "subject": record["subject"],
        "grade": record["grade"],
        "created_at": created_at,
        "updated_at": now_iso,
        "page_count": record["page_count"],
        "stroke_count": stroke_count,
        "shape_count": shape_count,
        "summary": record["summary"][:600],
        "extracted_text": text_dump[:1200],
        "folder": str(folder),
        "pdf_path": record["pdf_path"],
        "png_paths": record["png_paths"],
    }
    entries = [e for e in _load_index(r) if e.get("id") != lid]
    entries.insert(0, idx_entry)
    entries.sort(key=lambda e: str(e.get("updated_at") or ""), reverse=True)
    _save_index(entries[:200], r)
    return record


def update_lesson_summary(lesson_id: str, summary: str, page_notes: dict[int, str] | None = None,
                          root: Path | None = None) -> dict[str, Any] | None:
    """Attach AI-extracted OCR/notes summary to an already saved lesson."""
    rec = load_lesson(lesson_id, root=root)
    if not rec:
        return None
    if page_notes:
        for idx, note in page_notes.items():
            if 0 <= idx < len(rec.get("pages") or []):
                rec["pages"][idx]["ai_text"] = str(note or "").strip()
    return save_lesson(
        rec["id"],
        title=rec.get("title", "Untitled Lesson"),
        subject=rec.get("subject", ""),
        grade=rec.get("grade", ""),
        pages=rec.get("pages") or [],
        summary=summary or rec.get("summary", ""),
        bg_mode=rec.get("bg_mode", "dark"),
        png_paths=rec.get("png_paths") or [],
        pdf_path=rec.get("pdf_path", ""),
        root=root,
    )


def list_lessons(query: str = "", limit: int = 50, root: Path | None = None) -> list[dict[str, Any]]:
    q = str(query or "").strip().lower()
    entries = _load_index(root)
    if q:
        entries = [
            e for e in entries
            if q in f"{e.get('title','')} {e.get('subject','')} {e.get('grade','')} {e.get('summary','')} {e.get('extracted_text','')}".lower()
        ]
    return entries[:max(1, limit)]


def load_lesson(lesson_id: str, root: Path | None = None) -> dict[str, Any] | None:
    r = root or board_root()
    path = r / str(lesson_id) / "lesson.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return None


def delete_lesson(lesson_id: str, root: Path | None = None) -> bool:
    r = root or board_root()
    lid = str(lesson_id or "").strip()
    if not lid:
        return False
    folder = (r / lid).resolve()
    try:
        folder.relative_to(r.resolve())
    except ValueError:
        return False
    if folder.is_dir():
        shutil.rmtree(folder, ignore_errors=True)
    entries = [e for e in _load_index(r) if e.get("id") != lid]
    _save_index(entries, r)
    return True


def lesson_folder(lesson_id: str, root: Path | None = None) -> Path:
    r = root or board_root()
    d = r / str(lesson_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def pdf_filename(title: str) -> str:
    return f"{_slug(title, 'lesson')}.pdf"


def format_board_context_for_prompt(limit: int = 5, max_chars: int = 2400,
                                    root: Path | None = None) -> str:
    """Compact prompt block giving JARVIS awareness of recent taught board lessons."""
    entries = list_lessons(limit=limit, root=root)
    if not entries:
        return ""
    lines = [
        "[SAVED SMARTBOARD LESSONS]",
        "These classroom lessons were taught and saved on the Smart Blackboard.",
        "Use the board_lessons tool (list/search/read/latest) when asked for full page details, formulas, or quizzes from them.",
    ]
    used = sum(len(x) + 1 for x in lines)
    for e in entries:
        meta = " • ".join(p for p in (e.get("subject"), e.get("grade"), str(e.get("updated_at") or "")[:10]) if p)
        head = f"- {e.get('title') or 'Untitled'}" + (f" ({meta})" if meta else "")
        head += f" [{e.get('page_count', 1)}p, id={e.get('id')}]"
        body = (e.get("summary") or e.get("extracted_text") or "").replace("\n", " ").strip()
        if len(body) > 360:
            body = body[:357] + "..."
        block = head + (f": {body}" if body else "")
        if used + len(block) + 1 > max_chars:
            break
        lines.append(block)
        used += len(block) + 1
    return "\n".join(lines) + "\n\n"


def format_lesson_detail(rec: dict[str, Any]) -> str:
    """Human/LLM-readable view of a saved Smart Blackboard lesson."""
    meta = " | ".join(
        p for p in (
            f"Subject: {rec['subject']}" if rec.get("subject") else "",
            f"Grade: {rec['grade']}" if rec.get("grade") else "",
            f"Pages: {rec.get('page_count', 1)}",
            f"Updated: {rec.get('updated_at', '')}",
        ) if p
    )
    parts = [f"Lesson: {rec.get('title', 'Untitled Lesson')} (id={rec.get('id', '')})"]
    if meta:
        parts.append(meta)
    if rec.get("summary"):
        parts.append(f"\nSummary:\n{rec['summary']}")
    if rec.get("extracted_text"):
        parts.append(f"\nBoard text & notes:\n{rec['extracted_text']}")
    if rec.get("pdf_path"):
        parts.append(f"\nPDF: {rec['pdf_path']}")
    if rec.get("folder"):
        parts.append(f"Folder: {rec['folder']}")
    return "\n".join(parts)
