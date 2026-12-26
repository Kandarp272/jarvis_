"""core/timetable_excel.py — Canonical `.xlsx` / `.xls` Timetable Template & Drop-In Folder Sync.

Folder: `repo/memory/timetable_imports/`
  - Ships `Veridic_Timetable_Template.xlsx` (4 styled sheets: `Timetable`,
    `Teachers`, `Sections`, `Instructions`) with dropdown validations,
    frozen headers, and clear example rows.
  - Any user `.xlsx` or `.xls` workbook dropped into that folder (excluding
    Excel `~$` lock files and the untouched `Veridic_Timetable_Template.xlsx`
    sample) is parsed safely into `core.school_hub` SQLite tables with
    SHA-256 fingerprint dedup so re-saving updates cleanly without duplicates.
"""
from __future__ import annotations

import hashlib
import io
import json
import re
import sys
import threading
from datetime import date, datetime, time as dt_time
from pathlib import Path
from typing import Any

TEMPLATE_FILENAME = "Veridic_Timetable_Template.xlsx"
_LOCK = threading.RLock()
_FOLDER_OVERRIDE: Path | None = None
_STATE_FILENAME = ".sync_state.json"

TIMETABLE_HEADERS = [
    "Day",
    "Start Time",
    "End Time",
    "Section",
    "Grade",
    "Subject",
    "Teacher",
    "Room",
    "Alert Min Before",
    "Enabled",
]
TEACHER_HEADERS = [
    "Teacher Name",
    "Private Telegram Chat ID",
    "Subjects",
    "Active",
]
SECTION_HEADERS = [
    "Section",
    "Grade",
    "Class Group Chat ID",
    "Active",
]


def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent


def get_import_folder() -> Path:
    if _FOLDER_OVERRIDE is not None:
        _FOLDER_OVERRIDE.mkdir(parents=True, exist_ok=True)
        return _FOLDER_OVERRIDE
    p = _base_dir() / "memory" / "timetable_imports"
    p.mkdir(parents=True, exist_ok=True)
    return p


def set_import_folder(path: Path | str | None) -> None:
    """Override the timetable drop-in folder (primarily for isolated tests)."""
    global _FOLDER_OVERRIDE
    _FOLDER_OVERRIDE = Path(path) if path is not None else None
    if _FOLDER_OVERRIDE is not None:
        _FOLDER_OVERRIDE.mkdir(parents=True, exist_ok=True)


# ── Value Normalization Helpers ─────────────────────────────────────────────

def _norm_header(h: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "_", str(h or "").strip().lower()).strip("_")


def _cell_time_str(val: Any) -> str:
    if val is None or val == "":
        return ""
    if isinstance(val, datetime):
        return f"{val.hour:02d}:{val.minute:02d}"
    if isinstance(val, dt_time):
        return f"{val.hour:02d}:{val.minute:02d}"
    if isinstance(val, (int, float)):
        # Excel stores time-of-day as fraction of 24h day (e.g. 0.375 -> 09:00)
        frac = float(val) % 1.0
        total_min = int(round(frac * 24 * 60)) % (24 * 60)
        return f"{total_min // 60:02d}:{total_min % 60:02d}"
    return str(val).strip()


def _cell_bool(val: Any, default: bool = True) -> bool:
    if val is None or val == "":
        return default
    if isinstance(val, bool):
        return val
    s = str(val).strip().lower()
    if s in ("no", "false", "0", "n", "off", "disabled", "inactive"):
        return False
    if s in ("yes", "true", "1", "y", "on", "enabled", "active"):
        return True
    return default


def _cell_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, float) and val.is_integer():
        return str(int(val))
    return str(val).strip()


def _sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with p.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


# ── Canonical Excel Template Generator ──────────────────────────────────────

def generate_timetable_template(out_path: Path | str | None = None, *, overwrite: bool = True) -> Path:
    """Create the styled 4-sheet `Veridic_Timetable_Template.xlsx` workbook."""
    import openpyxl
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter
    from openpyxl.worksheet.datavalidation import DataValidation

    target = Path(out_path) if out_path is not None else (get_import_folder() / TEMPLATE_FILENAME)
    if target.is_file() and not overwrite:
        return target
    target.parent.mkdir(parents=True, exist_ok=True)

    wb = openpyxl.Workbook()

    # Palette (dark editorial Veridic style for Excel headers)
    hdr_fill = PatternFill("solid", fgColor="1E293B")
    sub_fill = PatternFill("solid", fgColor="EEF2F6")
    accent_fill = PatternFill("solid", fgColor="DBEAFE")
    hdr_font = Font(name="Calibri", size=11, bold=True, color="FFFFFF")
    body_font = Font(name="Calibri", size=11, color="111827")
    note_font = Font(name="Calibri", size=10, italic=True, color="4B5563")
    title_font = Font(name="Calibri", size=15, bold=True, color="0F172A")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    def _style_table(ws, headers: list[str], rows: list[list[Any]], widths: list[int]) -> None:
        ws.append(headers)
        for col_idx, _ in enumerate(headers, start=1):
            c = ws.cell(row=1, column=col_idx)
            c.fill = hdr_fill
            c.font = hdr_font
            c.alignment = Alignment(horizontal="center", vertical="center")
            c.border = border
        ws.row_dimensions[1].height = 28

        for r_idx, r_data in enumerate(rows, start=2):
            ws.append(r_data)
            fill = sub_fill if r_idx % 2 == 1 else None
            for col_idx in range(1, len(headers) + 1):
                c = ws.cell(row=r_idx, column=col_idx)
                c.font = body_font
                c.border = border
                c.alignment = Alignment(
                    horizontal="center" if col_idx in (1, 2, 3, 4, 5, 8, 9, 10) else "left",
                    vertical="center",
                )
                if fill is not None:
                    c.fill = fill
            ws.row_dimensions[r_idx].height = 22

        for col_idx, w in enumerate(widths, start=1):
            ws.column_dimensions[get_column_letter(col_idx)].width = w
        ws.freeze_panes = "A2"
        ws.auto_filter.ref = f"A1:{get_column_letter(len(headers))}{max(2, len(rows) + 1)}"

    # Sheet 1: Timetable
    ws_tt = wb.active
    ws_tt.title = "Timetable"
    sample_tt = [
        ["Mon,Wed,Fri", "08:30", "09:15", "10-A", "Grade 10", "Mathematics", "Mr. Sharma", "201", 5, "Yes"],
        ["Mon,Wed,Fri", "09:20", "10:05", "10-B", "Grade 10", "Mathematics", "Mr. Sharma", "204", 5, "Yes"],
        ["Tue,Thu,Sat", "08:30", "09:15", "10-A", "Grade 10", "Physics", "Ms. Patel", "Lab 1", 5, "Yes"],
        ["Tue,Thu,Sat", "10:15", "11:00", "9-A", "Grade 9", "Science", "Dr. Rao", "108", 5, "Yes"],
        ["Mon-Fri", "11:15", "12:00", "10-B", "Grade 10", "English", "Mrs. Verma", "204", 5, "Yes"],
    ]
    _style_table(ws_tt, TIMETABLE_HEADERS, sample_tt, [16, 12, 12, 11, 12, 18, 18, 11, 17, 10])
    # Format time columns explicitly as text so Excel keeps HH:MM clean
    for row_i in range(2, 120):
        ws_tt.cell(row=row_i, column=2).number_format = "@"
        ws_tt.cell(row=row_i, column=3).number_format = "@"

    dv_enabled = DataValidation(type="list", formula1='"Yes,No"', allow_blank=True)
    ws_tt.add_data_validation(dv_enabled)
    dv_enabled.add("J2:J300")

    dv_lead = DataValidation(type="list", formula1='"0,5,10,15,20,30"', allow_blank=True)
    ws_tt.add_data_validation(dv_lead)
    dv_lead.add("I2:I300")

    dv_day = DataValidation(
        type="list",
        formula1='"Mon,Tue,Wed,Thu,Fri,Sat,Sun,Mon-Fri,Mon-Sat,daily,Mon,Wed,Fri,Tue,Thu,Sat"',
        allow_blank=True,
    )
    dv_day.errorStyle = "information"
    ws_tt.add_data_validation(dv_day)
    dv_day.add("A2:A300")

    # Sheet 2: Teachers
    ws_t = wb.create_sheet("Teachers")
    sample_t = [
        ["Mr. Sharma", "", "Mathematics", "Yes"],
        ["Ms. Patel", "", "Physics, Mathematics", "Yes"],
        ["Dr. Rao", "", "Science, Chemistry", "Yes"],
        ["Mrs. Verma", "", "English", "Yes"],
    ]
    _style_table(ws_t, TEACHER_HEADERS, sample_t, [22, 26, 28, 10])
    for row_i in range(2, 120):
        ws_t.cell(row=row_i, column=2).number_format = "@"
    ws_t.add_data_validation(DataValidation(type="list", formula1='"Yes,No"', allow_blank=True))
    ws_t.data_validations.dataValidation[0].add("D2:D200")

    # Sheet 3: Sections
    ws_s = wb.create_sheet("Sections")
    sample_s = [
        ["10-A", "Grade 10", "", "Yes"],
        ["10-B", "Grade 10", "", "Yes"],
        ["9-A", "Grade 9", "", "Yes"],
    ]
    _style_table(ws_s, SECTION_HEADERS, sample_s, [14, 14, 28, 10])
    for row_i in range(2, 120):
        ws_s.cell(row=row_i, column=3).number_format = "@"
    ws_s.add_data_validation(DataValidation(type="list", formula1='"Yes,No"', allow_blank=True))
    ws_s.data_validations.dataValidation[0].add("D2:D200")

    # Sheet 4: Instructions
    ws_i = wb.create_sheet("Instructions")
    ws_i.column_dimensions["A"].width = 24
    ws_i.column_dimensions["B"].width = 88
    ws_i["A1"] = "Veridic 1.0 — Official Timetable Workbook Format"
    ws_i["A1"].font = title_font
    ws_i.merge_cells("A1:B1")
    ws_i.row_dimensions[1].height = 30

    guide = [
        ("How to use", "1. Copy or rename this file (e.g. school_timetable.xlsx) inside memory/timetable_imports/."),
        ("Why rename?", "Veridic intentionally skips the untouched Veridic_Timetable_Template.xlsx so sample rows never pollute your live schedule."),
        ("Supported formats", ".xlsx (recommended) and legacy .xls (if xlrd is installed). Save directly in memory/timetable_imports/."),
        ("Auto-sync", "Veridic checks the folder automatically and imports new or edited workbooks without creating duplicate periods."),
        ("Day column", "Use Mon, Tue, Wed, Thu, Fri, Sat, Sun, Mon-Fri, Mon-Sat, daily, or comma lists like Mon,Wed,Fri."),
        ("Time columns", "Use 24-hour HH:MM format (e.g. 08:30, 13:15). End Time is optional (defaults to Start Time + 45 min)."),
        ("Section & Grade", "Track each class section separately (e.g. 10-A vs 10-B) so lecture progress never mixes between rooms."),
        ("Teachers sheet", "Add each teacher's PRIVATE Telegram Chat ID here so pre-lecture briefs & check-ins go only to them."),
        ("Sections sheet", "Add the student CLASS GROUP Chat ID here (kept strictly separate from private teacher DMs)."),
        ("Alert Min Before", "Minutes before the bell to send the Walk-In Brief (default 5)."),
    ]
    for idx, (k, v) in enumerate(guide, start=3):
        c1 = ws_i.cell(row=idx, column=1, value=k)
        c2 = ws_i.cell(row=idx, column=2, value=v)
        c1.font = Font(name="Calibri", size=11, bold=True, color="0F172A")
        c2.font = body_font
        c1.fill = accent_fill
        c1.border = border
        c2.border = border
        c2.alignment = Alignment(wrap_text=True, vertical="center")
        ws_i.row_dimensions[idx].height = 28

    tmp = target.with_suffix(".xlsx.tmp")
    wb.save(str(tmp))
    tmp.replace(target)
    return target


def ensure_import_folder_assets() -> dict[str, str]:
    """Ensure `memory/timetable_imports/` has the official template and README."""
    folder = get_import_folder()
    tpl = generate_timetable_template(folder / TEMPLATE_FILENAME, overwrite=False)
    readme = folder / "README.md"
    if not readme.is_file():
        readme.write_text(
            "# Veridic 1.0 — Timetable Drop-In Folder\n\n"
            "Drop your `.xlsx` or `.xls` school timetable workbook into this folder.\n\n"
            "## Quick Start\n"
            "1. Copy `Veridic_Timetable_Template.xlsx` to a new name (for example `my_school_timetable.xlsx`).\n"
            "2. Fill in the **Teachers**, **Sections**, and **Timetable** sheets (keep headers in row 1).\n"
            "3. Save the file here — Veridic 1.0 auto-syncs it into the School Hub SQLite database without duplicates.\n\n"
            "> Note: Veridic intentionally ignores `Veridic_Timetable_Template.xlsx` and temporary Excel lock files (`~$*`).\n",
            encoding="utf-8",
        )
    return {"folder": str(folder), "template": str(tpl), "readme": str(readme)}


# ── Workbook Reader (.xlsx & .xls) ──────────────────────────────────────────

def _read_workbook_sheets(raw_bytes: bytes, filename: str) -> dict[str, list[list[Any]]]:
    ext = Path(str(filename or "")).suffix.lower()
    if ext == ".xlsx":
        import openpyxl
        wb = openpyxl.load_workbook(io.BytesIO(raw_bytes), data_only=True, read_only=True)
        try:
            out: dict[str, list[list[Any]]] = {}
            for name in wb.sheetnames:
                ws = wb[name]
                rows = [list(r) for r in ws.iter_rows(values_only=True)]
                out[name] = rows
            return out
        finally:
            wb.close()
    if ext == ".xls":
        try:
            import xlrd
        except ImportError as exc:
            raise RuntimeError(
                "Legacy .xls parsing requires the optional 'xlrd' package "
                "(run `pip install xlrd`), or save the file as `.xlsx` in Excel."
            ) from exc
        book = xlrd.open_workbook(file_contents=raw_bytes)
        out = {}
        for name in book.sheet_names():
            sh = book.sheet_by_name(name)
            rows = []
            for rx in range(sh.nrows):
                row_vals = []
                for cx in range(sh.ncols):
                    cell = sh.cell(rx, cx)
                    if cell.ctype == xlrd.XL_CELL_DATE:
                        tup = xlrd.xldate_as_tuple(cell.value, book.datemode)
                        row_vals.append(dt_time(tup[3], tup[4]))
                    else:
                        row_vals.append(cell.value)
                rows.append(row_vals)
            out[name] = rows
        return out
    raise ValueError(f"Unsupported timetable extension '{ext}'. Use .xlsx or .xls.")


def _rows_to_dicts(rows: list[list[Any]]) -> list[dict[str, Any]]:
    if not rows:
        return []
    # Find header row (first non-empty row within top 5 rows)
    hdr_idx = -1
    for i, r in enumerate(rows[:5]):
        if sum(1 for c in r if str(c or "").strip()) >= 2:
            hdr_idx = i
            break
    if hdr_idx < 0:
        return []
    headers = [_norm_header(c) for c in rows[hdr_idx]]
    out: list[dict[str, Any]] = []
    for raw in rows[hdr_idx + 1:]:
        if not any(str(c or "").strip() for c in raw):
            continue
        item: dict[str, Any] = {}
        for idx, key in enumerate(headers):
            if not key:
                continue
            item[key] = raw[idx] if idx < len(raw) else None
        out.append(item)
    return out


def _pick(d: dict[str, Any], *keys: str) -> Any:
    for k in keys:
        if k in d and d[k] is not None and str(d[k]).strip() != "":
            return d[k]
    return None


def import_timetable_bytes(
    raw_bytes: bytes,
    filename: str,
    *,
    school_id: str | None = None,
) -> dict[str, Any]:
    """Import an `.xlsx` or `.xls` workbook's sheets into `core.school_hub`."""
    from core import school_hub

    sid = school_id or school_hub.DEFAULT_SCHOOL_ID
    sheets = _read_workbook_sheets(raw_bytes, filename)
    stats: dict[str, Any] = {
        "file": Path(filename).name,
        "teachers_synced": 0,
        "sections_synced": 0,
        "slots_added": 0,
        "skipped": 0,
        "errors": [],
    }
    lower_map = {name.strip().lower(): name for name in sheets}

    # 1) Teachers sheet (optional)
    t_name = lower_map.get("teachers") or lower_map.get("faculty")
    if t_name:
        for i, row in enumerate(_rows_to_dicts(sheets[t_name]), start=2):
            name = _cell_str(_pick(row, "teacher_name", "teacher", "name"))
            if not name:
                continue
            try:
                school_hub.upsert_teacher(
                    name=name,
                    telegram_chat_id=_cell_str(_pick(row, "private_telegram_chat_id", "telegram_chat_id", "chat_id")),
                    subjects=_cell_str(_pick(row, "subjects", "subject")),
                    active=_cell_bool(_pick(row, "active", "enabled"), True),
                    school_id=sid,
                )
                stats["teachers_synced"] += 1
            except Exception as exc:
                stats["errors"].append(f"Teachers row {i}: {exc}")

    # 2) Sections sheet (optional)
    s_name = lower_map.get("sections") or lower_map.get("classes")
    if s_name:
        for i, row in enumerate(_rows_to_dicts(sheets[s_name]), start=2):
            sec = _cell_str(_pick(row, "section", "class", "class_name", "classname"))
            if not sec:
                continue
            try:
                school_hub.upsert_section(
                    name=sec,
                    grade=_cell_str(_pick(row, "grade", "std")),
                    class_group_chat_id=_cell_str(_pick(row, "class_group_chat_id", "group_chat_id", "telegram_group_id")),
                    active=_cell_bool(_pick(row, "active", "enabled"), True),
                    school_id=sid,
                )
                stats["sections_synced"] += 1
            except Exception as exc:
                stats["errors"].append(f"Sections row {i}: {exc}")

    # 3) Timetable sheet (or first sheet fallback)
    tt_name = (
        lower_map.get("timetable")
        or lower_map.get("schedule")
        or lower_map.get("periods")
        or next((n for n in sheets if n.strip().lower() not in ("teachers", "faculty", "sections", "classes", "instructions", "readme")), "")
    )
    if not tt_name:
        stats["errors"].append("No Timetable sheet found.")
        return stats

    for i, row in enumerate(_rows_to_dicts(sheets[tt_name]), start=2):
        subj = _cell_str(_pick(row, "subject", "course"))
        sec = _cell_str(_pick(row, "section", "class", "class_name", "classname"))
        st = _cell_time_str(_pick(row, "start_time", "time", "start"))
        if not (subj and sec and st):
            stats["skipped"] += 1
            stats["errors"].append(f"Timetable row {i}: missing Subject, Section, or Start Time.")
            continue
        et = _cell_time_str(_pick(row, "end_time", "end"))
        days = school_hub.parse_days(_cell_str(_pick(row, "day", "days", "weekday")) or "mon-fri")
        lead_raw = _pick(row, "alert_min_before", "minutes_before", "remind_before", "alert_before")
        try:
            lead = int(float(lead_raw)) if lead_raw is not None else 5
        except (TypeError, ValueError):
            lead = 5
        enabled = _cell_bool(_pick(row, "enabled", "active"), True)
        try:
            for d in days:
                school_hub.add_slot(
                    day=d,
                    start_time=st,
                    end_time=et,
                    section=sec,
                    grade=_cell_str(_pick(row, "grade", "std")),
                    subject=subj,
                    teacher=_cell_str(_pick(row, "teacher", "teacher_name", "faculty")),
                    teacher_chat_id=_cell_str(_pick(row, "teacher_chat_id", "private_telegram_chat_id", "chat_id")),
                    room=_cell_str(_pick(row, "room", "room_no")),
                    minutes_before=lead,
                    enabled=enabled,
                    school_id=sid,
                )
                stats["slots_added"] += 1
        except Exception as exc:
            stats["skipped"] += 1
            stats["errors"].append(f"Timetable row {i}: {exc}")
    return stats


def import_timetable_excel(file_path: Path | str, *, school_id: str | None = None) -> dict[str, Any]:
    p = Path(file_path)
    if not p.is_file():
        raise FileNotFoundError(f"Timetable file not found: {p}")
    return import_timetable_bytes(p.read_bytes(), p.name, school_id=school_id)


# ── Drop-In Folder Auto-Sync ────────────────────────────────────────────────

def _load_sync_state(folder: Path) -> dict[str, dict[str, Any]]:
    sf = folder / _STATE_FILENAME
    try:
        data = json.loads(sf.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_sync_state(folder: Path, state: dict[str, dict[str, Any]]) -> None:
    sf = folder / _STATE_FILENAME
    tmp = sf.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(state, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(sf)


def list_import_files() -> list[dict[str, Any]]:
    folder = get_import_folder()
    state = _load_sync_state(folder)
    out: list[dict[str, Any]] = []
    for p in sorted(folder.iterdir()):
        if not p.is_file() or p.name.startswith("~$"):
            continue
        if p.suffix.lower() not in (".xlsx", ".xls"):
            continue
        st = state.get(p.name, {})
        out.append({
            "filename": p.name,
            "path": str(p),
            "is_template": p.name.lower() == TEMPLATE_FILENAME.lower(),
            "size": p.stat().st_size,
            "last_synced": st.get("synced_at", ""),
            "last_stats": st.get("stats", {}),
        })
    return out


def sync_timetable_folder(*, force: bool = False, school_id: str | None = None) -> dict[str, Any]:
    """Scan `memory/timetable_imports/` and import any new/modified `.xlsx`/`.xls` file."""
    with _LOCK:
        folder = get_import_folder()
        state = _load_sync_state(folder)
        summary: dict[str, Any] = {"folder": str(folder), "files_synced": [], "skipped": [], "errors": []}
        changed = False
        for p in sorted(folder.iterdir()):
            if not p.is_file() or p.name.startswith("~$"):
                continue
            if p.suffix.lower() not in (".xlsx", ".xls"):
                continue
            # Never auto-import the untouched sample template file
            if p.name.lower() == TEMPLATE_FILENAME.lower() and not force:
                summary["skipped"].append(p.name)
                continue
            digest = _sha256_file(p)
            prev = state.get(p.name) or {}
            if not force and prev.get("sha256") == digest:
                continue
            try:
                stats = import_timetable_excel(p, school_id=school_id)
                state[p.name] = {
                    "sha256": digest,
                    "synced_at": datetime.now().isoformat(timespec="seconds"),
                    "stats": stats,
                }
                summary["files_synced"].append(stats)
                changed = True
            except Exception as exc:
                summary["errors"].append(f"{p.name}: {exc}")
        if changed:
            _save_sync_state(folder, state)
        return summary
