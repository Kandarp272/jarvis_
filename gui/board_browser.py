"""gui/board_browser.py — Fast native in-app Image Browser for the Smart Blackboard.

Searches web images inside JARVIS (no external browser needed) using the already
installed ``ddgs`` library + ``requests`` thumbnail loader, supports direct image
URLs and local image/PDF import, and keeps zero hardcoded hex literals.
"""
from __future__ import annotations

import hashlib
import tempfile
import threading
from pathlib import Path
from typing import Any

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QFont, QIcon, QPixmap
from PyQt6.QtWidgets import (
    QDialog,
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QVBoxLayout,
)

from core.paths import data as _data_path
from gui.style import input_css, px_font, scroll_css
from gui.theme import C
from gui.workspace import PillActionButton


def _cache_dir() -> Path:
    try:
        base = Path(_data_path("board_lessons")) / "_images"
    except Exception:
        base = Path(tempfile.gettempdir()) / "jarvis_board_images"
    base.mkdir(parents=True, exist_ok=True)
    return base


class BoardImageBrowser(QDialog):
    """In-app web image search & browser modal that inserts straight onto the board."""

    image_selected = pyqtSignal(str)     # local cached file path

    _results_sig = pyqtSignal(list, str)   # (results, error)
    _thumb_sig = pyqtSignal(int, bytes)    # (row_index, image_bytes)
    _download_sig = pyqtSignal(str, str)   # (local_path, error)

    def __init__(self, initial_query: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Image Browser")
        self.setModal(True)
        self.resize(860, 620)
        self.setStyleSheet(
            f"QDialog {{ background: {C.BG}; border: 1px solid {C.BORDER_A}; border-radius: 24px; }}"
        )
        self._items_meta: list[dict[str, Any]] = []
        self._search_gen = 0

        self._results_sig.connect(self._on_results)
        self._thumb_sig.connect(self._on_thumb)
        self._download_sig.connect(self._on_downloaded)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(20, 18, 20, 18)
        lay.setSpacing(12)

        # Header
        hdr = QHBoxLayout()
        title = QLabel("In-App Image Browser")
        title.setFont(px_font(18, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        local_btn = PillActionButton("From computer...", self._pick_local, icon="folder", height=34, radius=12, ghost=True)
        hdr.addWidget(local_btn)
        close_btn = PillActionButton("Close", self.reject, icon="close", height=34, radius=12, ghost=True)
        hdr.addWidget(close_btn)
        lay.addLayout(hdr)

        # Search bar
        srow = QHBoxLayout()
        srow.setSpacing(8)
        self._query = QLineEdit()
        self._query.setPlaceholderText("Search educational diagrams, maps, photos, or paste an image URL...")
        self._query.setFont(px_font(14))
        self._query.setFixedHeight(40)
        self._query.setStyleSheet(input_css(14))
        self._query.returnPressed.connect(self._start_search)
        srow.addWidget(self._query, 1)
        search_btn = PillActionButton("Search", self._start_search, icon="search", height=40, radius=14)
        srow.addWidget(search_btn)
        lay.addLayout(srow)

        # Quick subject chips
        crow = QHBoxLayout()
        crow.setSpacing(6)
        for label in ("Human heart diagram", "Plant cell labeled", "Solar system", "India map", "Electric circuit", "Periodic table"):
            chip = PillActionButton(label, lambda _=False, q=label: self._quick_search(q), height=30, radius=15, ghost=True)
            crow.addWidget(chip)
        crow.addStretch(1)
        lay.addLayout(crow)

        # Status line
        self._status = QLabel("Type a topic or pick a subject chip to browse images inside Veridic.")
        self._status.setFont(px_font(12))
        self._status.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        lay.addWidget(self._status)

        # Rounded thumbnail grid
        card = QFrame()
        card.setObjectName("BrowserGridCard")
        card.setStyleSheet(
            f"#BrowserGridCard {{ background: {C.PANEL}; border: 1px solid {C.BORDER}; border-radius: 20px; }}"
        )
        cl = QVBoxLayout(card)
        cl.setContentsMargins(10, 10, 10, 10)
        self._grid = QListWidget()
        self._grid.setViewMode(QListWidget.ViewMode.IconMode)
        self._grid.setResizeMode(QListWidget.ResizeMode.Adjust)
        self._grid.setIconSize(QSize(180, 128))
        self._grid.setGridSize(QSize(196, 174))
        self._grid.setSpacing(10)
        self._grid.setWordWrap(True)
        self._grid.setFrameShape(QFrame.Shape.NoFrame)
        self._grid.setStyleSheet(
            f"QListWidget {{ background: transparent; color: {C.TEXT}; border: none; outline: 0; }}"
            f"QListWidget::item {{ background: {C.PANEL2}; border: 1px solid {C.BORDER};"
            " border-radius: 14px; padding: 6px; }}"
            f"QListWidget::item:hover {{ border-color: {C.BORDER_A}; background: {C.HOVER}; }}"
            f"QListWidget::item:selected {{ border-color: {C.PRI}; background: {C.SELECTED}; }}"
            + scroll_css()
        )
        self._grid.itemDoubleClicked.connect(lambda _it: self._insert_selected())
        cl.addWidget(self._grid, 1)
        lay.addWidget(card, 1)

        # Footer action bar
        foot = QHBoxLayout()
        hint = QLabel("Double-click any image or select it and click Add to Board.")
        hint.setFont(px_font(12))
        hint.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        foot.addWidget(hint)
        foot.addStretch(1)
        self._add_btn = PillActionButton("Add to Board", self._insert_selected, icon="plus", height=38, radius=14)
        foot.addWidget(self._add_btn)
        lay.addLayout(foot)

        if initial_query.strip():
            self._quick_search(initial_query.strip())

    def _quick_search(self, q: str) -> None:
        self._query.setText(q)
        self._start_search()

    def _pick_local(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select image", "", "Images (*.png *.jpg *.jpeg *.bmp *.webp)"
        )
        if path:
            self.image_selected.emit(path)
            self.accept()

    def _start_search(self) -> None:
        q = self._query.text().strip()
        if not q:
            return
        if q.lower().startswith(("http://", "https://")):
            self._status.setText("Downloading image from URL...")
            self._download_url(q)
            return
        self._search_gen += 1
        gen = self._search_gen
        self._grid.clear()
        self._items_meta.clear()
        self._status.setText(f"Searching images for '{q}'...")

        def worker():
            try:
                try:
                    from ddgs import DDGS
                except ImportError:
                    from duckduckgo_search import DDGS
                with DDGS() as ddgs:
                    raw = list(ddgs.images(q, max_results=16))
                if gen == self._search_gen:
                    self._results_sig.emit(raw, "")
            except Exception as exc:
                if gen == self._search_gen:
                    self._results_sig.emit([], str(exc))

        threading.Thread(target=worker, daemon=True).start()

    def _on_results(self, results: list, err: str) -> None:
        if err:
            self._status.setText(f"Search unavailable ({err[:80]}). Use 'From computer...' or paste a direct image URL.")
            return
        if not results:
            self._status.setText("No images found. Try simpler keywords.")
            return
        self._items_meta = list(results)
        self._status.setText(f"Found {len(results)} images — loading previews...")
        gen = self._search_gen
        for row, entry in enumerate(results):
            title = str(entry.get("title") or "Image").strip()
            if len(title) > 36:
                title = title[:34] + "…"
            it = QListWidgetItem(title)
            it.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
            it.setData(Qt.ItemDataRole.UserRole, row)
            self._grid.addItem(it)
            thumb_url = str(entry.get("thumbnail") or entry.get("image") or "")
            if thumb_url:
                self._fetch_thumb(gen, row, thumb_url)

    def _fetch_thumb(self, gen: int, row: int, url: str) -> None:
        def worker():
            try:
                import requests
                resp = requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0"})
                if resp.status_code == 200 and len(resp.content) < 4_000_000 and gen == self._search_gen:
                    self._thumb_sig.emit(row, resp.content)
            except Exception:
                pass
        threading.Thread(target=worker, daemon=True).start()

    def _on_thumb(self, row: int, data: bytes) -> None:
        if row >= self._grid.count():
            return
        pm = QPixmap()
        if not pm.loadFromData(data):
            return
        scaled = pm.scaled(180, 128, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        it = self._grid.item(row)
        if it is not None:
            it.setIcon(QIcon(scaled))

    def _insert_selected(self) -> None:
        it = self._grid.currentItem()
        if it is None:
            return
        row = it.data(Qt.ItemDataRole.UserRole)
        if not isinstance(row, int) or row >= len(self._items_meta):
            return
        meta = self._items_meta[row]
        url = str(meta.get("image") or meta.get("thumbnail") or "")
        if not url:
            return
        self._status.setText("Adding full-resolution image to board...")
        self._add_btn.setEnabled(False)
        self._download_url(url, fallback=str(meta.get("thumbnail") or ""))

    def _download_url(self, url: str, fallback: str = "") -> None:
        def worker():
            import requests
            for candidate in (url, fallback):
                if not candidate:
                    continue
                try:
                    resp = requests.get(candidate, timeout=10, headers={"User-Agent": "Mozilla/5.0"})
                    if resp.status_code == 200 and len(resp.content) < 12_000_000:
                        pm = QPixmap()
                        if not pm.loadFromData(resp.content):
                            continue
                        digest = hashlib.sha256(candidate.encode("utf-8")).hexdigest()[:16]
                        out = _cache_dir() / f"web_{digest}.png"
                        pm.save(str(out), "PNG")
                        self._download_sig.emit(str(out), "")
                        return
                except Exception:
                    continue
            self._download_sig.emit("", "Could not download image from the selected source.")
        threading.Thread(target=worker, daemon=True).start()

    def _on_downloaded(self, path: str, err: str) -> None:
        self._add_btn.setEnabled(True)
        if err or not path:
            self._status.setText(err or "Download failed.")
            return
        self.image_selected.emit(path)
        self.accept()
