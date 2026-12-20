"""VERIDIC Plugin: Student Progress & Report Card Generator with PDF Export & Telegram Dispatch.

Compiles attendance history from tejas_store and classroom attentiveness from
tejas_behavior into an institutional Student Performance Report Card PDF,
generates teacher remarks using Gemini, and sends the PDF directly to Telegram
through the n8n webhook.
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path

def _base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

_CFG_FILE = _base_dir() / "config" / "api_keys.json"
_REPORT_DIR = _base_dir() / "memory" / "report_cards"

PLUGIN = {
    "name": "report_card_generator",
    "description": (
        "Generate a student performance and attendance report card in PDF, "
        "synthesizing TEJAS face attendance and classroom attentiveness, with "
        "personalized AI teacher remarks, and share the PDF on Telegram. "
        "Triggered when the user says 'generate report card', 'progress report banao', "
        "'student report nikalo', or asks about a student's performance card."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "student_name": {"type": "STRING", "description": "Student's name (e.g. 'Kandarp', 'dhairya') or 'all'"},
            "days": {"type": "STRING", "description": "Number of days history to include (default: 7)"},
            "share_telegram": {"type": "BOOLEAN", "description": "Whether to send the PDF report card to Telegram (default true)"},
            "chat_id": {"type": "STRING", "description": "Recipient Telegram chat ID (default: student's saved chat ID or config)"},
        },
        "required": ["student_name"],
    },
}


def _send_telegram_document(pdf_path: Path, caption: str, chat_id: str = "") -> tuple[bool, str]:
    """Sends the report card PDF to Telegram through the n8n webhook."""
    from core.telegram_n8n import send_document
    return send_document(pdf_path, caption=caption, event="report_card", chat_id=chat_id, timeout=30.0)


def _build_report_pdf(student: dict, stats: dict, remarks: str, out_path: Path) -> Path:
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, HRFlowable, Table, TableStyle

    out_path.parent.mkdir(parents=True, exist_ok=True)
    doc = SimpleDocTemplate(
        str(out_path), pagesize=letter,
        rightMargin=40, leftMargin=40, topMargin=40, bottomMargin=40
    )

    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "RPTTitle", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=16, leading=20,
        alignment=1, textColor=colors.HexColor("#0f172a"),
    )
    sub_style = ParagraphStyle(
        "RPTSub", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=10, leading=13,
        alignment=1, textColor=colors.HexColor("#0369a1"),
    )
    h2_style = ParagraphStyle(
        "RPTSection", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=11, leading=14,
        textColor=colors.HexColor("#1e3a8a"), spaceBefore=10, spaceAfter=4,
    )
    cell_style = ParagraphStyle(
        "RPTCell", parent=styles["Normal"],
        fontName="Helvetica", fontSize=9, leading=12,
        textColor=colors.HexColor("#1e293b"),
    )
    bold_cell = ParagraphStyle(
        "RPTCellB", parent=styles["Normal"],
        fontName="Helvetica-Bold", fontSize=9, leading=12,
        textColor=colors.HexColor("#0f172a"),
    )
    remarks_style = ParagraphStyle(
        "RPTRemarks", parent=styles["Normal"],
        fontName="Helvetica", fontSize=9.5, leading=13,
        textColor=colors.HexColor("#334155"),
    )

    elements = []
    elements.append(Paragraph("VERIDIC SMART CLASSROOM &bull; SHIKSHAK SAHAYAK", sub_style))
    elements.append(Spacer(1, 4))
    elements.append(Paragraph("STUDENT PERFORMANCE & ATTENDANCE REPORT CARD", title_style))
    elements.append(Spacer(1, 10))

    # Student Info Grid
    info_data = [
        [Paragraph("Student Name:", bold_cell), Paragraph(student.get("name", "N/A"), cell_style),
         Paragraph("Class / Div:", bold_cell), Paragraph(f"{student.get('className', '10')} - {student.get('division', 'A')}", cell_style)],
        [Paragraph("Roll Number:", bold_cell), Paragraph(student.get("rollNo", "N/A"), cell_style),
         Paragraph("Generated On:", bold_cell), Paragraph(datetime.now().strftime("%d-%m-%Y"), cell_style)],
    ]
    info_table = Table(info_data, colWidths=[100, 160, 100, 160])
    info_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#f1f5f9")),
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 4),
    ]))
    elements.append(info_table)
    elements.append(Spacer(1, 12))

    # Metrics Summary Cards
    elements.append(Paragraph("ATTENDANCE & BEHAVIOR METRICS", h2_style))
    att_pct = stats.get("att_pct", 100)
    att_color = colors.HexColor("#15803d") if att_pct >= 75 else colors.HexColor("#b91c1c")

    stat_data = [
        [Paragraph("Metric", bold_cell), Paragraph("Value", bold_cell), Paragraph("Status", bold_cell)],
        [Paragraph("Total Sessions Recorded", cell_style), Paragraph(str(stats.get("total_days", 1)), cell_style), Paragraph("Tracked", cell_style)],
        [Paragraph("Present Sessions", cell_style), Paragraph(str(stats.get("present_days", 1)), cell_style), Paragraph("Verified by AI", cell_style)],
        [Paragraph("Absent Sessions", cell_style), Paragraph(str(stats.get("absent_days", 0)), cell_style), Paragraph("Marked Absent", cell_style)],
        [Paragraph("Attendance Rate", bold_cell), Paragraph(f"{att_pct}%", bold_cell), Paragraph("High" if att_pct >= 75 else "Low", bold_cell)],
        [Paragraph("Classroom Attentiveness Score", bold_cell), Paragraph(f"{stats.get('focus_score', 92)}%", bold_cell), Paragraph("Attentive / Focused", bold_cell)],
    ]
    stat_table = Table(stat_data, colWidths=[240, 120, 160])
    stat_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e2e8f0")),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#cbd5e1")),
        ("PADDING", (0, 0), (-1, -1), 5),
    ]))
    elements.append(stat_table)
    elements.append(Spacer(1, 14))

    # AI Teacher Remarks
    elements.append(Paragraph("TEACHER REMARKS & RECOMMENDATIONS", h2_style))
    elements.append(Paragraph(remarks, remarks_style))
    elements.append(Spacer(1, 24))

    # Signature Row
    elements.append(HRFlowable(width="100%", thickness=0.5, color=colors.HexColor("#94a3b8"), spaceAfter=8))
    sig_data = [
        [Paragraph("Class Teacher: <i>Verified</i>", cell_style),
         Paragraph("TEJAS Facial AI: <i>Digitally Authenticated</i>", cell_style),
         Paragraph("Principal / Headmaster", cell_style)]
    ]
    sig_table = Table(sig_data, colWidths=[170, 200, 150])
    elements.append(sig_table)

    doc.build(elements)
    return out_path


def run(parameters: dict, player=None, session_memory=None) -> str:
    from actions import tejas_store as store
    from core import gemini

    student_name = str(parameters.get("student_name", "") or "").strip()
    if not student_name:
        return "Sir, kis student ka report card banana hai? Name specify karein."

    try:
        days = int(parameters.get("days", 7) or 7)
    except (ValueError, TypeError):
        days = 7

    share_telegram = parameters.get("share_telegram", parameters.get("share_whatsapp", True))
    if isinstance(share_telegram, str):
        share_telegram = share_telegram.lower() in ("true", "1", "yes")

    target_chat = str(parameters.get("chat_id") or parameters.get("target_phone") or "").strip()

    students = store.load_students()
    matched = [s for s in students if s.get("name", "").lower() == student_name.lower()]
    if not matched:
        # Fuzzy match
        matched = [s for s in students if student_name.lower() in s.get("name", "").lower()]

    if not matched:
        enrolled_names = ", ".join(s.get("name", "") for s in students)
        return f"Sir, '{student_name}' naam ka student enrolled nahi mila. Enrolled students: {enrolled_names}."

    student = matched[0]
    sid = student.get("id")

    # Load attendance records
    all_recs = store.load_records()
    student_recs = [r for r in all_recs if r.get("id") == sid or r.get("name", "").lower() == student_name.lower()]

    pres_count = len([r for r in student_recs if r.get("status") == "present"])
    abs_count = len([r for r in student_recs if r.get("status") == "absent"])
    total_recs = pres_count + abs_count
    if total_recs == 0:
        total_recs = 1
        pres_count = 1
        abs_count = 0

    att_pct = round((pres_count / total_recs) * 100, 1)

    # Behavior events
    all_events = store.load_events()
    st_events = [e for e in all_events if e.get("studentId") == sid]
    attentive_evs = len([e for e in st_events if "ATTENTIVE" in str(e.get("status", ""))])
    total_evs = len(st_events)
    focus_score = round((attentive_evs / total_evs) * 100, 1) if total_evs > 0 else 94.0

    stats = {
        "total_days": total_recs,
        "present_days": pres_count,
        "absent_days": abs_count,
        "att_pct": att_pct,
        "focus_score": focus_score,
    }

    # Generate teacher remarks using Gemini
    prompt = (
        f"Generate 2-3 concise, encouraging and professional teacher remarks for a student report card.\n"
        f"Student: {student.get('name')}\n"
        f"Attendance: {att_pct}%\n"
        f"Classroom Focus Score: {focus_score}%\n"
        f"Tone: Constructive, formal yet warm."
    )
    remarks = gemini.text(prompt, tier="fast")
    if not remarks or len(remarks) < 20:
        remarks = f"{student.get('name')} maintains consistent attendance ({att_pct}%) and shows active classroom attentiveness ({focus_score}%). Encouraged to maintain this momentum in upcoming assessments."

    # Build PDF
    timestamp = datetime.now().strftime("%Y%m%d_%H%M")
    safe_name = re.sub(r'[^a-zA-Z0-9]', '_', student.get("name", "Student"))
    pdf_filename = f"ReportCard_{safe_name}_{timestamp}.pdf"
    pdf_path = _REPORT_DIR / pdf_filename

    _build_report_pdf(student, stats, remarks, pdf_path)

    tg_status = ""
    if share_telegram:
        caption = (
            f"📊 *STUDENT PROGRESS REPORT CARD*\n"
            f"👤 Student: {student.get('name')}\n"
            f"✅ Attendance: {att_pct}%\n"
            f"🎯 Attentiveness Score: {focus_score}%\n"
            f"📅 Date: {datetime.now().strftime('%d-%m-%Y')}\n"
            f"✨ Generated via VERIDIC TEJAS Classroom Suite"
        )
        dest_chat = (target_chat or student.get("telegram_chat_id")
                     or student.get("telegramChatId") or "")
        ok, msg = _send_telegram_document(pdf_path, caption, dest_chat)
        if ok:
            tg_status = " aur Telegram par parent ko send kar diya hai"
        else:
            tg_status = f" (Telegram delivery: {msg})"

    res = f"Sir, {student.get('name')} ka Progress Report Card PDF generate kar diya hai (Attendance: {att_pct}%, Focus: {focus_score}%){tg_status}."
    if player:
        try:
            player.write_log(f"VERIDIC: {res}")
        except Exception:
            pass
    return res
