"""Render plain user messages and a safe Markdown subset in the transcript,
with cohesive rounded code cards and lightweight palette-driven syntax highlighting."""
from __future__ import annotations

import re

from PyQt6.QtCore import QRegularExpression, Qt, QTimer, QUrl
from PyQt6.QtGui import (
    QColor, QDesktopServices, QFont, QSyntaxHighlighter, QTextCharFormat,
    QTextDocument,
)
from PyQt6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton,
    QSizePolicy, QVBoxLayout,
)

from gui.style import px_font, scroll_css
from gui.theme import C


class MessageDocument(QTextDocument):
    def loadResource(self, resource_type, name):
        # Attachments travel through the media stack. Transcript markup never
        # reads a local file or initiates a network request.
        return None


def _open_link(address: str) -> None:
    url = QUrl(address)
    if url.scheme() in ("http", "https") and url.host():
        QDesktopServices.openUrl(url)


_KW_COMMON = (
    "and", "as", "assert", "async", "await", "break", "case", "catch", "class",
    "const", "continue", "def", "del", "elif", "else", "enum", "except", "export",
    "extends", "false", "False", "finally", "fn", "for", "from", "func", "function",
    "global", "if", "import", "in", "interface", "is", "lambda", "let", "match",
    "new", "None", "nonlocal", "not", "null", "or", "pass", "pub", "raise", "return",
    "select", "self", "static", "struct", "switch", "this", "throw", "true", "True",
    "try", "type", "typeof", "undefined", "use", "var", "void", "where", "while",
    "with", "yield", "SELECT", "FROM", "WHERE", "INSERT", "UPDATE", "DELETE",
    "JOIN", "CREATE", "TABLE", "INDEX", "ORDER", "BY", "GROUP", "LIMIT",
)


class CodeHighlighter(QSyntaxHighlighter):
    """Lightweight regex syntax highlighter driven strictly by theme `C` tokens."""

    def __init__(self, doc, language: str = ""):
        super().__init__(doc)
        self._lang = (language or "").strip().lower()
        self._rules: list[tuple[QRegularExpression, QTextCharFormat]] = []
        self._build_rules()

    def _fmt(self, hex_col: str, bold: bool = False, italic: bool = False) -> QTextCharFormat:
        f = QTextCharFormat()
        f.setForeground(QColor(hex_col))
        if bold:
            f.setFontWeight(QFont.Weight.DemiBold)
        if italic:
            f.setFontItalic(True)
        return f

    def _build_rules(self) -> None:
        kw_fmt = self._fmt(C.PRI, bold=True)
        num_fmt = self._fmt(C.AMB)
        str_fmt = self._fmt(C.GREEN)
        cmt_fmt = self._fmt(C.TEXT_DIM, italic=True)
        dec_fmt = self._fmt(C.ACC2)
        fn_fmt = self._fmt(C.ACC)

        rules: list[tuple[str, QTextCharFormat]] = []
        # Function / method call names
        rules.append((r"\b[A-Za-z_][A-Za-z0-9_]*(?=\s*\()", fn_fmt))
        # Keywords
        kw_pat = r"\b(" + "|".join(re.escape(k) for k in _KW_COMMON) + r")\b"
        rules.append((kw_pat, kw_fmt))
        # Decorators / attributes
        rules.append((r"@[A-Za-z_][A-Za-z0-9_.]*", dec_fmt))
        # Numbers
        rules.append((r"\b\d+(?:\.\d+)?(?:[eE][+-]?\d+)?\b", num_fmt))
        # Strings (single, double, backtick)
        rules.append((r'"(?:\\.|[^"\\])*"', str_fmt))
        rules.append((r"'(?:\\.|[^'\\])*'", str_fmt))
        rules.append((r"`(?:\\.|[^`\\])*`", str_fmt))
        # Comments
        if self._lang in ("python", "py", "bash", "sh", "zsh", "yaml", "yml", "toml", "ruby", "rb"):
            rules.append((r"#[^\n]*", cmt_fmt))
        elif self._lang in ("sql",):
            rules.append((r"--[^\n]*", cmt_fmt))
        else:
            rules.append((r"//[^\n]*", cmt_fmt))
            rules.append((r"#[^\n]*", cmt_fmt))

        self._rules = [(QRegularExpression(pat), fmt) for pat, fmt in rules]

    def refresh_palette(self) -> None:
        self._build_rules()
        self.rehighlight()

    def highlightBlock(self, text: str) -> None:
        for rx, fmt in self._rules:
            it = rx.globalMatch(text)
            while it.hasNext():
                m = it.next()
                self.setFormat(m.capturedStart(), m.capturedLength(), fmt)


def _make_code_card(language: str, source: str) -> QFrame:
    """Cohesive rounded code block with language bar, copy feedback, and syntax colours."""
    lang = (language or "").strip()
    clean = source.rstrip("\n")

    card = QFrame()
    card.setObjectName("CodeCard")
    card.setStyleSheet(
        f"#CodeCard {{ background: {C.CODE_BG}; border: 1px solid {C.BORDER};"
        " border-radius: 18px; }"
    )
    outer = QVBoxLayout(card)
    outer.setContentsMargins(0, 0, 0, 0)
    outer.setSpacing(0)

    hdr = QFrame()
    hdr.setObjectName("CodeCardHeader")
    hdr.setStyleSheet(
        f"#CodeCardHeader {{ background: {C.PANEL}; border: none;"
        f" border-bottom: 1px solid {C.BORDER};"
        " border-top-left-radius: 18px; border-top-right-radius: 18px; }"
    )
    hdr_lay = QHBoxLayout(hdr)
    hdr_lay.setContentsMargins(14, 6, 8, 6)
    hdr_lay.setSpacing(8)

    lang_lbl = QLabel(lang or "code")
    lang_lbl.setTextFormat(Qt.TextFormat.PlainText)
    lang_lbl.setFont(px_font(12, QFont.Weight.Medium, mono=True))
    lang_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
    hdr_lay.addWidget(lang_lbl)
    hdr_lay.addStretch(1)

    copy_btn = QPushButton("Copy")
    copy_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    copy_btn.setFont(px_font(12, QFont.Weight.Medium))
    copy_btn.setFixedHeight(26)
    copy_btn.setStyleSheet(
        f"QPushButton {{ color: {C.TEXT_MED}; background: transparent; border: none;"
        " border-radius: 6px; padding: 0 10px; }"
        f"QPushButton:hover {{ color: {C.TEXT}; background: {C.HOVER}; }}"
        f"QPushButton:focus {{ border: 1px solid {C.PRI}; }}"
    )

    def _copy(_checked=False, text=clean, btn=copy_btn):
        QApplication.clipboard().setText(text)
        btn.setText("Copied")
        btn.setStyleSheet(
            f"QPushButton {{ color: {C.GREEN}; background: transparent; border: none;"
            " border-radius: 6px; padding: 0 10px; }"
        )
        QTimer.singleShot(1400, lambda b=btn: _reset_copy(b))

    def _reset_copy(btn: QPushButton):
        try:
            btn.setText("Copy")
            btn.setStyleSheet(
                f"QPushButton {{ color: {C.TEXT_MED}; background: transparent; border: none;"
                " border-radius: 6px; padding: 0 10px; }"
                f"QPushButton:hover {{ color: {C.TEXT}; background: {C.HOVER}; }}"
                f"QPushButton:focus {{ border: 1px solid {C.PRI}; }}"
            )
        except RuntimeError:
            pass

    copy_btn.clicked.connect(_copy)
    hdr_lay.addWidget(copy_btn)
    outer.addWidget(hdr)

    editor = QPlainTextEdit()
    editor.setPlainText(clean)
    editor.setReadOnly(True)
    editor.setFont(px_font(13, mono=True))
    editor.setLineWrapMode(QPlainTextEdit.LineWrapMode.NoWrap)
    editor.setFrameShape(QFrame.Shape.NoFrame)
    editor.setMinimumWidth(0)
    editor.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
    lines = max(1, editor.blockCount())
    lh = editor.fontMetrics().lineSpacing()
    # Account for top/bottom CSS padding (20 px) + document margin (8 px) + border breathing room.
    needs_vscroll = lines > 16
    editor.setVerticalScrollBarPolicy(
        Qt.ScrollBarPolicy.ScrollBarAsNeeded if needs_vscroll else Qt.ScrollBarPolicy.ScrollBarAlwaysOff
    )
    editor.setFixedHeight(min(16, lines) * lh + 38)
    editor.setStyleSheet(
        f"QPlainTextEdit {{ background: transparent; color: {C.TEXT}; border: none;"
        f" padding: 10px 14px; selection-background-color: {C.PRI_GHO}; }}"
        + scroll_css()
    )
    hl = CodeHighlighter(editor.document(), lang)
    editor._highlighter = hl  # keep strong ref on widget
    outer.addWidget(editor)
    return card


def add_message_text(layout, text: str, markdown: bool) -> None:
    """Append safe plain text or Markdown blocks (with rounded code cards) into `layout`."""
    chunks = (re.split(r"^```([^\n]*)\n(.*?)^```[ \t]*$", text, flags=re.M | re.S)
              if markdown else [text])
    for i, chunk in enumerate(chunks):
        if i % 3 == 1:
            continue
        if i % 3 == 2:
            layout.addWidget(_make_code_card(chunks[i - 1], chunk))
            continue
        if not chunk.strip():
            continue
        label = QLabel()
        label.setTextFormat(Qt.TextFormat.PlainText)
        if markdown:
            doc = MessageDocument()
            # Disable embedded HTML and neutralize images (including reference-style).
            doc.setDefaultFont(px_font(15))
            doc.setMarkdown(chunk, QTextDocument.MarkdownFeature.MarkdownNoHTML)
            html = re.sub(r"<img\b[^>]*>", "", doc.toHtml(), flags=re.I)
            label.setTextFormat(Qt.TextFormat.RichText)
            body = re.search(r"<body[^>]*>(.*)</body>", html, re.S | re.I)
            content = body.group(1) if body else html
            # Inject restrained link tint using theme token.
            content = re.sub(
                r"<a\s+",
                f'<a style="color:{C.PRI}; text-decoration:none;" ',
                content,
                flags=re.I,
            )
            label.setText(content)
            label.linkActivated.connect(_open_link)
        else:
            label.setText(chunk)
        label.setWordWrap(True)
        label.setFont(px_font(15))
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextBrowserInteraction)
        label.setOpenExternalLinks(False)
        label.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        layout.addWidget(label)
