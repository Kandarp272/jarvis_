"""gui/window.py — MainWindow — lays the HUD out and owns every signal the rest of the app talks to.

Split out of ui.py in Mark LVII; behaviour unchanged."""
from __future__ import annotations

import json
import math
import os
import platform
import random
import subprocess
import sys
import threading
import time
from pathlib import Path

import psutil

from PyQt6.QtCore import (
    QEasingCurve, QLineF, QMimeData, QObject, QParallelAnimationGroup, QPointF,
    QPoint, QPropertyAnimation, QRect, QRectF, QSize, QSizeF, Qt, QTimer,
    QUrl, pyqtSignal,
)
from PyQt6.QtGui import (
    QBrush, QColor, QConicalGradient, QDragEnterEvent, QDropEvent, QFont,
    QFontDatabase, QKeySequence, QLinearGradient, QPainter, QPainterPath,
    QPen, QPixmap, QRadialGradient, QShortcut,
)
from PyQt6.QtWidgets import (
    QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QPushButton, QScrollArea, QSizePolicy, QSplitter,
    QGraphicsScene, QGraphicsView, QGraphicsPixmapItem,
    QStackedWidget, QTextEdit, QVBoxLayout, QWidget, QProgressBar, QSlider,
)

from gui.theme import (
    API_FILE,
    APP_PROTOCOL,
    APP_VERSION,
    C,
    CONFIG_DIR,
    DEFAULT_UI_COLOR,
    HAVE_VIDEO,
    QAudioOutput,
    QGraphicsVideoItem,
    QMediaPlayer,
    _DEFAULT_H,
    _DEFAULT_W,
    _LEFT_W,
    _MIN_H,
    _MIN_W,
    _OS,
    _RIGHT_W,
    _read_full_config,
    apply_ui_accent,
    current_palette,
    qcol,
    retheme_all_widgets,
    rgba_css,
)
from gui.workspace import (
    CommandPalette, ComposerFrame, ComposerInput, FluidSplitter, ModeSwitch, ModernPanel,
    PillActionButton, SettingsDialog, Sidebar, VoiceControlDock, action,
)
from gui.theme import set_appearance
from gui.metrics import (
    _metrics,
)
from gui.hud import (
    HudCanvas,
    StageWell,
)
from gui.widgets import (
    ChatLogWidget,
    FileDropZone,
    MetricBar,
    SystemLogWidget,
    _CameraPreview,
    _FILE_ICONS,
    _file_category,
    _fmt_size,
)
from gui.overlays import (
    AudioDeviceOverlay,
    ClipboardPanel,
    ConfirmBanner,
    CustomizeOverlay,
    MemoryOverlay,
    PluginManagerOverlay,
    PluginSettingsOverlay,
    RemoteKeyOverlay,
    SetupOverlay,
)
from gui.providers_panel import (
    ProvidersOverlay,
)

from PyQt6.QtWidgets import QGridLayout

from gui.style import DISPLAY_CSS, btn_css, ensure_app_fonts, hud_font, px_font, scroll_css, serif_font, with_alpha
from gui.look import LOOK, AppearanceOverlay, Dock, DockButton, HudRoot, connector
from gui.notice_board import NoticeBoard
from gui.overlays import _framed as _hud_framed
_hud_framed(AppearanceOverlay)
from gui.widgets import (AppTiles, ArcLogo, CommandFrame, DataRow, HeaderBar,
                         HoloPanel, IconButton, NoticeBellButton, PanelText, RingGauge,
                         RoutineRow, Sparkline, StatusPill, StatusStrip, TaskRow, paint_icon)


class _LogRouter:
    """Thin dispatcher: every log line goes out on MainWindow._log_sig."""

    def __init__(self, sig):
        self._sig = sig
        self._ai_name_lc = "veridic 1.0"

    def append_log(self, text: str) -> None:
        try:
            self._sig.emit(str(text or ""))
        except RuntimeError:
            pass


class MainWindow(QMainWindow):
    _log_sig        = pyqtSignal(str)
    _state_sig      = pyqtSignal(str)
    _mute_sig       = pyqtSignal(bool)
    _content_sig    = pyqtSignal(str, str)   # (title, text) — thread-safe content display
    _notice_sig     = pyqtSignal(str, str, str)  # (title, text, kind) — notice board
    _caption_sig    = pyqtSignal(str)        # spoken-words caption under the avatar
    _codejob_sig    = pyqtSignal(object)     # dev_agent job state — live coding panel
    _reconfig_sig   = pyqtSignal()           # trigger setup overlay from any thread
    _camera_sig     = pyqtSignal(bytes)      # show camera frame preview (small overlay)
    _cam_stream_sig = pyqtSignal(bool)       # True=start live stream, False=stop
    _cam_frame_sig  = pyqtSignal(bytes)      # live camera frame → HUD area
    _apps_sig       = pyqtSignal(list)       # Deck: the open apps, looked up off the UI thread
    _video_open_sig  = pyqtSignal(str, str, bool, str)  # video, title, muted, audio
    _image_open_sig  = pyqtSignal(str, str)   # still picture on the HUD: path, title
    _wake_btns_sig   = pyqtSignal()          # wake state resolved off-thread
    _video_close_sig = pyqtSignal()
    _video_mute_sig  = pyqtSignal(bool)
    _video_seek_sig  = pyqtSignal(float, bool)          # seconds, relative
    _video_pause_sig = pyqtSignal(bool)
    _clipboard_sig  = pyqtSignal(str)        # clipboard text changed (thread-safe)
    _confirm_sig    = pyqtSignal(str, str)   # (title, detail) — irreversible-action gate
    _confirm_hide_sig = pyqtSignal()
    _wake_dl_sig    = pyqtSignal(bool, str)  # wake-word install finished (ok, message)
    _quiz_sig       = pyqtSignal(str, object, object)  # (topic, questions, grader)
    _quiz_hide_sig  = pyqtSignal()
    _review_sig     = pyqtSignal(str, str, object, object)  # document review payload
    _attendance_sig = pyqtSignal(object)     # classroom attendance snapshot (thread-safe)
    _sensors_sig    = pyqtSignal(object)     # active sensors snapshot from core.sensors
    _board_action_sig = pyqtSignal(str, object)  # thread-safe Smart Blackboard commands

    def __init__(self, face_path: str):
        super().__init__()
        ensure_app_fonts(QApplication.instance())
        self._face_path = face_path

        # Load customization from config
        _cfg = _read_full_config()
        self._assistant_name = str(_cfg.get("assistant_name") or "").strip() or APP_VERSION
        _display = self._assistant_name.upper()

        self._mode = "assistant"
        self._user_name = str(_cfg.get("user_name") or "").strip()
        self._history = []
        self._saved_float_position = _cfg.get("floating_position")
        self.on_new_conversation = None
        set_appearance(LOOK.get("appearance", "dark"))
        # Apply the saved UI colour BEFORE panels/stylesheets are built
        _ui_color = (_cfg.get("ui_color") or "").strip()
        if _ui_color and _ui_color.lower() != DEFAULT_UI_COLOR:
            apply_ui_accent(_ui_color)

        self._update_window_title()
        self.setMinimumSize(_MIN_W, _MIN_H)
        self.resize(_DEFAULT_W, _DEFAULT_H)

        screen = QApplication.primaryScreen().availableGeometry()
        self.resize(min(screen.width(), _DEFAULT_W), min(screen.height(), _DEFAULT_H))
        self.move(screen.center() - self.rect().center())

        self.on_text_command   = None
        self.on_remote_clicked = None   # callable: () -> (url, key) | None
        self.on_interrupt      = None   # callable: () -> None — stop JARVIS mid-speech
        self.on_voice_change   = None   # callable: () -> None — rebuild session with new voice
        self.on_audio_device_change = None  # callable: () -> None — reopen audio streams
        self._confirm_overlay  = None   # live ConfirmBanner, if one is on screen
        self.get_plugins       = None   # callable: () -> list[dict], set by JarvisLive
        self.get_plugin_settings = None # callable: () -> list[dict] settings schemas, set by JarvisLive
        self.on_wake_toggle    = None   # callable: (enable: bool) -> str, set by JarvisLive
        self.on_wake_manual    = None   # callable: () -> None — manual sleep/wake
        self.on_push_to_talk   = None   # callable: (enable: bool) -> str scope
        self.ptt_hold          = None   # callable: (held: bool) -> None — windowed chord
        self.wake_get_state    = None   # callable: () -> dict {enabled, awake, ready}
        self._muted            = False
        # Thin log dispatcher: all log lines travel on _log_sig to both the
        # conversation and system-log views (and nothing recurses).
        self._log = _LogRouter(self._log_sig)
        self._current_file: str | None = None
        self._remote_overlay: RemoteKeyOverlay | None = None
        self._customize_overlay: CustomizeOverlay | None = None

        # Mark 58: the window's ground is painted (gui/look.HudRoot) and
        # every panel on it is transparent, so the whole window is one scene.
        central = HudRoot()
        self.setCentralWidget(central)

        root = QVBoxLayout(central)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        header = self._build_header()

        body = QHBoxLayout()
        body.setContentsMargins(12, 12, 12, 12)
        body.setSpacing(0)
        self._main_split = FluidSplitter(Qt.Orientation.Horizontal, handle_width=12)
        _saved_pw = (_read_full_config().get("pane_widths") or {})
        self._pane_widths = {
            "sidebar": max(184, min(420, int(_saved_pw.get("sidebar", 248) or 248))),
            "chat": max(260, min(720, int(_saved_pw.get("chat", 400) or 400))),
            "utility": max(240, min(580, int(_saved_pw.get("utility", 320) or 320))),
        }
        self._pane_save_tmr = QTimer(self)
        self._pane_save_tmr.setSingleShot(True)
        self._pane_save_tmr.setInterval(400)
        self._pane_save_tmr.timeout.connect(self._persist_pane_widths)
        self._chat_was_shown = False

        # Playbill shell: a resizable nav rail leads the window. The panels are built
        # here and move into the right-rail page stack (built below).
        self._left_panel = self._build_left_panel()
        self._left_panel.hide()
        self._nav_rail = Sidebar(self._assistant_name, self._user_name,
                                 getattr(self, "_engine_label", "Gemini Live"))
        self._nav_rail.set_expanded_width(self._pane_widths["sidebar"])
        self._nav_rail.destination.connect(self._on_nav)
        self._main_split.addWidget(self._nav_rail)

        # Center column: HUD + resizable content panel via QSplitter
        self.hud = HudCanvas(face_path, _display)
        self.hud.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self._content_panel = self._build_content_panel()
        self._quiz_panel = self._build_quiz_panel()

        # Live camera container — replaces HUD when camera stream is active
        _cam_cont = QWidget()
        _cam_cont.setStyleSheet(f"background: {C.PANEL}; border-radius: 22px;")
        _cam_v = QVBoxLayout(_cam_cont)
        _cam_v.setContentsMargins(12, 8, 12, 12)
        _cam_v.setSpacing(6)
        _cam_hdr = QHBoxLayout()
        _cam_hdr.setContentsMargins(4, 2, 4, 2)
        _cam_title = QLabel("Camera feed")
        _cam_title.setFont(px_font(13, QFont.Weight.DemiBold))
        _cam_title.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        _cam_hdr.addWidget(_cam_title)
        _cam_hdr.addStretch()
        _cam_x = PillActionButton("Close", self.stop_camera_stream, icon="close", height=28, ghost=True)
        _cam_hdr.addWidget(_cam_x)
        _cam_v.addLayout(_cam_hdr)
        self._cam_live_lbl = QLabel()
        self._cam_live_lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._cam_live_lbl.setStyleSheet("background: transparent;")
        self._cam_live_lbl.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _cam_v.addWidget(self._cam_live_lbl, stretch=1)

        # ── Video surface ────────────────────────────────────────────────
        self._video_split = False        # is the sound a separate stream?
        self._video_auto_muted = False   # did JARVIS close the mic, or the user?
        self._video_on = False
        self._video_cont = QWidget()
        self._video_cont.setStyleSheet(f"background: {C.PANEL}; border-radius: 22px;")
        _vid_v = QVBoxLayout(self._video_cont)
        _vid_v.setContentsMargins(12, 8, 12, 12)
        _vid_v.setSpacing(6)

        _vid_hdr = QHBoxLayout()
        self._video_title = QLabel("Video")
        self._video_title.setFont(px_font(13, QFont.Weight.DemiBold))
        self._video_title.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        _vid_hdr.addWidget(self._video_title)
        _vid_hdr.addStretch()

        self._video_mute_btn = PillActionButton("Sound off", self._toggle_video_mute,
                                                icon="volume_off", height=28, ghost=True)
        _vid_hdr.addWidget(self._video_mute_btn)

        _vid_x = PillActionButton("Close", self.stop_video, icon="close", height=28, ghost=True)
        _vid_hdr.addWidget(_vid_x)
        _vid_v.addLayout(_vid_hdr)

        # A GRAPHICS ITEM, NOT A QVideoWidget.
        #
        # QVideoWidget gets a native window of its own, and a native window
        # is painted by the compositor above every ordinary widget that
        # shares the screen with it — so the settings drawer opened
        # *underneath* the video and raise_() could not help, because the
        # two are not in the same painting order at all. A video item drawn
        # into a QGraphicsView goes through Qt's own painter like any other
        # widget, and anything laid over it stays over it.
        #
        # The surface is built whether or not Qt can play video, because a
        # STILL PICTURE needs a scene and a view and nothing else. A Qt
        # install without the multimedia plugins can still put a photo where
        # the avatar sits, and `generate_image` has been looking for somewhere
        # to show its own output since Mark LV.
        self._video_scene = QGraphicsScene(self)
        self._image_item = QGraphicsPixmapItem()
        self._image_item.setTransformationMode(
            Qt.TransformationMode.SmoothTransformation)
        self._image_item.setVisible(False)
        self._video_scene.addItem(self._image_item)
        self._video_widget = QGraphicsView(self._video_scene)
        self._video_widget.setStyleSheet("background: #000; border: none;")
        self._video_widget.setFrameShape(QGraphicsView.Shape.NoFrame)
        self._video_widget.setHorizontalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._video_widget.setVerticalScrollBarPolicy(
            Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self._video_widget.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        _vid_v.addWidget(self._video_widget, stretch=1)

        if HAVE_VIDEO:
            self._video_item = QGraphicsVideoItem()
            self._video_scene.addItem(self._video_item)

            self._video_audio = QAudioOutput()
            self._video_audio.setMuted(True)
            self._video_player = QMediaPlayer()
            self._video_player.setVideoOutput(self._video_item)
            # Keep the picture filling the view as the window is resized.
            self._video_item.nativeSizeChanged.connect(self._fit_video)
            self._video_player.setAudioOutput(self._video_audio)
            self._video_player.errorOccurred.connect(self._on_video_error)
            # Where the video is, kept on the Qt thread so video_state() can be
            # read from any thread without touching the player.
            self._video_player.positionChanged.connect(self._on_video_position)
            self._video_player.durationChanged.connect(self._on_video_duration)
            self._video_player.playbackStateChanged.connect(self._on_video_playback)

            # A SECOND player, for sound that arrives separately.
            #
            # YouTube no longer serves a single stream carrying both picture and
            # sound — not for new uploads and not for old ones; checked against
            # three videos including the oldest on the site, and every one of
            # them offered zero combined formats. Picture and sound are two
            # URLs, so they are two players, started together and nudged back
            # into line by the timer below.
            #
            # A local file or a direct video URL still uses the first player
            # alone: one stream, one player, nothing to synchronise.
            self._video_sound = QMediaPlayer()
            self._video_sound_out = QAudioOutput()
            self._video_sound_out.setMuted(True)
            self._video_sound.setAudioOutput(self._video_sound_out)

            self._video_sync = QTimer(self)
            self._video_sync.setInterval(1000)
            self._video_sync.timeout.connect(self._sync_video_sound)
        else:
            # Pictures still work; only the moving ones are missing, and the
            # open path says so when one is actually asked for.
            self._video_item = None
            self._video_player = None
            self._video_audio = None
            self._video_sound = None
            self._video_sound_out = None
            self._video_sync = None

        # Stack: 0 = animated HUD, 1 = live camera, 2 = video
        self._hud_cam_stack = QStackedWidget()
        self._hud_cam_stack.addWidget(self.hud)
        self._hud_cam_stack.addWidget(_cam_cont)
        self._hud_cam_stack.addWidget(self._video_cont)

        # Playbill stage well: flat matte C.BG with a brass hairline frame.
        self._stage_well = StageWell()
        self._stage_well.add_stage(self._hud_cam_stack)
        # One status pill under the avatar replaces the header badge and the
        # old right-panel mic button; click toggles the existing mic handler.
        self._status_pill = StatusPill()
        self._state_chip = self._status_pill
        self._status_pill.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._status_pill.setToolTip("Mute or unmute the microphone  [F4]")
        self._status_pill.setAccessibleName("Microphone status and mute")
        self._status_pill.clicked.connect(self._toggle_mute)
        self._stage_well.add_bottom(self._status_pill)

        self._center_split = QSplitter(Qt.Orientation.Vertical)
        self._center_split.setHandleWidth(10)
        self._center_split.setStyleSheet(f"""
            QSplitter::handle {{ background: transparent; }}
            QSplitter::handle:hover {{ background: {C.PRI_GHO}; }}
        """)
        self._center_split.addWidget(self._stage_well)
        self._center_split.addWidget(self._content_panel)
        self._center_split.addWidget(self._quiz_panel)
        self._center_split.setStretchFactor(0, 3)
        self._center_split.setStretchFactor(1, 1)
        self._center_split.setCollapsible(0, False)
        self._center_split.splitterMoved.connect(lambda *_a: self._update_connectors())
        self._hud_cam_stack.currentChanged.connect(lambda *_a: self._update_connectors())
        # Centre column: full-width minimal top bar above [Avatar-first stage | collapsible Chat drawer].
        self._chat_open = False
        self._chat_unread = 0
        self._center_col = QWidget()
        self._center_col.setStyleSheet("background: transparent;")
        _top_cc = QVBoxLayout(self._center_col)
        _top_cc.setContentsMargins(0, 0, 0, 0)
        _top_cc.setSpacing(0)
        _hdr_wrap = QWidget()
        _hdr_wrap.setStyleSheet("background: transparent;")
        _hw_lay = QHBoxLayout(_hdr_wrap)
        _hw_lay.setContentsMargins(8, 0, 4, 4)
        _hw_lay.setSpacing(0)
        _hw_lay.addWidget(header)
        _top_cc.addWidget(_hdr_wrap, stretch=0)

        self._stage_split = FluidSplitter(Qt.Orientation.Horizontal, handle_width=12)
        _top_cc.addWidget(self._stage_split, stretch=1)

        self._stage_col = QWidget()
        self._stage_col.setMinimumWidth(280)
        self._stage_col.setStyleSheet("background: transparent;")
        _cc = QVBoxLayout(self._stage_col)
        _cc.setContentsMargins(4, 0, 4, 2)
        _cc.setSpacing(6)
        # Active screen/camera sensor indicator pill (restrained minimalist bar).
        self._sensor_bar = QFrame()
        self._sensor_bar.setObjectName("SensorBar")
        self._sensor_bar.setStyleSheet(
            f"#SensorBar {{ background: {C.PANEL2}; border: 1px solid {C.RED};"
            " border-radius: 18px; }"
        )
        _sb_lay = QHBoxLayout(self._sensor_bar)
        _sb_lay.setContentsMargins(14, 6, 10, 6)
        _sb_lay.setSpacing(10)
        self._sensor_dot = QLabel("●")
        self._sensor_dot.setFont(px_font(10))
        self._sensor_dot.setStyleSheet(f"color: {C.RED}; background: transparent; border: none;")
        _sb_lay.addWidget(self._sensor_dot)
        self._sensor_lbl = QLabel("Screen capture active")
        self._sensor_lbl.setFont(px_font(13, QFont.Weight.Medium))
        self._sensor_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        _sb_lay.addWidget(self._sensor_lbl)
        _sb_lay.addStretch()
        self._sensor_stop_btn = QPushButton("Stop sharing")
        self._sensor_stop_btn.setFixedHeight(26)
        self._sensor_stop_btn.setFont(px_font(12, QFont.Weight.Medium))
        self._sensor_stop_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self._sensor_stop_btn.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._sensor_stop_btn.setStyleSheet(
            f"QPushButton {{ background: transparent; color: {C.RED};"
            f" border: 1px solid {C.RED}; border-radius: 12px; padding: 0 10px; }}"
            f"QPushButton:hover {{ background: {C.RED}; color: {C.BG}; }}"
        )
        self._sensor_stop_btn.clicked.connect(self._stop_active_screen_task)
        _sb_lay.addWidget(self._sensor_stop_btn)
        self._sensor_bar.hide()

        _cc.addWidget(self._sensor_bar, stretch=0)
        # Smart Interactive Teaching Blackboard (separate tab/mode, lazy-visible).
        from gui.blackboard import SmartBlackboard
        self._board = SmartBlackboard()
        self._board.lesson_saved.connect(self._on_board_saved)
        self._board.ask_ai_requested.connect(self._on_board_ask_ai)
        self._board.back_to_avatar.connect(self._toggle_board)
        self._board.lesson_control_requested.connect(self._on_board_lesson_control)
        self._board.hide()
        _cc.addWidget(self._board, stretch=1)

        _cc.addWidget(self._center_split, stretch=1)
        self._home = self._build_home()
        _cc.addWidget(self._home)
        self._chat_dock = self._build_chat_dock()
        self._chat_dock.setMaximumWidth(680)
        self._chat_dock.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        composer_row = QHBoxLayout()
        composer_row.addStretch()
        composer_row.addWidget(self._chat_dock, 100)
        composer_row.addStretch()
        _cc.addLayout(composer_row)
        # Voice / floating control dock (shared single-session controls).
        self._voice_dock = VoiceControlDock()
        self._voice_dock.mute_btn.clicked.connect(self._toggle_mute)
        self._voice_dock.interrupt_btn.clicked.connect(self._do_interrupt)
        self._voice_dock.camera_btn.clicked.connect(self.start_camera_stream)
        self._voice_dock.screen_btn.clicked.connect(self._ask_about_screen)
        self._voice_dock.chat_btn.clicked.connect(self._toggle_voice)
        self._voice_dock.end_btn.clicked.connect(self._exit_voice_or_float)
        self._voice_dock.hide()
        vd_row = QHBoxLayout()
        vd_row.addStretch()
        vd_row.addWidget(self._voice_dock)
        vd_row.addStretch()
        _cc.addLayout(vd_row)
        # Optional compact input bar inside floating mode (toggled off by default).
        self._float_input_bar = QFrame()
        self._float_input_bar.setObjectName("FloatInputBar")
        self._float_input_bar.setStyleSheet(
            f"#FloatInputBar {{ background: {C.BAR_BG}; border: 1px solid {C.BORDER_A};"
            " border-radius: 20px; }"
        )
        fil = QHBoxLayout(self._float_input_bar)
        fil.setContentsMargins(10, 4, 6, 4)
        fil.setSpacing(6)
        self._float_input = QLineEdit()
        self._float_input.setPlaceholderText("Message...")
        self._float_input.setFont(px_font(13))
        self._float_input.setStyleSheet(
            f"QLineEdit {{ background: transparent; color: {C.TEXT}; border: none; }}")
        self._float_input.returnPressed.connect(self._send_float)
        fil.addWidget(self._float_input, 1)
        fsend = IconButton("send", 28, radius=14, filled=True)
        fsend.setToolTip("Send")
        fsend.clicked.connect(self._send_float)
        fil.addWidget(fsend)
        self._float_input_bar.hide()
        _cc.addWidget(self._float_input_bar)
        self._stage_split.addWidget(self._stage_col)
        self._stage_split.setStretchFactor(0, 1)

        self._main_split.addWidget(self._center_col)
        self._main_split.setStretchFactor(1, 1)

        self._right_panel = self._build_right_panel()
        self._main_split.addWidget(self._right_panel)
        self._main_split.setStretchFactor(2, 0)
        # Collapsible, drag-resizable right-side chat drawer (built after _right_panel
        # creates self._chat, placed inside _center_col so existing ancestry contracts hold).
        self._transcript = self._build_chat_drawer()
        self._stage_split.addWidget(self._transcript)
        self._stage_split.setStretchFactor(1, 0)
        self._transcript.hide()
        self._main_split.setSizes([self._pane_widths["sidebar"], max(520, self.width() - self._pane_widths["sidebar"]), 0])
        self._main_split.splitterMoved.connect(self._on_main_split_moved)
        self._stage_split.splitterMoved.connect(self._on_stage_split_moved)
        body.addWidget(self._main_split, stretch=1)
        self._hud_cam_stack.currentChanged.connect(lambda _: self._refresh_workspace())
        self._right_panel.hide()
        self._apply_look_modules()
        self._nav_rail.set_selected("chat")
        self._refresh_workspace()

        root.addLayout(body, stretch=1)
        footer = self._build_footer()
        footer.setParent(central)
        footer.hide()

        # Quick-access drawer (floating overlay, built after central widget layout is done)
        self._quick_drawer = self._build_quick_drawer()
        self._ctrl_drawer = self._build_controls_drawer()
        self._notice_popover = self._build_notice_popover()
        if self.hud._avatar is None and self.hud.hud_style == "face":
            self._show_notice("Face unavailable", "The fallback renderer is active. Check the NumPy installation and restart.", "warning")
        self._warm_wake_state()
        self._update_autostart_btn(self._check_autostart())
        from memory.config_manager import get_brief_enabled as _gbe
        self._update_brief_btn(_gbe())

        self._log._ai_name_lc = self._assistant_name.lower()
        self._chat._ai_name_lc = self._assistant_name.lower()
        self._sys_log._ai_name_lc = self._assistant_name.lower()

        self._clock_tmr = QTimer(self)
        self._clock_tmr.timeout.connect(self._tick_clock)
        self._clock_tmr.start(30000)
        self._tick_clock()

        # Metric update timer
        self._metric_tmr = QTimer(self)
        self._metric_tmr.timeout.connect(self._update_metrics)
        self._metric_tmr.start(2000)
        self._update_metrics()

        # Mark 58: the open apps, every 3 s, looked up on a worker thread and
        # handed back by signal.
        self._apps_sig.connect(self._show_apps)
        self._apps_busy = False
        self._apps_tmr = QTimer(self)
        self._apps_tmr.timeout.connect(self._poll_apps)
        if _OS == "Windows":
            self._apps_tmr.start(3000)
            QTimer.singleShot(1500, self._poll_apps)

        self._log_sig.connect(self._append_message)
        self._log_sig.connect(self._sys_log.append_line)
        self._state_sig.connect(self._apply_state)
        self._mute_sig.connect(self._set_muted)
        self._content_sig.connect(self._show_content)
        self._notice_sig.connect(self._show_notice)
        self._caption_sig.connect(self._apply_caption)
        self._codejob_sig.connect(self._show_code_job)
        self._reconfig_sig.connect(self._show_setup)
        self._camera_sig.connect(self._show_camera_frame)
        self._confirm_sig.connect(self._show_confirm_banner)
        self._confirm_hide_sig.connect(self._hide_confirm_banner)
        self._cam_stream_sig.connect(self._on_cam_stream)
        self._cam_frame_sig.connect(self._on_cam_frame)
        self._wake_btns_sig.connect(self._refresh_wake_btns)
        self._video_open_sig.connect(self._on_video_open)
        self._image_open_sig.connect(self._on_image_open)
        self._video_close_sig.connect(self._on_video_close)
        self._video_mute_sig.connect(self._on_video_mute)
        self._video_seek_sig.connect(self._on_video_seek)
        self._board_action_sig.connect(self._on_board_action)
        self._video_pause_sig.connect(self._on_video_pause)
        self._clipboard_sig.connect(self._show_clipboard_panel)
        self._wake_dl_sig.connect(self._on_wake_install_done)
        self._quiz_sig.connect(self._show_quiz)
        self._quiz_hide_sig.connect(self._hide_quiz)
        self._review_sig.connect(self._show_review)
        self._attendance_sig.connect(self._show_attendance)
        self._attendance_overlay = None
        self._sensors_sig.connect(self._on_sensors_changed)
        self._subscribe_sensors()
        self._cam_stop = threading.Event()

        # Camera preview overlay (child of central widget, positioned in resizeEvent)
        self._cam_preview = _CameraPreview(self.centralWidget())

        # Clipboard panel (child of central widget, bottom-center)
        self._clipboard_panel = ClipboardPanel(self.centralWidget())
        self._clipboard_panel.action_requested.connect(self._on_clipboard_action)
        QApplication.clipboard().dataChanged.connect(self._on_clipboard_changed)

        # What covers the window while a plugin holds the input lock
        # (core/inputlock) - Face Lock until it has seen the owner.
        from gui.lock_screen import LockScreen
        self._lock_screen = LockScreen(self.centralWidget())
        self._lock_screen.installEventFilter(self)

        self._overlay: SetupOverlay | None = None
        self._ready = self._check_config()
        if not self._ready:
            self._show_setup()

        sc_mute = QShortcut(QKeySequence("F4"), self)
        sc_mute.activated.connect(self._toggle_mute)
        sc_full = QShortcut(QKeySequence("F11"), self)
        sc_full.activated.connect(self._toggle_fullscreen)
        sc_intr = QShortcut(QKeySequence("Escape"), self)
        sc_intr.activated.connect(self._escape)

        # Mark 58: the start-up build, and the lines from the panels to the core.
        self._appearance_overlay = None
        from core.hotkey import qt_sequence
        used = {QKeySequence(key).toString() for key in ("Escape", "F4", "F11", qt_sequence())}
        configured = _cfg.get("ui_shortcuts")
        configured = configured if isinstance(configured, dict) else {}
        shortcuts = (
            ("search", "Ctrl+K", self._command_palette), ("sidebar", "Ctrl+B", self._toggle_sidebar),
            ("chat", "Ctrl+J", self._toggle_chat_drawer),
            ("board", "Ctrl+Shift+B", self._toggle_board),
            ("new", "Ctrl+N", self._new_chat), ("settings", "Ctrl+,", self._settings),
            ("mute", "Ctrl+M", self._toggle_mute), ("float", "Ctrl+Shift+Space", self._toggle_float),
        )
        for key, default, callback in shortcuts:
            chord = str(configured.get(key, default))
            seq = QKeySequence(chord)
            if seq.isEmpty() or not seq.toString() or seq.toString() in used:
                continue
            used.add(seq.toString())
            shortcut = QShortcut(seq, self)
            shortcut.setAutoRepeat(False)
            shortcut.activated.connect(lambda call=callback: self._workspace_shortcut(call))
        QApplication.instance().styleHints().colorSchemeChanged.connect(self._system_theme_changed)
        LOOK.on_change(lambda _k: self._on_look_changed(_k))
        QTimer.singleShot(0, self._update_connectors)
        QTimer.singleShot(250, self._start_boot)

    def _show_camera_frame(self, img_bytes: bytes):
        """Slot — display camera preview overlay (main thread)."""
        self._cam_preview.show_frame(img_bytes)
        cw = self.centralWidget()
        pw = _CameraPreview._W
        ph = self._cam_preview.height()
        self._cam_preview.setGeometry(
            cw.width() - self._right_panel.width() - pw - 22,
            cw.height() - ph - 28,
            pw, ph,
        )

    # --- Live camera stream in HUD area ------------------------------------
    def _on_cam_stream(self, start: bool) -> None:
        if start:
            self._hud_cam_stack.setCurrentIndex(1)
        else:
            if self._hud_cam_stack.currentIndex() == 1:
                self._hud_cam_stack.setCurrentIndex(0)
            self._cam_live_lbl.clear()

    def _on_cam_frame(self, data: bytes) -> None:
        px = QPixmap()
        px.loadFromData(data)
        if not px.isNull():
            w, h = self._cam_live_lbl.width(), self._cam_live_lbl.height()
            if w > 1 and h > 1:
                self._cam_live_lbl.setPixmap(
                    px.scaled(w, h,
                              Qt.AspectRatioMode.KeepAspectRatio,
                              Qt.TransformationMode.SmoothTransformation)
                )

    def start_camera_stream(self) -> None:
        if getattr(self, "_cam_worker", None) and self._cam_worker.is_alive():
            return
        self._cam_stop.clear()
        self._cam_stream_sig.emit(True)
        t = self._cam_worker = threading.Thread(target=self._cam_loop, daemon=True, name="cam-stream")
        t.start()

    def _cam_loop(self) -> None:
        try:
            import cv2
            # Reuse camera index detected by screen_processor (cached in api_keys.json)
            cam_idx = 0
            try:
                import json as _j
                cfg = _j.loads((CONFIG_DIR / "api_keys.json").read_text())
                cam_idx = int(cfg.get("camera_index", 0))
            except Exception:
                pass
            try:
                backend = cv2.CAP_DSHOW if _OS == "Windows" else cv2.CAP_ANY
            except AttributeError:
                backend = 0
            cap = cv2.VideoCapture(cam_idx, backend)
            if not cap.isOpened():
                cap = cv2.VideoCapture(0)
            if not cap.isOpened():
                return
            from core import sensors
            sensors.start("desktop_preview", "camera", stop=self.stop_camera_stream)
            # warm-up frames
            for _ in range(5):
                cap.read()
            while not self._cam_stop.wait(0.033) and cap.isOpened():
                ret, frame = cap.read()
                if ret and frame is not None:
                    _, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 65])
                    self._cam_frame_sig.emit(buf.tobytes())
            cap.release()
        except Exception as e:
            print(f"[Camera] Stream error: {e}")
        finally:
            from core import sensors
            sensors.stop("desktop_preview")
            self._cam_stream_sig.emit(False)

    def stop_camera_stream(self) -> None:
        self._cam_stop.set()

    # --- Video in the HUD area ---------------------------------------------
    #
    # Everything below runs on the Qt thread. Plugins and the assistant reach it
    # through the signals above, the same way every other panel is driven, so a
    # background thread never touches a widget.
    def _on_video_open(self, source: str, title: str, muted: bool,
                       audio_source: str = "") -> None:
        if not HAVE_VIDEO or not self._video_player:
            self._log.append_log("SYS: Video playback is not available in this Qt "
                           "install.")
            return
        # A video and the live camera cannot share the centre of the HUD.
        self._cam_stop.set()

        # A video's title is in its own language; left as written (see _show_content).
        self._video_title.setText(f"▶  {(title[:44] if title else 'VIDEO')}")
        self._video_split = bool(audio_source)
        self._video_kind = "video"
        self._video_pos_ms = self._video_dur_ms = 0
        self._video_paused = False
        # A picture may be on the surface; the two share it and only one can
        # be visible.
        self._image_item.setVisible(False)
        self._image_item.setPixmap(QPixmap())
        if self._video_item is not None:
            self._video_item.setVisible(True)
        self._video_mute_btn.setVisible(True)
        self._set_video_muted(bool(muted))

        url = (QUrl.fromLocalFile(source) if Path(source).exists()
               else QUrl(source))
        self._video_player.setSource(url)
        if self._video_split:
            self._video_sound.setSource(QUrl(audio_source))
        self._hud_cam_stack.setCurrentIndex(2)
        self._video_on = True
        # Re-run now that the video counts as playing: _set_video_muted ran
        # before this line and saw no video, so its mic check was a no-op.
        self._sync_mic_for_video()
        self._video_player.play()
        if self._video_split:
            self._video_sound.play()
            self._video_sync.start()

    def _on_image_open(self, path: str, title: str) -> None:
        """Put a still picture where the avatar sits.

        It shares the video's surface rather than adding a fourth page to the
        stack, for the reason the video shared the camera's: something takes
        the centre of the HUD for a while and then gives it back, and one
        mechanism for that cannot contradict itself. The close button, the
        stop command and the camera interlock all work on a picture already,
        because they were never about video.
        """
        pixmap = QPixmap(path)
        if pixmap.isNull():
            self._log.append_log(
                f"SYS: '{Path(path).name}' could not be shown — this Qt build "
                f"does not read that image format."
            )
            return

        self._cam_stop.set()            # the camera cannot share the centre
        if self._video_sync:
            self._video_sync.stop()
        for p in (self._video_player, self._video_sound):
            if p:
                p.stop()
                p.setSource(QUrl())
        self._video_split = False
        self._video_kind = "image"
        # Silence first: a video whose sound was on has the microphone closed,
        # and the picture replacing it must hand the microphone back.
        self._set_video_muted(True)
        self._video_mute_btn.setVisible(False)

        if self._video_item is not None:
            self._video_item.setVisible(False)
        self._image_item.setPixmap(pixmap)
        self._image_item.setVisible(True)
        self._video_title.setText(f"◧  {(title[:44] if title else 'PICTURE')}")
        self._hud_cam_stack.setCurrentIndex(2)
        self._video_on = True
        self._sync_mic_for_video()
        self._fit_video()

    def _fit_video(self, *_a) -> None:
        """Size whatever is on the surface to the panel, keeping its shape."""
        if not self._video_widget:
            return
        try:
            showing_image = self._image_item.isVisible()
            item = self._image_item if showing_image else self._video_item
            if item is None:
                return
            native = (QSizeF(self._image_item.pixmap().size()) if showing_image
                      else self._video_item.nativeSize())
            if native.isEmpty():
                return
            view = self._video_widget.viewport().size()
            scale = min(view.width() / native.width(),
                        view.height() / native.height())
            if showing_image:
                # A pixmap item has no setSize, so it is scaled instead — and
                # capped, because a thumbnail blown up to fill the panel looks
                # broken rather than large.
                item.setScale(min(scale, 2.0))
            else:
                item.setSize(QSizeF(native.width() * scale,
                                    native.height() * scale))
            self._video_scene.setSceneRect(item.sceneBoundingRect())
            self._video_widget.centerOn(item)
        except Exception:
            pass

    def _on_video_close(self) -> None:
        if self._video_sync:
            self._video_sync.stop()
        for p in (self._video_player, self._video_sound):
            if p:
                p.stop()
                p.setSource(QUrl())
        self._video_split = False
        self._video_on = False
        self._video_kind = ""
        self._image_item.setVisible(False)
        self._image_item.setPixmap(QPixmap())   # a full-resolution photo is MB
        if self._video_item is not None:
            self._video_item.setVisible(True)
        self._video_mute_btn.setVisible(True)
        self._hud_cam_stack.setCurrentIndex(0)
        self._sync_mic_for_video()      # gives the microphone back

    def _set_video_muted(self, muted: bool) -> None:
        """Silence whichever output is carrying the sound for this video."""
        muted = bool(muted)
        if self._video_audio:
            # When the sound is a separate stream this player has none, but
            # muting it too costs nothing and keeps the two paths identical.
            self._video_audio.setMuted(muted)
        if self._video_sound_out:
            self._video_sound_out.setMuted(muted)
        self._sync_video_mute_btn()
        self._sync_mic_for_video()

    def _on_video_mute(self, muted: bool) -> None:
        self._set_video_muted(muted)

    def _sync_mic_for_video(self) -> None:
        """Close the microphone while the video is making sound.

        JARVIS subtracts its OWN output from the microphone — that is what
        core/echo.py does — but a video plays through a different output
        entirely, so the guard has never heard of it and the assistant answers
        the film. There is no arrangement in which an open microphone and a
        loudspeaker in the same room do not do that.

        So the microphone closes for exactly as long as the sound is on, and
        opens again by itself the moment it goes off or the video is closed.
        Only if JARVIS closed it: a microphone the user muted themselves stays
        muted, and pressing the mute key during a video hands the decision back
        to them for good.
        """
        sound_on = bool(self._video_on and self._video_sound_out
                        and not self._video_sound_out.isMuted())
        if sound_on and not self._muted:
            self._video_auto_muted = True
            self._set_muted(True, "The video's sound is on — silence it, close "
                                  "it, or press F4 to talk. Typing still works.")
        elif not sound_on and self._video_auto_muted:
            self._video_auto_muted = False
            self._set_muted(False, "The video is quiet again.")

    def _sync_video_sound(self) -> None:
        """Keep the separate soundtrack in step with the picture.

        Two players started at the same moment do not stay together: they buffer
        independently, and measured on a real stream they were about half a
        second apart after nine seconds. So the sound is nudged back to the
        picture whenever it drifts far enough to hear — and only then, because
        correcting a smaller gap is itself audible.
        """
        if not (self._video_split and self._video_sound and self._video_player):
            return
        try:
            if self._video_player.playbackState() != QMediaPlayer.PlaybackState.PlayingState:
                return
            drift = self._video_sound.position() - self._video_player.position()
            if abs(drift) > 300:
                self._video_sound.setPosition(self._video_player.position())
        except Exception:
            pass

    def _sync_video_mute_btn(self) -> None:
        out = self._video_sound_out if self._video_split else self._video_audio
        muted = bool(out and out.isMuted())
        self._video_mute_btn.setText("Sound off" if muted else "Sound on")
        if hasattr(self._video_mute_btn, "set_icon"):
            self._video_mute_btn.set_icon("volume_off" if muted else "volume")

    def _toggle_video_mute(self) -> None:
        out = self._video_sound_out if self._video_split else self._video_audio
        if out:
            self._set_video_muted(not out.isMuted())

    def _on_video_error(self, *_a) -> None:
        err = ""
        try:
            err = self._video_player.errorString()
        except Exception:
            pass
        self._log.append_log(f"SYS: The video could not be played{(' — ' + err) if err else ''}.")
        self._on_video_close()

    def stop_video(self) -> None:
        self._video_close_sig.emit()

    def video_is_playing(self) -> bool:
        return bool(self._video_on)

    # ── position and pause, asked for by voice ───────────────────────────────
    # "Skip ahead 30 seconds", "go to 1:20", "pause it": the player knows exactly
    # where it is, so these are exact — unlike a seek sent as arrow keys to some
    # other application.

    def _on_video_position(self, ms: int) -> None:
        self._video_pos_ms = int(ms)

    def _on_video_duration(self, ms: int) -> None:
        self._video_dur_ms = int(ms)

    def _on_video_playback(self, state) -> None:
        self._video_paused = state == QMediaPlayer.PlaybackState.PausedState

    def _on_video_seek(self, seconds: float, relative: bool) -> None:
        p = self._video_player
        if not (HAVE_VIDEO and p and self._video_on and getattr(self, "_video_kind", "") == "video"):
            return
        target = p.position() + seconds * 1000 if relative else seconds * 1000
        duration = p.duration()
        if duration > 0:
            target = min(target, max(0, duration - 500))
        target = int(max(0, target))
        p.setPosition(target)
        if self._video_split and self._video_sound:
            self._video_sound.setPosition(target)
        self._video_pos_ms = target

    def _on_video_pause(self, paused: bool) -> None:
        if not (HAVE_VIDEO and self._video_player and self._video_on
                and getattr(self, "_video_kind", "") == "video"):
            return
        players = [self._video_player] + ([self._video_sound] if self._video_split and self._video_sound else [])
        for player in players:
            player.pause() if paused else player.play()
        if self._video_split and self._video_sync:
            if paused:
                self._video_sync.stop()
            else:
                self._video_sync.start()

    def video_state(self) -> dict:
        """What is on the display: kind ('video' | 'image' | ''), position and
        duration in seconds, paused. Safe to read from any thread."""
        kind = getattr(self, "_video_kind", "") if self._video_on else ""
        return {"kind": kind,
                "position": getattr(self, "_video_pos_ms", 0) / 1000.0,
                "duration": getattr(self, "_video_dur_ms", 0) / 1000.0,
                "paused": bool(getattr(self, "_video_paused", False))}

    # ------------------------------------------------------------------
    # Icon generation — arc-reactor style, rendered with Pillow
    # ------------------------------------------------------------------
    @staticmethod
    def _build_jarvis_icon(out_path: Path) -> bool:
        """
        Render a JARVIS arc-reactor icon at 4× resolution and downsample
        for crisp results at all sizes. Saves a multi-res .ico to out_path.
        Returns True on success.
        """
        try:
            import math
            import PIL.Image
            import PIL.ImageDraw
            import PIL.ImageFilter
        except ImportError:
            return False

        CYAN   = (0, 212, 255)
        DIM    = (0, 100, 140)
        DARK   = (0, 6, 10)
        GLOW   = (0, 160, 200)
        WHITE  = (220, 240, 255)

        def _render(sz: int) -> PIL.Image.Image:
            S  = sz * 4                     # draw at 4× then downscale
            img = PIL.Image.new("RGBA", (S, S), (0, 0, 0, 0))
            d   = PIL.ImageDraw.Draw(img)
            cx = cy = S // 2

            # ── filled background circle ──────────────────────────────────
            R = S // 2 - 2
            d.ellipse([cx-R, cy-R, cx+R, cy+R], fill=(*DARK, 255))

            # ── outer border ring ─────────────────────────────────────────
            lw = max(2, S // 40)
            d.ellipse([cx-R, cy-R, cx+R, cy+R],
                      outline=(*CYAN, 220), width=lw)

            # ── mid decorative ring ───────────────────────────────────────
            R2 = int(R * 0.72)
            d.ellipse([cx-R2, cy-R2, cx+R2, cy+R2],
                      outline=(*DIM, 180), width=max(1, lw // 2))

            # ── 6 radial spokes (hex bolt) ────────────────────────────────
            R_inner = int(R * 0.30)
            R_outer = int(R * 0.62)
            spoke_w = max(1, S // 80)
            for i in range(6):
                angle = math.radians(i * 60 - 30)
                x1 = cx + int(R_inner * math.cos(angle))
                y1 = cy + int(R_inner * math.sin(angle))
                x2 = cx + int(R_outer * math.cos(angle))
                y2 = cy + int(R_outer * math.sin(angle))
                d.line([x1, y1, x2, y2], fill=(*GLOW, 200), width=spoke_w)

            # ── 6 tick marks on outer ring ────────────────────────────────
            for i in range(6):
                angle = math.radians(i * 60)
                for dr in range(lw * 2):
                    rx = (R - lw - dr)
                    d.point(
                        [cx + int(rx * math.cos(angle)),
                         cy + int(rx * math.sin(angle))],
                        fill=(*WHITE, 220),
                    )

            # ── inner glowing ring ────────────────────────────────────────
            Ri = int(R * 0.26)
            d.ellipse([cx-Ri, cy-Ri, cx+Ri, cy+Ri],
                      outline=(*CYAN, 255), width=max(2, lw))

            # ── core dot (flat matte, no glow) ────────────────────────────
            Rc = int(R * 0.13)
            d.ellipse([cx-Rc, cy-Rc, cx+Rc, cy+Rc], fill=(*WHITE, 255))

            # ── downscale to target size ──────────────────────────────────
            return img.resize((sz, sz), PIL.Image.LANCZOS)

        try:
            sizes  = [256, 128, 64, 48, 32, 16]
            frames = [_render(s) for s in sizes]
            frames[0].save(
                out_path,
                format="ICO",
                append_images=frames[1:],
                sizes=[(s, s) for s in sizes],
            )
            return True
        except Exception as e:
            print(f"[Shortcut] ⚠️  Icon generation failed: {e}")
            return False

    @staticmethod
    def _create_lnk_windows(lnk: str, target: str, args: str,
                             work_dir: str, icon_loc: str) -> None:
        """
        Create a Windows .lnk shortcut WITHOUT launching PowerShell or cmd.
        Tries win32com (pywin32) first; falls back to wscript.exe + VBScript.
        wscript.exe is a GUI-mode host — it never opens a console window.
        """
        # ── Option 1: pywin32 (pure Python COM, zero subprocess) ──────────
        try:
            from win32com.client import Dispatch   # type: ignore
            sh = Dispatch("WScript.Shell")
            sc = sh.CreateShortCut(lnk)
            sc.TargetPath       = target
            sc.Arguments        = f'"{args}"'
            sc.WorkingDirectory = work_dir
            sc.Description      = "Veridic 1.0 AI Assistant"
            sc.IconLocation     = icon_loc
            sc.save()
            return
        except ImportError:
            pass

        # ── Option 2: wscript.exe + VBScript (always available on Windows,
        #    GUI-mode executable — never opens a console window) ────────────
        vbs = "\n".join([
            'Set ws = CreateObject("WScript.Shell")',
            f'Set sc = ws.CreateShortcut("{lnk}")',
            f'sc.TargetPath = "{target}"',
            f'sc.Arguments = Chr(34) & "{args}" & Chr(34)',
            f'sc.WorkingDirectory = "{work_dir}"',
            'sc.Description = "Veridic 1.0 AI Assistant"',
            f'sc.IconLocation = "{icon_loc}"',
            'sc.Save',
        ])
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".vbs")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                f.write(vbs)
            proc = subprocess.Popen(
                ["wscript.exe", "/nologo", tmp],
                creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NO_WINDOW,
            )
            proc.wait(timeout=10)
        finally:
            try:
                os.unlink(tmp)
            except Exception:
                pass

    @staticmethod
    def _get_desktop_dir() -> Path:
        """
        Resolve the user's REAL desktop directory instead of assuming
        ~/Desktop, which breaks when:
          • OneDrive "Known Folder Move" relocates the desktop
            (C:/Users/x/OneDrive/Desktop) — very common on Win 10/11;
          • the XDG desktop is localized on Linux (~/Masaüstü,
            ~/Schreibtisch, ~/Bureau, …).
        Falls back to ~/Desktop only as a last resort.
        """
        home = Path.home()
        _os = platform.system()

        if _os == "Windows":
            # ── 1) SHGetKnownFolderPath(FOLDERID_Desktop) — the canonical
            #       answer; follows OneDrive redirection. No dependencies. ──
            try:
                import ctypes
                from ctypes import wintypes

                class _GUID(ctypes.Structure):
                    _fields_ = [("Data1", wintypes.DWORD),
                                ("Data2", wintypes.WORD),
                                ("Data3", wintypes.WORD),
                                ("Data4", ctypes.c_ubyte * 8)]

                # FOLDERID_Desktop {B4BFCC3A-DB2C-424C-B029-7FE99A87C641}
                fid = _GUID(0xB4BFCC3A, 0xDB2C, 0x424C,
                            (ctypes.c_ubyte * 8)(0xB0, 0x29, 0x7F, 0xE9,
                                                 0x9A, 0x87, 0xC6, 0x41))
                buf = ctypes.c_wchar_p()
                if ctypes.windll.shell32.SHGetKnownFolderPath(
                        ctypes.byref(fid), 0, None, ctypes.byref(buf)) == 0:
                    p = Path(buf.value)
                    ctypes.windll.ole32.CoTaskMemFree(buf)
                    if p.is_dir():
                        return p
            except Exception:
                pass

            # ── 2) Registry: User Shell Folders (may contain %VARS%) ──────
            try:
                import winreg
                with winreg.OpenKey(
                        winreg.HKEY_CURRENT_USER,
                        r"Software\Microsoft\Windows\CurrentVersion"
                        r"\Explorer\User Shell Folders") as key:
                    val, _t = winreg.QueryValueEx(key, "Desktop")
                p = Path(os.path.expandvars(val))
                if p.is_dir():
                    return p
            except Exception:
                pass

        elif _os == "Linux":
            # ── xdg-user-dir honours localized names (~/Masaüstü, …) ──────
            try:
                out = subprocess.run(["xdg-user-dir", "DESKTOP"],
                                     capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5)
                p = Path(out.stdout.strip())
                if out.stdout.strip() and p != home and p.is_dir():
                    return p
            except Exception:
                pass
            try:
                cfg = home / ".config" / "user-dirs.dirs"
                for line in cfg.read_text(encoding="utf-8").splitlines():
                    line = line.strip()
                    if line.startswith("XDG_DESKTOP_DIR"):
                        val = line.split("=", 1)[1].strip().strip('"')
                        p = Path(val.replace("$HOME", str(home)))
                        if p != home and p.is_dir():
                            return p
            except Exception:
                pass

        # macOS: ~/Desktop is always the real path (localization is
        # display-only). Everything else lands here as a last resort.
        return home / "Desktop"

    def _create_desktop_shortcut(self):
        """
        Create a desktop shortcut on Windows / macOS / Linux.
        Never opens a terminal, console, or PowerShell window on any platform.
        """
        import stat as _stat
        script  = Path(__file__).resolve().parent.parent / "main.py"
        python  = Path(sys.executable)
        desktop = self._get_desktop_dir()

        # Arc-reactor icon (.ico — also exported as .png for Linux/macOS)
        ico_path = Path(__file__).resolve().parent.parent / "config" / "jarvis.ico"
        if not ico_path.exists():
            self._build_jarvis_icon(ico_path)

        try:
            _os = platform.system()

            # ── Windows ───────────────────────────────────────────────────────
            if _os == "Windows":
                pythonw  = python.parent / "pythonw.exe"
                target   = str(pythonw if pythonw.exists() else python)
                lnk      = str(desktop / "Veridic 1.0.lnk")
                icon_loc = str(ico_path) if ico_path.exists() else f"{target},0"
                self._create_lnk_windows(lnk, target, str(script),
                                         str(script.parent), icon_loc)

            # ── macOS — proper .app bundle (no Terminal window) ───────────────
            elif _os == "Darwin":
                app     = desktop / "Veridic 1.0.app"
                mac_dir = app / "Contents" / "MacOS"
                res_dir = app / "Contents" / "Resources"
                mac_dir.mkdir(parents=True, exist_ok=True)
                res_dir.mkdir(exist_ok=True)

                # Launcher executable (bash — runs as background process,
                # macOS does NOT open Terminal for executables inside .app bundles)
                launcher = mac_dir / "veridic"
                launcher.write_text(
                    "#!/usr/bin/env bash\n"
                    f'cd "{script.parent}"\n'
                    f'exec "{python}" "{script}"\n'
                )
                launcher.chmod(launcher.stat().st_mode
                               | _stat.S_IEXEC | _stat.S_IXGRP | _stat.S_IXOTH)

                # Minimal Info.plist (required for .app recognition)
                (app / "Contents" / "Info.plist").write_text(
                    '<?xml version="1.0" encoding="UTF-8"?>\n'
                    '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                    '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                    '<plist version="1.0"><dict>\n'
                    '  <key>CFBundleExecutable</key><string>veridic</string>\n'
                    '  <key>CFBundleIdentifier</key>'
                    '<string>com.veridic.assistant</string>\n'
                    '  <key>CFBundleName</key><string>Veridic 1.0</string>\n'
                    '  <key>CFBundlePackageType</key><string>APPL</string>\n'
                    '  <key>CFBundleVersion</key><string>1.0</string>\n'
                    '</dict></plist>\n'
                )

                # Optional: copy icon as .icns (skip silently if Pillow is missing)
                try:
                    import PIL.Image
                    icns = res_dir / "AppIcon.icns"
                    PIL.Image.open(ico_path).save(icns, format="ICNS")
                    # Inject icon reference into plist
                    plist = app / "Contents" / "Info.plist"
                    txt = plist.read_text()
                    plist.write_text(
                        txt.replace(
                            '</dict></plist>',
                            '  <key>CFBundleIconFile</key>'
                            '<string>AppIcon</string>\n</dict></plist>\n',
                        )
                    )
                except Exception:
                    pass  # icon is optional

            # ── Linux — .desktop file (Terminal=false, no console) ────────────
            else:
                # Export .ico → .png for better desktop integration
                png_path = ico_path.with_suffix(".png")
                if not png_path.exists() and ico_path.exists():
                    try:
                        import PIL.Image
                        PIL.Image.open(ico_path).resize(
                            (256, 256), PIL.Image.LANCZOS
                        ).save(png_path, format="PNG")
                    except Exception:
                        png_path = ico_path  # fallback to .ico

                icon_line = f"Icon={png_path}\n" if png_path.exists() else ""
                desk = desktop / "veridic-1.0.desktop"
                desk.write_text(
                    "[Desktop Entry]\n"
                    "Name=Veridic 1.0\n"
                    f"Exec={python} {script}\n"
                    f"Path={script.parent}\n"
                    "Type=Application\n"
                    "Terminal=false\n"
                    "Categories=Utility;\n"
                    + icon_line
                )
                desk.chmod(desk.stat().st_mode | 0o755)

            self._log.append_log("SYS: Desktop shortcut created.")
        except Exception as e:
            self._log.append_log(f"ERR: Shortcut failed — {e}")

    def _toggle_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
        else:
            self.showFullScreen()

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._fit_side_columns()
        cw = self.centralWidget()
        for ov in self._popups():
            if ov.isVisible():
                self._fit_popup(ov)
        # Camera preview — bottom-right corner of the center/HUD area
        pw = _CameraPreview._W
        ph = self._cam_preview.height() or _CameraPreview._H
        self._cam_preview.setGeometry(
            cw.width() - self._right_panel.width() - pw - 22,
            cw.height() - ph - 28,
            pw, ph,
        )
        # Clipboard panel — bottom-center
        if hasattr(self, '_clipboard_panel') and self._clipboard_panel.isVisible():
            self._position_clipboard_panel()
        # Quick drawer — reposition if open
        if hasattr(self, '_quick_drawer') and self._quick_drawer.isVisible():
            self._position_quick_drawer()
        if hasattr(self, '_ctrl_drawer') and self._ctrl_drawer.isVisible():
            self._position_ctrl_drawer()
        if hasattr(self, '_notice_popover') and self._notice_popover.isVisible():
            self._position_notice_popover()
        self._fit_video()
        if hasattr(self, "_home") and hasattr(self, "hud"):
            normal = self._mode == "assistant"
            voice = self._mode == "voice"
            floating = self._mode == "floating"
            active = bool(self._chat._entries)
            avail_h = max(480, self.height())
            if floating:
                th = max(140, min(190, int(avail_h * 0.42)))
            elif voice:
                th = max(340, min(460, int(avail_h * 0.56)))
            elif normal and active:
                th = max(120, min(156, int(avail_h * 0.19)))
            else:
                th = max(270, min(340, int(avail_h * 0.42)))
            if abs(self.hud.face_height - th) > 4:
                self.hud.set_face_height(th, False)
        QTimer.singleShot(0, self._update_connectors)

    def _update_metrics(self):
        snap = _metrics.snapshot()

        cpu, mem = snap["cpu"], snap["mem"]
        self._g_cpu.set_value(cpu, f"{cpu:.0f}%")
        self._g_mem.set_value(mem, f"{mem:.0f}%")

        gpu = snap["gpu"]
        if gpu >= 0:
            self._g_gpu.set_value(gpu, f"{gpu:.0f}%")
        else:
            self._g_gpu.set_value(0, "N/A")

        tmp = snap["tmp"]
        self._row_temp.set_value(f"{tmp:.0f} °C" if tmp >= 0 else "N/A")

        # The disk the system runs from: amber from 85 %, where a full disk
        # starts to slow the computer down.
        if hasattr(self, "_g_disk"):
            try:
                root = os.environ.get("SystemDrive", "C:") + "\\" if _OS == "Windows" else "/"
                du = psutil.disk_usage(root)
                self._g_disk.set_value(du.percent, f"{du.percent:.0f}%")
            except Exception:
                self._g_disk.set_value(0, "N/A")

        # NET in MB/s: the graph scales itself, the panel header carries the figure
        net = snap["net"]
        self._net_spark.push(net)
        rate = f"{net * 1024:.0f} KB/s" if net < 1.0 else f"{net:.1f} MB/s"
        self._net_panel.set_code(rate)
        self._row_net.set_value(rate)
        # The centre core carries the same readings on its own arcs.
        try:
            self.hud.set_readouts(cpu, mem, rate)
        except Exception:
            pass

        try:
            elapsed = time.time() - psutil.boot_time()
            h = int(elapsed // 3600)
            m = int((elapsed % 3600) // 60)
            self._row_uptime.set_value(f"{h:02d}:{m:02d}", "GREEN")
        except Exception:
            self._row_uptime.set_value("--:--", "GREEN")

        try:
            self._row_proc.set_value(str(len(psutil.pids())))
        except Exception:
            self._row_proc.set_value("--")
        self._update_connectors()

    def _build_header(self) -> QWidget:
        """Minimal 56 px top bar: view title at left, quiet icon actions at right.
        Switches seamlessly to a compact draggable header in floating mode."""
        w = QWidget()
        self._header = w
        w.setFixedHeight(56)
        lay = QHBoxLayout(w)
        lay.setContentsMargins(6, 0, 4, 0)
        lay.setSpacing(6)
        self._title_lbl = QLabel("Assistant")
        self._title_lbl.setFont(px_font(15, QFont.Weight.DemiBold))
        self._title_lbl.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        lay.addWidget(self._title_lbl)
        self._sub_lbl = QLabel(w)
        self._clock_lbl = QLabel(w)
        self._date_lbl = QLabel(w)
        for label in (self._sub_lbl, self._clock_lbl, self._date_lbl):
            label.hide()
        lay.addStretch(1)
        self._style_switch = ModeSwitch(current=getattr(getattr(self, "hud", None), "hud_style", "face"))
        self._style_switch.picked.connect(self._set_hud_style)
        lay.addWidget(self._style_switch)
        self._float_pinned = True
        self._pin_btn = PillActionButton("", self._toggle_float_pin, icon="pin",
                                         height=32, radius=12, ghost=True, compact=True)
        self._pin_btn.setCheckable(True)
        self._pin_btn.setChecked(True)
        self._pin_btn.setToolTip("Always on top")
        self._pin_btn.setAccessibleName("Toggle always on top")
        self._pin_btn.hide()
        lay.addWidget(self._pin_btn)
        self._float_type_btn = PillActionButton("", self._toggle_float_input, icon="chat",
                                                height=32, radius=12, ghost=True, compact=True)
        self._float_type_btn.setToolTip("Type a message")
        self._float_type_btn.setAccessibleName("Toggle compact text input")
        self._float_type_btn.hide()
        lay.addWidget(self._float_type_btn)
        self._board_btn = PillActionButton("Board", self._toggle_board, icon="board",
                                           height=34, radius=12, ghost=True)
        self._board_btn.setCheckable(True)
        self._board_btn.setToolTip("Smart Teaching Blackboard  •  Ctrl+Shift+B")
        self._board_btn.setAccessibleName("Smart Teaching Blackboard")
        lay.addWidget(self._board_btn)
        self._chat_toggle_btn = PillActionButton("Chat", self._toggle_chat_drawer, icon="chat",
                                                 height=34, radius=12, ghost=True)
        self._chat_toggle_btn.setCheckable(True)
        self._chat_toggle_btn.setToolTip("Toggle chat drawer  •  Ctrl+J")
        self._chat_toggle_btn.setAccessibleName("Toggle chat drawer")
        lay.addWidget(self._chat_toggle_btn)
        self._share_btn = PillActionButton("Capture", self._capture_menu, icon="camera",
                                           height=34, radius=12, ghost=True)
        self._share_btn.setToolTip("Camera preview or ask about your screen")
        self._share_btn.setAccessibleName("Capture")
        lay.addWidget(self._share_btn)
        self._voice_btn = PillActionButton("Voice mode", self._toggle_voice, icon="voice",
                                           height=34, radius=12, ghost=True)
        self._voice_btn.setToolTip("Switch between conversation and immersive voice mode")
        self._voice_btn.setAccessibleName("Voice mode")
        lay.addWidget(self._voice_btn)
        self._float_btn = PillActionButton("Float", self._toggle_float, icon="pip",
                                           height=34, radius=12, ghost=True)
        self._float_btn.setToolTip("Floating assistant  •  Ctrl+Shift+Space")
        self._float_btn.setAccessibleName("Float")
        lay.addWidget(self._float_btn)
        self._notice_bell = NoticeBellButton()
        self._notice_bell.setToolTip("Notices")
        self._notice_bell.setAccessibleName("Notices")
        self._notice_bell.clicked.connect(self._toggle_notice_popover)
        lay.addWidget(self._notice_bell)
        return w

    def _build_home(self):
        panel = QWidget()
        lay = QVBoxLayout(panel)
        lay.setContentsMargins(0, 2, 0, 8)
        lay.setSpacing(2)
        self._greeting = QLabel()
        self._greeting.setTextFormat(Qt.TextFormat.PlainText)
        self._greeting.setFont(px_font(22, QFont.Weight.Medium))
        self._greeting.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self._greeting.setStyleSheet(f"color: {C.TEXT}; background: transparent;")
        lay.addWidget(self._greeting)
        prompt = QLabel("What can I help you with?")
        prompt.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prompt.setFont(px_font(13))
        prompt.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        lay.addWidget(prompt)
        return panel

    def _build_chat_drawer(self) -> QFrame:
        drawer = QFrame()
        drawer.setObjectName("ChatDrawer")
        drawer.setMinimumWidth(260)
        drawer.setMaximumWidth(720)
        drawer.setStyleSheet(
            f"#ChatDrawer {{ background: {C.PANEL}; border: 1px solid {C.BORDER};"
            " border-radius: 22px; }"
        )
        dlay = QVBoxLayout(drawer)
        dlay.setContentsMargins(16, 12, 14, 14)
        dlay.setSpacing(10)

        hdr = QHBoxLayout()
        hdr.setSpacing(6)
        title = QLabel("Chat")
        title.setFont(px_font(15, QFont.Weight.DemiBold))
        title.setStyleSheet(f"color: {C.TEXT}; background: transparent; border: none;")
        hdr.addWidget(title)
        hdr.addStretch(1)
        new_btn = PillActionButton("New", self._new_chat, icon="plus", height=28, radius=10, ghost=True)
        new_btn.setToolTip("Start a new conversation  •  Ctrl+N")
        hdr.addWidget(new_btn)
        close_btn = PillActionButton("", lambda: self._set_chat_open(False),
                                     icon="close", height=28, radius=10, ghost=True, compact=True)
        close_btn.setToolTip("Close chat drawer  •  Ctrl+J")
        close_btn.setAccessibleName("Close chat drawer")
        hdr.addWidget(close_btn)
        dlay.addLayout(hdr)

        self._chat_empty = QWidget()
        self._chat_empty.setStyleSheet("background: transparent; border: none;")
        elay = QVBoxLayout(self._chat_empty)
        elay.setContentsMargins(4, 24, 4, 8)
        elay.setSpacing(10)
        ehint = QLabel("Ask anything by voice or text.\nMessages and code appear here while the Avatar stays centered.")
        ehint.setWordWrap(True)
        ehint.setFont(px_font(13))
        ehint.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent; border: none;")
        elay.addWidget(ehint)
        elay.addSpacing(8)
        for label, icon, slot in (
            ("Summarize my screen", "screen", self._ask_about_screen),
            ("Help me code", "code", lambda: self._draft("Help me write or debug code for ")),
            ("Review a document", "file", self._browse_file),
            ("Plan my day", "calendar", lambda: self._draft("Help me plan my day.")),
        ):
            chip = PillActionButton(label, slot, icon=icon, height=36, radius=18)
            elay.addWidget(chip)
        elay.addStretch(1)
        dlay.addWidget(self._chat_empty, 1)

        self._chat.setMaximumWidth(16777215)
        self._chat.show()
        dlay.addWidget(self._chat, 1)
        return drawer

    def _set_chat_open(self, opened: bool) -> None:
        self._chat_open = bool(opened)
        if self._chat_open:
            self._chat_unread = 0
        self._refresh_workspace()

    def _toggle_board(self) -> None:
        if self._mode == "floating":
            self._toggle_float()
        self._mode = "assistant" if self._mode == "board" else "board"
        self._right_panel.hide()
        self._refresh_workspace()

    def _on_board_saved(self, rec: dict) -> None:
        title = rec.get("title", "Lesson")
        pages = rec.get("page_count", 1)
        pdf = " + PDF" if rec.get("pdf_path") else ""
        self._log.append_log(f"SYS: Saved Smart Blackboard lesson '{title}' ({pages}p{pdf}) — indexed for AI context.")

    def _on_board_ask_ai(self, prompt: str) -> None:
        if not prompt:
            return
        self._chat_open = True
        self._chat_unread = 0
        self._refresh_workspace()
        self._log.append_log(f"You: {prompt}")
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(prompt,), daemon=True).start()

    def _on_board_lesson_control(self, cmd: str) -> None:
        """Handle clicks on the Smart Blackboard's live co-teacher control bar."""
        raw_cmd = str(cmd or "").strip().lower()
        if raw_cmd == "toggle_ambient":
            from core.ambient_stage import get_ambient
            amb = get_ambient()
            new_on = not amb.is_enabled()
            amb.set_enabled(new_on)
            self._board.update_ambient_badge(amb.snapshot())
            self._log_sig.emit(f"SYS: Ambient Visual Stage Partner {'ON' if new_on else 'OFF'}.")
            return
        if raw_cmd == "open_backstage":
            if callable(self.on_remote_clicked):
                info = self.on_remote_clicked()
                if info and info[0]:
                    url, key = info[0], info[1]
                    self._show_notice(
                        "Backstage Glass ready",
                        f"Open {url}/backstage on your phone (pairing key: {key})",
                        "info",
                    )
                    return
            self._show_notice(
                "Backstage Glass",
                "Open Remote Control from the sidebar first to connect your teacher phone over LAN.",
                "info",
            )
            return
        action_map = {
            "prev": "prev_section",
            "pause": "pause",
            "resume": "resume",
            "next": "next_section",
            "detour": "detour",
            "promote_detour": "promote_detour",
            "dismiss_detour": "dismiss_detour",
            "stop": "stop",
            "send_pdf": "finish_and_send_pdf",
            "spot_bug": "spot_the_bug",
            "send_quiz": "send_exit_quiz",
            "intro": "introduce",
        }
        mapped = action_map.get(raw_cmd)
        if not mapped:
            return

        class _WinPlayerShim:
            def __init__(self, win):
                self._win = win

            def board_command(self, action: str, payload: dict | None = None) -> None:
                self._win._board_action_sig.emit(str(action or "open"), dict(payload or {}))

            def board_command_sync(self, action: str, payload: dict | None = None,
                                   timeout: float = 15.0) -> dict:
                from PyQt6.QtCore import QThread
                data = dict(payload or {})
                evt = threading.Event()
                result: dict = {}
                data["_done_event"] = evt
                data["_result"] = result
                app = QApplication.instance()
                if app is not None and QThread.currentThread() == app.thread():
                    self._win._on_board_action(str(action or "open"), data)
                    return result
                self._win._board_action_sig.emit(str(action or "open"), data)
                evt.wait(timeout=max(0.5, float(timeout or 15.0)))
                return result

            def write_log(self, text: str) -> None:
                self._win._log_sig.emit(str(text))

        def worker():
            try:
                from actions import live_teacher as lt
                msg = lt.execute({"action": mapped}, player=_WinPlayerShim(self))
                if msg:
                    self._log_sig.emit(f"VERIDIC: {msg}")
                    if mapped in ("introduce", "next_section", "prev_section", "spot_the_bug") and self.on_text_command:
                        if mapped == "introduce":
                            self.on_text_command(f"Introduce yourself naturally to the class and teacher using this script: {msg}")
                        else:
                            # Seamless UI-triggered narration while the laser tracks Veridic's voice!
                            marker = "Explanation to speak"
                            if marker in msg:
                                speak_part = msg.split(":", 1)[1].strip() if "Explanation to speak:" in msg else msg.split(marker, 1)[1].lstrip("(): ").strip()
                                if "\n[Teacher key" in speak_part:
                                    speak_part = speak_part.split("\n[Teacher key", 1)[0].strip()
                                if mapped == "spot_the_bug":
                                    if speak_part:
                                        self.on_text_command(
                                            f"Present this Spot-the-Bug challenge to the class WITHOUT revealing the answer or calling tools: {speak_part}"
                                        )
                                elif "Explanation to speak:" in msg:
                                    after = msg.split("Explanation to speak:", 1)[1].strip()
                                    if after:
                                        self.on_text_command(
                                            f"Explain what you just put on the Smart Blackboard naturally to the class (do not call tools): {after}"
                                        )
            except Exception as exc:
                self._log_sig.emit(f"ERR: Live lesson control failed: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_board_action(self, action: str, payload: object = None) -> None:
        """Thread-safe slot allowing voice/AI tools to open & drive Smart Blackboard live."""
        if not hasattr(self, "_board"):
            return
        data = payload if isinstance(payload, dict) else {}
        done_evt = data.get("_done_event")
        out_res = data.get("_result") if isinstance(data.get("_result"), dict) else None
        act = str(action or "open").strip().lower()
        try:
            if act in ("open", "draw", "write", "side_by_side", "new_page", "clear", "save",
                       "detour", "laser_point", "laser_tool", "prev_page", "next_page", "set_page",
                       "open_lab", "set_lab_params", "prepare_lecture"):
                if self._mode == "floating":
                    self._toggle_float()
                if self._mode != "board":
                    self._mode = "board"
                    self._right_panel.hide()
                    self._refresh_workspace()
            board = self._board
            if act == "prepare_lecture":
                board.prepare_lecture(data)
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "lesson_status":
                board.update_lesson_bar(data.get("snapshot") if "snapshot" in data else data)
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "ambient_status":
                board.update_ambient_badge(data.get("ambient") if "ambient" in data else data)
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "open_lab":
                ok = board.open_lab(str(data.get("kind") or "parabola"), data.get("params"))
                if out_res is not None:
                    out_res["ok"] = bool(ok)
                return
            if act == "set_lab_params":
                ok = board.set_lab_params(data.get("params") or {})
                if out_res is not None:
                    out_res["ok"] = bool(ok)
                return
            if act == "close_lab":
                board.close_lab()
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "laser_tool":
                board._select_tool("laser")
                board._flash_status("Laser pointer active")
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "laser_stop":
                board.canvas.stop_laser()
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "laser_pause":
                board.canvas.set_laser_paused(bool(data.get("paused", True)))
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "laser_point":
                cues = data.get("cues")
                if isinstance(cues, list) and cues:
                    n = board.canvas.run_laser_cues(
                        cues,
                        wait_for_writing=bool(data.get("wait_for_writing", True)),
                        speech_locked=bool(data.get("speech_locked", False)),
                    )
                    if out_res is not None:
                        out_res["ok"] = n > 0
                        out_res["queued"] = n
                    return
                target = data.get("target")
                if target is None and data.get("x") is not None and data.get("y") is not None:
                    target = (float(data["x"]), float(data["y"]))
                ok = board.canvas.point_laser_at(
                    target if target is not None else "",
                    mode=str(data.get("mode") or "point"),
                    hold_ms=int(data.get("hold_ms", 1600) or 1600),
                    label=str(data.get("label") or ""),
                )
                if out_res is not None:
                    out_res["ok"] = bool(ok)
                return
            if act == "detour":
                idx = board.start_detour(str(data.get("question") or data.get("title") or ""))
                if out_res is not None:
                    out_res["ok"] = True
                    out_res["page_idx"] = idx
                return
            if act == "promote_detour":
                ok = board.promote_detour()
                if out_res is not None:
                    out_res["ok"] = bool(ok)
                return
            if act == "dismiss_detour":
                ok = board.dismiss_detour()
                if out_res is not None:
                    out_res["ok"] = bool(ok)
                return
            if act == "prev_page":
                board._go_page(board.canvas.page_idx - 1)
                if out_res is not None:
                    out_res["ok"] = True
                    out_res["page_idx"] = board.canvas.page_idx
                return
            if act == "next_page":
                board._go_page(board.canvas.page_idx + 1)
                if out_res is not None:
                    out_res["ok"] = True
                    out_res["page_idx"] = board.canvas.page_idx
                return
            if act == "set_page":
                board._go_page(int(data.get("page_idx", 0)))
                if out_res is not None:
                    out_res["ok"] = True
                    out_res["page_idx"] = board.canvas.page_idx
                return
            if act == "draw":
                if data.get("new_page"):
                    board.canvas.add_page(title=str(data.get("title") or ""))
                    board._sync_page_label()
                if data.get("clear"):
                    board.canvas.clear_page()
                title = str(data.get("title") or "").strip()
                if title:
                    board.title_in.setText(title)
                if data.get("subject"):
                    board.subject_in.setText(str(data["subject"]))
                if data.get("grade"):
                    board.grade_in.setText(str(data["grade"]))
                spec = data.get("diagram")
                if isinstance(spec, dict):
                    animate = bool(data.get("animate", True))
                    board.add_ai_diagram(spec, animate=animate)
                    board._flash_status("Veridic is drawing..." if animate else "Added diagram to board.")
                    if data.get("auto_save"):
                        if animate:
                            board._pending_auto_save = True
                        else:
                            board.save_current(run_ai=False)
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "side_by_side":
                if data.get("new_page"):
                    board.canvas.add_page(title=str(data.get("title") or ""))
                    board._sync_page_label()
                title = str(data.get("title") or "").strip()
                if title:
                    board.title_in.setText(title)
                board.add_side_by_side(
                    data.get("diagram") if isinstance(data.get("diagram"), dict) else None,
                    str(data.get("content") or ""),
                    title=title,
                    animate=bool(data.get("animate", True)),
                )
                board._flash_status("Veridic is drawing side-by-side...")
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "new_page":
                board.canvas.add_page(title=str(data.get("title") or ""))
                board._sync_page_label()
                if out_res is not None:
                    out_res["ok"] = True
                    out_res["page_idx"] = board.canvas.page_idx
                return
            if act == "clear":
                board.canvas.clear_page()
                if out_res is not None:
                    out_res["ok"] = True
                return
            if act == "get_text":
                txt = board.get_taught_text(include_detours=bool(data.get("include_detours", False)))
                if out_res is not None:
                    out_res.update({
                        "ok": True,
                        "text": txt,
                        "topic": board.title_in.text().strip(),
                        "grade": board.grade_in.text().strip(),
                    })
                return
            if act == "save":
                title = str(data.get("title") or "").strip()
                if title and not board.title_in.text().strip():
                    board.title_in.setText(title)
                export_to = Path(str(data["_board_pdf_export"])) if data.get("_board_pdf_export") else None
                rec = board.save_current(run_ai=bool(data.get("run_ai", True)), export_pdf_to=export_to)
                if out_res is not None:
                    out_res.update({
                        "ok": True,
                        "id": rec.get("id", ""),
                        "title": rec.get("title", ""),
                        "page_count": rec.get("page_count", len(board.canvas.pages)),
                        "pdf_path": rec.get("pdf_path", ""),
                    })
                return
            if act == "write":
                if data.get("new_page"):
                    board.canvas.add_page(title=str(data.get("title") or ""))
                    board._sync_page_label()
                if data.get("clear"):
                    board.canvas.clear_page()
                title = str(data.get("title") or "").strip()
                if title and data.get("set_lesson_title", True):
                    board.title_in.setText(title)
                if data.get("subject"):
                    board.subject_in.setText(str(data["subject"]))
                if data.get("grade"):
                    board.grade_in.setText(str(data["grade"]))
                body = str(data.get("content") or "").strip()
                if body:
                    animate = bool(data.get("animate", True))
                    board.add_ai_note(
                        body,
                        title=title if data.get("show_title", True) else "",
                        animate=animate,
                        x=data.get("x"),
                        y=data.get("y"),
                        w=data.get("w"),
                        size=data.get("size"),
                        skip_page_guard=bool(data.get("skip_page_guard", False)),
                    )
                    cues = data.get("laser_cues")
                    if isinstance(cues, list) and cues:
                        board.canvas.run_laser_cues(
                            cues,
                            wait_for_writing=animate,
                            speech_locked=bool(data.get("speech_locked", False)),
                        )
                    board._flash_status("Veridic is writing..." if animate else "Added notes to board.")
                    if data.get("auto_save"):
                        if animate:
                            board._pending_auto_save = True
                        else:
                            board.save_current(run_ai=False)
                if out_res is not None:
                    out_res["ok"] = True
                    out_res["page_idx"] = board.canvas.page_idx
                return
            if out_res is not None:
                out_res["ok"] = True
        except Exception as exc:
            if out_res is not None:
                out_res["ok"] = False
                out_res["error"] = str(exc)
        finally:
            if done_evt is not None and hasattr(done_evt, "set"):
                done_evt.set()

    def _toggle_chat_drawer(self) -> None:
        if self._mode not in ("assistant", "board"):
            self._mode = "assistant"
            self._right_panel.hide()
            self._set_chat_open(True)
            return
        self._set_chat_open(not self._chat_open)

    def _ask_about_screen(self):
        if self._mode != "assistant":
            self._toggle_voice()
        self._draft("Please summarize what is on my screen.")

    def _send_float(self):
        txt = self._float_input.text().strip()
        if not txt:
            return
        if not self.on_text_command:
            self._show_notice("Assistant unavailable", "Connect an AI provider in Settings to send this message.", "warning")
            return
        self._float_input.clear()
        self._log.append_log(f"You: {txt}")
        threading.Thread(target=self.on_text_command, args=(txt,), daemon=True).start()

    def _toggle_float_input(self):
        show = self._float_input_bar.isHidden()
        self._float_input_bar.setVisible(show)
        if show:
            self._float_input.setFocus()

    def _toggle_float_pin(self):
        if self._mode != "floating":
            return
        self._float_pinned = not self._float_pinned
        self._pin_btn.setChecked(self._float_pinned)
        flags = Qt.WindowType.Tool
        if self._float_pinned:
            flags |= Qt.WindowType.WindowStaysOnTopHint
        self.setWindowFlags(flags)
        self.show()

    def _exit_voice_or_float(self):
        if self._mode == "floating":
            self._toggle_float()
        elif self._mode == "voice":
            self._toggle_voice()

    def _capture_menu(self):
        from PyQt6.QtWidgets import QMenu
        menu = QMenu(self)
        menu.setStyleSheet(
            f"QMenu {{ background: {C.CARD_BG}; color: {C.TEXT};"
            f" border: 1px solid {C.BORDER_A}; border-radius: 16px; padding: 6px; }}"
            f"QMenu::item {{ padding: 8px 14px; border-radius: 10px; }}"
            f"QMenu::item:selected {{ background: {C.SELECTED}; }}"
        )
        camera = menu.addAction("Open camera preview")
        screen = menu.addAction("Ask about my screen")
        selected = menu.exec(self._share_btn.mapToGlobal(self._share_btn.rect().bottomLeft()))
        if selected is camera:
            self.start_camera_stream()
        elif selected is screen:
            self._ask_about_screen()

    def _draft(self, text):
        self._input.setText(text)
        self._input.moveCursor(self._input.textCursor().MoveOperation.End)
        self._input.setFocus()
        self._sync_composer_actions()

    def _append_message(self, text):
        prev_n = len(self._chat._entries)
        self._chat.append_line(text)
        added = len(self._chat._entries) > prev_n
        if added and not (self._mode == "assistant" and self._chat_open):
            self._chat_unread += 1
        self._refresh_workspace()

    def _refresh_workspace(self):
        normal = self._mode == "assistant"
        board = self._mode == "board"
        voice = self._mode == "voice"
        floating = self._mode == "floating"
        active = bool(self._chat._entries)
        chat_shown = (normal or board) and self._chat_open
        media = self._hud_cam_stack.currentIndex() != 0
        if hasattr(self, "_board"):
            self._board.setVisible(board)
        self._center_split.setVisible(not board)
        self._home.setVisible(normal and not active and not media and not chat_shown)
        self._transcript.setVisible(chat_shown)
        if hasattr(self, "_chat_empty"):
            self._chat_empty.setVisible(not active)
        self._chat.setVisible(active)
        # Keep the Avatar / Orb large, dead-center, and completely visible at all times.
        avail_h = max(480, self.height())
        if floating:
            target_h = max(150, min(200, int(avail_h * 0.44)))
        elif voice:
            target_h = max(340, min(480, int(avail_h * 0.58)))
        elif chat_shown:
            target_h = max(250, min(380, int(avail_h * 0.45)))
        else:
            target_h = max(300, min(440, int(avail_h * 0.50)))
        self.hud.set_face_height(target_h, LOOK.motion > 0)
        # Show spoken captions below the Avatar whenever the Chat drawer is not
        # already streaming the same message list.
        self.hud.show_caption = not (chat_shown and active)
        self._stage_well.setMaximumHeight(16777215)
        if chat_shown and not self._chat_was_shown and hasattr(self, "_stage_split"):
            cw = max(260, min(720, int(self._pane_widths.get("chat", 400))))
            avail = max(600, self._center_col.width() or self.width())
            cw = min(cw, max(260, avail - 300))
            self._stage_split.setSizes([max(280, avail - cw - 12), cw])
        self._chat_was_shown = chat_shown
        if chat_shown and active:
            self._chat._refit_all()

        self._nav_rail.setVisible(normal)
        self._chat_dock.setVisible(normal)
        self._voice_dock.setVisible(voice or floating)
        self._voice_dock.set_compact(floating)
        busy = self.hud.state in ("SPEAKING", "THINKING", "PROCESSING")
        self._voice_dock.sync_state(self._muted, busy)
        if not floating:
            self._float_input_bar.hide()
        self._pin_btn.setVisible(floating)
        self._float_type_btn.setVisible(floating)
        self._style_switch.setVisible(not board)
        self._style_switch.set_compact(floating)
        self._style_switch.set_current(self.hud.hud_style, animate=False)
        if hasattr(self, "_board_btn"):
            self._board_btn.setVisible(not floating)
            self._board_btn.setChecked(board)
        if hasattr(self, "_chat_toggle_btn"):
            self._chat_toggle_btn.setVisible(not floating)
            self._chat_toggle_btn.setChecked(chat_shown)
            badge = f"Chat ({self._chat_unread})" if (self._chat_unread > 0 and not chat_shown) else "Chat"
            if self._chat_toggle_btn.text() != badge:
                self._chat_toggle_btn.setText(badge)
        self._share_btn.setVisible(not floating)
        self._voice_btn.setVisible(not floating)
        self._notice_bell.setVisible(not floating)
        self._chat_dock.setMaximumWidth(680)
        self._input.setVisible(normal)
        self._attach_btn.setVisible(normal)
        self._chat.set_partial(self.hud._caption_text if (normal or board) else "")
        self._voice_btn.setText("Voice mode" if not voice else "Conversation")
        self._voice_btn.set_icon("voice" if not voice else "chat")
        self._float_btn.setText("Expand" if floating else "Float")
        self._float_btn.set_icon("expand" if floating else "pip")
        self._title_lbl.setText(
            self._assistant_name if floating
            else ("Smart Blackboard" if board else ("Assistant" if normal else "Voice mode"))
        )
        self._title_lbl.setVisible(True)
        self._sync_composer_actions()
        self.hud.update()

    def _toggle_sidebar(self):
        self._sidebar_manual = True
        self._nav_rail.fold(not self._nav_rail.collapsed, LOOK.motion > 0)

    def _toggle_voice(self):
        if self._mode == "floating":
            self._toggle_float()
            self._mode = "voice"
        self._mode = "voice" if self._mode == "assistant" else "assistant"
        self._right_panel.hide()
        self._refresh_workspace()

    def _toggle_float(self):
        if self._restricted_overlay():
            return
        if self._mode != "floating" and any(w.isVisible() for w in self._popups()):
            return
        if self._mode == "floating":
            self._float_geometry = self.saveGeometry()
            position = [self.x(), self.y()]
            if position != self._saved_float_position:
                from memory.config_manager import update_config
                try:
                    update_config(floating_position=position)
                    self._saved_float_position = position
                except OSError:
                    self._log.append_log("SYS: Floating window position could not be saved.")
            self._mode = self._previous_mode
            self.setWindowFlags(self._normal_flags)
            self.setMinimumSize(_MIN_W, _MIN_H)
            self.restoreGeometry(self._normal_geometry)
        else:
            self._previous_mode = self._mode
            self._normal_geometry = self.saveGeometry()
            self._normal_flags = self.windowFlags()
            self._mode = "floating"
            self._float_pinned = True
            self._pin_btn.setChecked(True)
            self._right_panel.hide()
            self.setWindowFlags(Qt.WindowType.Tool | Qt.WindowType.WindowStaysOnTopHint)
            self.setMinimumSize(320, 300)
            self.resize(368, 448)
            if hasattr(self, "_float_geometry"):
                self.restoreGeometry(self._float_geometry)
            elif isinstance(self._saved_float_position, list) and len(self._saved_float_position) == 2:
                x, y = self._saved_float_position
                if all(isinstance(n, int) and abs(n) < 100000 for n in (x, y)):
                    bounds = QRect(x, y, self.width(), self.height())
                    if any(scr.availableGeometry().contains(bounds) for scr in QApplication.screens()):
                        self.move(x, y)
        self._refresh_workspace()
        self.show()

    def closeEvent(self, event):
        if self._mode == "floating":
            event.ignore()
            self._toggle_float()
        else:
            super().closeEvent(event)

    def _new_chat(self):
        if not self.on_new_conversation or not self.on_new_conversation():
            self._show_notice("Conversation unavailable", "Connect an AI provider to start a conversation.", "warning")
            return
        if self._chat._entries:
            self._history.insert(0, self._chat.toPlainText())
            del self._history[30:]
            first = self._chat._entries[0][2].splitlines()[0]
            recent = self._nav_rail.recent
            recent.setText(first[:25] + ("…" if len(first) > 25 else ""))
            recent.setToolTip("Previous conversation • " + first[:100])
            recent.show()
            if hasattr(self._nav_rail, "_recent_lbl") and not self._nav_rail.collapsed:
                self._nav_rail._recent_lbl.show()
        self._chat.clear()
        self._chat_open = False
        self._chat_unread = 0
        self._clear_file()
        self._input.clear()
        self._on_nav("chat")
        self._refresh_workspace()

    def eventFilter(self, obj, event):
        from PyQt6.QtCore import QEvent
        if obj is getattr(self, "_lock_screen", None) and event.type() == QEvent.Type.Show:
            modal = QApplication.activeModalWidget()
            if modal and hasattr(modal, "reject"):
                modal.reject()
        return super().eventFilter(obj, event)

    def _restricted_overlay(self):
        return any(widget is not None and widget.isVisible() for widget in (
            getattr(self, "_overlay", None), getattr(self, "_lock_screen", None),
            getattr(self, "_confirm_overlay", None)))

    def _workspace_shortcut(self, callback):
        if not self._restricted_overlay():
            callback()

    def _command_palette(self):
        items = [
            ("New conversation", "Ctrl+N", "plus", self._new_chat),
            ("Smart Teaching Blackboard", "Ctrl+Shift+B", "board", self._toggle_board),
            ("Toggle chat drawer", "Ctrl+J", "chat", self._toggle_chat_drawer),
            ("Voice mode", "Immersive voice view", "voice", self._toggle_voice),
            ("Switch to Living Orb", "Centrepiece", "orb", lambda: self._set_hud_style("orb")),
            ("Switch to Animated Avatar", "Centrepiece", "face", lambda: self._set_hud_style("face")),
            ("Floating assistant", "Ctrl+Shift+Space", "pip", self._toggle_float),
            ("Toggle sidebar", "Ctrl+B", "sidebar", self._toggle_sidebar),
            ("Toggle microphone", "Ctrl+M / F4", "mic", self._toggle_mute),
            ("Open camera preview", "Capture", "camera", self.start_camera_stream),
            ("Ask about my screen", "Capture", "screen", self._ask_about_screen),
            ("Settings", "Ctrl+,", "gear", self._settings),
            ("Appearance", "Theme, accent & avatar", "look", self._open_appearance),
            ("Switch dark / light theme", "Appearance", "moon",
             lambda: LOOK.set("appearance", "light" if LOOK.get("appearance", "dark") == "dark" else "dark")),
        ]
        for key, item in self._nav_rail.buttons.items():
            if key in ("toggle", "recent", "diagnostics", "new", "appearance", "setup"):
                continue
            if self._rail_page_enabled(key):
                items.append((item.text(), "Navigate", item.icon_kind,
                              lambda k=key: self._on_nav(k)))
        CommandPalette(items, parent=self).run()

    def _settings(self):
        dialog = SettingsDialog(self)
        self._settings_dialog = dialog
        dialog.exec()
        self._settings_dialog = None
        dialog.deleteLater()

    def _system_theme_changed(self, *_):
        if LOOK.get("appearance") == "system":
            self._on_look_changed("appearance")

    def _tick_clock(self):
        hour = time.localtime().tm_hour
        period = "morning" if hour < 12 else ("afternoon" if hour < 18 else "evening")
        name = f", {self._user_name}" if self._user_name else ""
        self._greeting.setText(f"Good {period}{name}.")
        self._clock_lbl.setText(time.strftime("%H:%M:%S"))
        self._date_lbl.setText(time.strftime("%a %d %b %Y"))

    @staticmethod
    def _subtitle(display: str) -> str:
        return "Personal AI Assistant"

    def _persist_pane_widths(self) -> None:
        try:
            from memory.config_manager import update_config
            update_config(pane_widths=dict(self._pane_widths))
        except Exception:
            pass

    def _on_main_split_moved(self, _pos: int, _index: int) -> None:
        sizes = self._main_split.sizes()
        if len(sizes) >= 1 and not self._nav_rail.collapsed and sizes[0] >= 184:
            self._pane_widths["sidebar"] = max(184, min(420, int(sizes[0])))
            self._nav_rail._expanded_width = self._pane_widths["sidebar"]
        if len(sizes) >= 3 and self._right_panel.isVisible() and sizes[2] >= 240:
            self._pane_widths["utility"] = max(240, min(580, int(sizes[2])))
        if hasattr(self, "_pane_save_tmr"):
            self._pane_save_tmr.start()

    def _on_stage_split_moved(self, _pos: int, _index: int) -> None:
        sizes = self._stage_split.sizes()
        if len(sizes) >= 2 and self._transcript.isVisible() and sizes[1] >= 260:
            self._pane_widths["chat"] = max(260, min(720, int(sizes[1])))
            self._chat._refit_all()
        if hasattr(self, "_pane_save_tmr"):
            self._pane_save_tmr.start()

    def _fit_side_columns(self) -> None:
        """Auto-fold sidebar on very narrow windows while preserving user-dragged pane widths."""
        W = self.width()
        if hasattr(self, "_nav_rail") and self._mode == "assistant" and not getattr(self, "_sidebar_manual", False):
            self._nav_rail.fold(W < 1080, False)
        if hasattr(self, "_right_panel"):
            self._right_panel.setMinimumWidth(240)
            self._right_panel.setMaximumWidth(580)

    # ── right-rail pages ─────────────────────────────────────────────────────
    _MODULE_PAGES = {"systems": "systems", "windows": "windows", "network": "network",
                     "status": "status", "tasks": "tasks"}

    def _rail_page_enabled(self, name: str) -> bool:
        mod = self._MODULE_PAGES.get(str(name or "").strip().lower())
        if mod is None:
            return True
        if mod == "windows" and _OS != "Windows":
            return False
        return LOOK.module_on(mod)

    def show_rail_page(self, name: str) -> None:
        """Select a right-rail page. Unknown or module-disabled pages are a
        no-op (the current page stays)."""
        key = str(name or "").strip().lower()
        page = getattr(self, "_rail_pages", {}).get(key)
        if page is None or not self._rail_page_enabled(key):
            return
        was_hidden = not self._right_panel.isVisible()
        self._right_panel.show()
        if was_hidden and hasattr(self, "_main_split"):
            sizes = self._main_split.sizes()
            total = max(self.width(), sum(sizes))
            sw = self._nav_rail.width() if self._nav_rail.isVisible() else 0
            uw = max(240, min(580, int(self._pane_widths.get("utility", 320))))
            self._main_split.setSizes([sw, max(360, total - sw - uw - 24), uw])
        self._rail_stack.setCurrentWidget(page)
        self._rail_page = key
        if hasattr(self, "_nav_rail"):
            self._nav_rail.set_selected(key)

    def _apply_look_modules(self) -> None:
        """LOOK module toggles hide the matching nav item and page; the rail
        always marks the page that is actually showing (including at start-up)."""
        if not hasattr(self, "_nav_rail"):
            return
        for mod in ("systems", "windows", "network", "status", "tasks"):
            btn = self._nav_rail.buttons.get(mod)
            if btn is not None:
                btn.setVisible(self._rail_page_enabled(mod))
        cur = getattr(self, "_rail_page", "activity")
        if not self._rail_page_enabled(cur):
            self.show_rail_page("activity")
        else:
            self._nav_rail.set_selected(cur if self._right_panel.isVisible() else "chat")

    def _restore_nav_selection(self) -> None:
        """Action destinations (chat, notices, drawers) do not change the rail
        page, so the rail keeps marking the page that is on screen."""
        if hasattr(self, "_nav_rail"):
            self._nav_rail.set_selected(self._rail_page if self._right_panel.isVisible() else "chat")

    def _on_nav(self, page: str) -> None:
        """Sidebar destination. Chat shows the conversation tab and focuses
        the input; page destinations select a right-rail page; Setup and
        Controls open their drawers."""
        actions = {"new": self._new_chat, "toggle": self._toggle_sidebar, "setup": self._settings,
                   "memory": self._open_memory_panel, "plugins": self._open_plugin_manager,
                   "appearance": self._open_appearance}
        if page in actions:
            self._restore_nav_selection()
            actions[page]()
            return
        if page == "diagnostics":
            self._nav_rail.diagnostic_group.setVisible(self._nav_rail.diagnostic_group.isHidden())
            return
        if page == "recent":
            page = "history"
        if page == "history":
            self._filter_history(self._history_search.text() if hasattr(self, "_history_search") else "")
        if page == "chat":
            self._right_panel.hide()
            self._rail_page = "chat"
            self._show_log_tab("conversation")
            self._restore_nav_selection()
            if hasattr(self, "_input"):
                self._input.setFocus()
            return
        if page == "notices":
            self._restore_nav_selection()
            self._toggle_notice_popover()
            return
        if page in getattr(self, "_rail_pages", {}):
            if self._rail_page_enabled(page):
                self.show_rail_page(page)
                if page == "activity":
                    self._show_log_tab("system")
            else:
                self._restore_nav_selection()
            return
        if page == "controls":
            self._restore_nav_selection()
            if hasattr(self, "_ctrl_btn"):
                self._ctrl_btn.setChecked(True)
            self._toggle_controls(True)
            return
        self._restore_nav_selection()

    def _filter_history(self, query: str) -> None:
        q = (query or "").strip().lower()
        entries = [h for h in self._history if not q or q in h.lower()]
        empty = "No matching conversations." if q else "No previous conversations in this session."
        self._history_text.setPlainText("\n\n────────\n\n".join(entries) or empty)

    def _refresh_identity_rows(self) -> None:
        """Engine and voice, read from config — on start and whenever they change."""
        try:
            from memory.config_manager import get_provider_mode, get_voice
            mode = str(get_provider_mode() or "gemini")
            engine = "Gemini Live" if mode == "gemini" else f"Local {mode.capitalize()}"
            voice = str(get_voice() or "--").upper()
        except Exception:
            engine, voice = "Gemini Live", "--"
        self._engine_label = engine
        if hasattr(self, "_nav_rail") and hasattr(self._nav_rail, "set_profile"):
            self._nav_rail.set_profile(self._user_name, engine)
        if hasattr(self, "_row_engine"):
            self._row_engine.set_value(engine.upper(), "PRI")
            self._row_voice.set_value(voice)
        self._refresh_status_strip()

    def _refresh_status_strip(self) -> None:
        if not hasattr(self, "_status_strip"):
            return
        self._status_strip.set_items([
            (f"ENGINE · {getattr(self, '_engine_label', 'GEMINI LIVE')}", "GREEN"),
            (f"PROTOCOL · {APP_PROTOCOL}", "PRI"),
        ])

    def _build_left_panel(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        w.setFixedWidth(200)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        sysp = HoloPanel("SYSTEMS", "LIVE")
        self._sys_panel = sysp
        sysp.set_side("left", 1)
        grid_w = QWidget()
        grid_w.setStyleSheet("background: transparent;")
        grid = QGridLayout(grid_w)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setSpacing(2)
        self._g_cpu = RingGauge("CPU")
        self._g_mem = RingGauge("MEMORY")
        self._g_gpu = RingGauge("GPU")
        self._g_disk = RingGauge("DISK")
        for i, g in enumerate((self._g_cpu, self._g_mem, self._g_gpu, self._g_disk)):
            grid.addWidget(g, i // 2, i % 2)
        sysp.body.addWidget(grid_w)
        lay.addWidget(sysp)

        # The open apps, as tiles: a click brings that app to the front
        # (actions/window_control - never the assistant's own windows).
        self._apps_panel = HoloPanel("WINDOWS", "")
        self._apps_panel.set_side("left", 2)
        self._app_tiles = AppTiles()
        self._app_tiles.picked.connect(self._focus_app)
        self._apps_panel.body.addWidget(self._app_tiles)
        self._apps_panel.setVisible(_OS == "Windows")
        lay.addWidget(self._apps_panel)

        self._net_panel = HoloPanel("NETWORK", "--")
        self._net_panel.set_side("left", 3)
        self._net_spark = Sparkline(samples=60, floor=0.25)
        self._net_panel.body.addWidget(self._net_spark)
        lay.addWidget(self._net_panel)

        stp = HoloPanel("STATUS", "")
        self._status_panel = stp
        stp.set_side("left", 4)
        os_name = {"Windows": "WINDOWS", "Darwin": "MACOS", "Linux": "LINUX"}.get(_OS, _OS.upper())
        self._row_uptime = DataRow("UPTIME", "--:--", "GREEN")
        self._row_temp = DataRow("CPU TEMP", "--")
        self._row_proc = DataRow("PROCESSES", "--")
        self._row_net = DataRow("NETWORK", "--")
        self._row_os = DataRow("PLATFORM", os_name)
        self._row_engine = DataRow("ENGINE", "--", "PRI")
        self._row_voice = DataRow("VOICE", "--")
        for row in (self._row_uptime, self._row_temp, self._row_proc, self._row_net, self._row_os,
                    self._row_engine, self._row_voice):
            stp.body.addWidget(row)
        lay.addWidget(stp)

        # Background tasks (core/tasks). Read from the engine every two seconds —
        # an in-memory list, no disk — and hidden rows cost nothing to paint.
        self._tasks_panel = HoloPanel("TASKS", "")
        self._tasks_panel.set_side("left", 5)
        rows_box = QWidget()
        rows_box.setStyleSheet("background: transparent;")
        rows_lay = QVBoxLayout(rows_box)
        rows_lay.setContentsMargins(0, 0, 4, 0)
        rows_lay.setSpacing(6)
        self._task_rows = []
        for _ in range(6):
            row = TaskRow()
            row.clicked.connect(self._open_task)
            row.stop_clicked.connect(self._stop_task)
            row.hide()
            rows_lay.addWidget(row)
            self._task_rows.append(row)
        self._tasks_empty = QLabel("No background tasks yet.")
        self._tasks_empty.setFont(px_font(10))
        self._tasks_empty.setWordWrap(True)
        self._tasks_empty.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        rows_lay.addWidget(self._tasks_empty)
        rows_lay.addStretch()
        # Scrolls rather than grows: the column must fit an 580-pixel-high
        # window, and a task list that pushes the gauges into each other is
        # worse than one that scrolls.
        scroll = QScrollArea()
        scroll.setWidget(rows_box)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        scroll.viewport().setStyleSheet("background: transparent;")
        scroll.setMinimumHeight(24)

        # Routines (core/routines) share the panel, switched from its header: the
        # column has no room for another panel, and both lists answer the same
        # question — what is the assistant doing without being asked.
        from PyQt6.QtWidgets import QStackedWidget
        r_box = QWidget()
        r_box.setStyleSheet("background: transparent;")
        r_lay = QVBoxLayout(r_box)
        r_lay.setContentsMargins(0, 0, 4, 0)
        r_lay.setSpacing(6)
        self._routine_rows = []
        for _ in range(12):
            row = RoutineRow()
            row.clicked.connect(self._open_routine)
            row.toggled.connect(self._toggle_routine)
            row.hide()
            r_lay.addWidget(row)
            self._routine_rows.append(row)
        self._routines_empty = QLabel("No routines yet. Ask for one by voice — "
                                      "\"every weekday at 08:30, tell me the weather\".")
        self._routines_empty.setFont(px_font(10))
        self._routines_empty.setWordWrap(True)
        self._routines_empty.setStyleSheet(f"color: {C.MUTED}; background: transparent;")
        r_lay.addWidget(self._routines_empty)
        r_lay.addStretch()
        r_scroll = QScrollArea()
        r_scroll.setWidget(r_box)
        r_scroll.setWidgetResizable(True)
        r_scroll.setFrameShape(QFrame.Shape.NoFrame)
        r_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        r_scroll.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        r_scroll.viewport().setStyleSheet("background: transparent;")
        r_scroll.setMinimumHeight(24)

        self._tasks_stack = QStackedWidget()
        self._tasks_stack.setStyleSheet("background: transparent;")
        self._tasks_stack.addWidget(scroll)
        self._tasks_stack.addWidget(r_scroll)
        self._tasks_panel.body.addWidget(self._tasks_stack)

        self._panel_switch = QPushButton("ROUTINES")
        self._panel_switch.setFixedSize(76, 20)
        self._panel_switch.setFont(px_font(9, QFont.Weight.DemiBold))
        self._panel_switch.setCursor(Qt.CursorShape.PointingHandCursor)
        self._panel_switch.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._panel_switch.setStyleSheet(btn_css("dim", align="center"))
        self._panel_switch.clicked.connect(self._flip_tasks_panel)
        self._tasks_panel.add_header_widget(self._panel_switch)
        lay.addWidget(self._tasks_panel, stretch=1)
        self._tasks_tmr = QTimer(self)
        self._tasks_tmr.timeout.connect(self._refresh_tasks)
        self._tasks_tmr.start(2000)
        self._refresh_identity_rows()
        return w

    def _flip_tasks_panel(self) -> None:
        to_routines = self._tasks_stack.currentIndex() == 0
        self._tasks_stack.setCurrentIndex(1 if to_routines else 0)
        self._tasks_panel.set_title("ROUTINES" if to_routines else "TASKS")
        self._panel_switch.setText("TASKS" if to_routines else "ROUTINES")
        self._refresh_tasks()

    def _refresh_routines(self) -> None:
        import time as _time
        try:
            from core.routines import desktop
            eng = desktop.engine()
            items = eng.list() if eng else []
        except Exception:
            eng, items = None, []

        def when(r: dict) -> str:
            try:
                text = eng.describe(r)
            except Exception:
                text = ""
            if r["trigger"]["type"] == "time" and r.get("next_ts") and r.get("enabled"):
                text = f"next {_time.strftime('%a %H:%M', _time.localtime(r['next_ts']))} · {text}"
            return text

        def order(r: dict):
            timed = r["trigger"]["type"] == "time"
            return (not r.get("enabled"), timed, float(r.get("next_ts") or 0) if timed else 0.0)

        items.sort(key=order)
        for i, row in enumerate(self._routine_rows):
            r = dict(items[i], _when=when(items[i])) if i < len(items) else None
            row.set_routine(r)
            row.setVisible(r is not None)
        self._routines_empty.setVisible(not items)
        on = sum(1 for r in items if r.get("enabled"))
        self._tasks_panel.set_code(f"{on} ON" if items else "")

    def _toggle_routine(self, rid: str, enabled: bool) -> None:
        try:
            from core.routines import desktop
            eng = desktop.engine()
            if eng is None:
                return
            r = eng.update(rid, enabled=bool(enabled))
            if r.get("builtin") == "briefing":
                # The MORNING BRIEF switch in the drawer tells the same story.
                desktop.mirror_brief_switch(r["enabled"])
                self._update_brief_btn(r["enabled"])
        except Exception as e:
            self._log.append_log(f"SYS: Routine not changed — {e}")
        self._refresh_routines()

    def _open_routine(self, rid: str) -> None:
        import time as _time
        try:
            from core.routines import desktop
            eng = desktop.engine()
            r = eng.get(rid) if eng else None
        except Exception:
            eng, r = None, None
        if not r:
            return
        stamp = lambda ts: _time.strftime("%Y-%m-%d %H:%M", _time.localtime(ts))  # noqa: E731
        lines = [r["name"], "", f"When: {eng.describe(r)}"]
        if r["trigger"]["type"] == "time" and r.get("next_ts") and r.get("enabled"):
            lines.append(f"Next: {stamp(r['next_ts'])}")
        what = {"say": "Says", "prompt": "Carries out", "task": "Background task"}.get(r["kind"])
        if what and r.get("text"):
            lines.append(f"{what}: {r['text']}")
        for key, value in (r.get("options") or {}).items():
            if isinstance(value, list):
                lines.append(f"{key}:")
                lines += [f"  · {v}" for v in value]
            elif value not in ("", None):
                lines.append(f"{key}: {value}")
        state = "on" if r.get("enabled") else "off"
        lines.append(f"State: {state}{' · held back in quiet hours' if r.get('quiet') else ''}"
                     f" · ran {int(r.get('runs') or 0)} times")
        if r.get("last_run"):
            lines.append(f"Last: {stamp(r['last_run'])} — {r.get('last_result') or ''}")
        lines += ["", "Change it by voice — \"move the briefing to 08:30\", "
                      "\"turn the check-in off\", \"remind me every Friday at 17:00\"."]
        self._show_content("ROUTINE", "\n".join(lines)[:4000])

    def _refresh_tasks(self) -> None:
        if getattr(self, "_tasks_stack", None) is not None and self._tasks_stack.currentIndex() == 1:
            self._refresh_routines()
            return
        try:
            from core.tasks import desktop
            eng = desktop.engine()
            tasks = eng.list(12) if eng else []
        except Exception:
            tasks = []
        try:
            from core.screen_agent import runner as scr_runner
            scr_tasks = scr_runner.manager().list(6)
        except Exception:
            scr_tasks = []
        all_tasks = scr_tasks + tasks
        active = [t for t in all_tasks if t["status"] in ("running", "waiting_quota", "queued", "scheduled")]
        shown = (active + [t for t in all_tasks if t not in active])[:len(self._task_rows)]
        for i, row in enumerate(self._task_rows):
            task = shown[i] if i < len(shown) else None
            row.set_task(task)
            row.setVisible(task is not None)
        self._tasks_empty.setVisible(not shown)
        self._tasks_panel.set_code(f"{len(active)} ACTIVE" if active else "")

    def _subscribe_sensors(self) -> None:
        try:
            from core import sensors

            def _emit() -> None:
                try:
                    self._sensors_sig.emit(sensors.active())
                except RuntimeError:
                    pass

            sensors.subscribe(_emit)
        except Exception:
            pass

    def _on_sensors_changed(self, state: object) -> None:
        data = state if isinstance(state, dict) else {}
        active = [kind.title() for kind in ("camera", "screen") if data.get(kind)]
        if active:
            self._sensor_lbl.setText(" and ".join(active) + " capture active")
            self._sensor_bar.show()
        else:
            self._sensor_bar.hide()

    def _stop_active_screen_task(self) -> None:
        try:
            from core import sensors
            threading.Thread(target=sensors.stop_all, daemon=True).start()
        except Exception:
            pass
        try:
            from core import sensors
            sensors.stop("screen_task")
        except Exception:
            pass
        self._refresh_tasks()

    def _stop_task(self, tid: str) -> None:
        if str(tid).startswith("scr_"):
            try:
                from core.screen_agent import runner as scr_runner
                scr_runner.manager().stop(tid)
            except Exception:
                pass
            self._refresh_tasks()

    def _open_task(self, tid: str) -> None:
        if str(tid).startswith("scr_"):
            try:
                from core.screen_agent import runner as scr_runner
                t = scr_runner.manager().get(tid)
            except Exception:
                t = None
            if t:
                st = t.get("screen_status") or t["status"]
                head = (
                    f"{t['title']}\n\n{st} · {t['used']['seconds']:.1f}s / "
                    f"{t['budget']['minutes']:.1f} min · {t['used'].get('steps', 0)}/{t['budget'].get('steps', 0)} steps"
                )
                if t.get("error"):
                    head += f"\n{t['error']}"
                lines = [f"· {e['text']}" for e in (t.get("events") or [])[-14:]]
                self._show_content("SCREEN TASK", (head + "\n\n" + "\n".join(lines))[:4000])
                return
        try:
            from core.tasks import desktop
            eng = desktop.engine()
            t = eng.get(tid) if eng else None
        except Exception:
            t = None
        if not t:
            return
        if t["status"] == "done":
            body = f"{t['title']}\n\n{(t.get('result') or '').strip()}"
            if t.get("report"):
                body += f"\n\n— Full report: {t['report']}"
        else:
            head = (f"{t['title']}\n\n{t['status']} · {t['used']['seconds'] / 60:.1f}/"
                    f"{t['budget']['minutes']} min · {t['used']['rounds']} rounds")
            if t.get("error"):
                head += f"\n{t['error']}"
            lines = [f"· {e['text']}" for e in (t.get("events") or [])[-14:]
                     if e.get("kind") in ("progress", "tool", "note", "state", "finding")]
            body = head + "\n\n" + "\n".join(lines)
        self._show_content("BACKGROUND TASK", body[:4000])

    @staticmethod
    def _scroll_page(widget: QWidget) -> QScrollArea:
        """Wrap a rail page in a transparent vertical scroll area so it fits
        the minimum window height."""
        sc = QScrollArea()
        sc.setWidget(widget)
        sc.setWidgetResizable(True)
        sc.setFrameShape(QFrame.Shape.NoFrame)
        sc.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        sc.setStyleSheet("QScrollArea { background: transparent; border: none; }" + scroll_css())
        sc.viewport().setStyleSheet("background: transparent;")
        return sc

    def _build_logs_page(self) -> QWidget:
        """Right-panel activity view: CLEAN 2-tab header (CONVERSATION /
        SYSTEM LOG) over the conversation cards and compact system log."""
        page = QWidget()
        page.setObjectName("LogPage")
        page.setStyleSheet("background: transparent;")
        lay = QVBoxLayout(page)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(2)
        tabs = QHBoxLayout()
        tabs.setContentsMargins(0, 0, 0, 0)
        tabs.setSpacing(2)
        self._log_tab_btns: dict[str, QPushButton] = {}
        for key, label in (("conversation", "CONVERSATION"),
                           ("system", "SYSTEM LOG")):
            b = QPushButton(label)
            b.setCheckable(True)
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.setFont(px_font(10, QFont.Weight.DemiBold, spacing=1.4))
            b.clicked.connect(lambda _c=False, k=key: self._show_log_tab(k))
            tabs.addWidget(b, 1)
            self._log_tab_btns[key] = b
        lay.addLayout(tabs)
        self._log_stack = QStackedWidget()
        self._log_stack.setStyleSheet("background: transparent;")
        self._chat = ChatLogWidget()
        self._chat.setObjectName("ConversationLog")
        self._sys_log = SystemLogWidget()
        self._sys_log.setObjectName("SystemLog")
        self._log_stack.addWidget(self._sys_log)
        lay.addWidget(self._log_stack, stretch=1)
        self._log_tab = "conversation"
        self._style_log_tabs()
        return page

    def _show_log_tab(self, key: str) -> None:
        key = "system" if str(key or "").lower().startswith("sys") else "conversation"
        self._log_tab = key
        if hasattr(self, "_log_stack"):
            self._log_stack.setCurrentWidget(self._sys_log)
            if key == "conversation":
                self._right_panel.hide()
        self._style_log_tabs()

    def _style_log_tabs(self) -> None:
        for key, b in getattr(self, "_log_tab_btns", {}).items():
            on = key == getattr(self, "_log_tab", "conversation")
            b.setChecked(on)
            b.setStyleSheet(
                f"QPushButton {{ background: transparent;"
                f" color: {C.INK if on else C.MUTED}; border: none;"
                f" border-bottom: 2px solid {C.GOLD if on else 'transparent'};"
                f" padding: 6px 4px; text-align: center; }}"
                f"QPushButton:hover {{ color: {C.INK}; }}")

    def _build_notice_popover(self) -> QFrame:
        """Notices dropdown anchored under the header bell, hidden until asked."""
        pop = QFrame(self.centralWidget())
        pop.setObjectName("NoticePopover")
        pop.setStyleSheet(
            f"#NoticePopover {{ background: {C.SURFACE};"
            f" border: 1px solid {rgba_css(C.GOLD, 0.22)}; border-radius: 6px; }}")
        pop.setFixedWidth(320)
        lay = QVBoxLayout(pop)
        lay.setContentsMargins(1, 1, 1, 1)
        lay.setSpacing(0)
        self._notice_board = NoticeBoard(pop, framed=False)
        self._notice_board.changed.connect(self._on_notices_changed)
        lay.addWidget(self._notice_board)
        pop.hide()
        return pop

    def _on_notices_changed(self, count: int) -> None:
        if hasattr(self, "_notice_bell"):
            self._notice_bell.set_count(int(count))
        if getattr(self, "_notice_popover", None) is not None \
                and self._notice_popover.isVisible():
            self._position_notice_popover()

    def _position_notice_popover(self) -> None:
        pop = getattr(self, "_notice_popover", None)
        if pop is None:
            return
        cw = self.centralWidget()
        board = getattr(self, "_notice_board", None)
        pw = 320
        ph = (board.height() if board is not None else 80) + 2
        bx, by = 0, 0
        try:
            pt = self._notice_bell.mapTo(cw, QPoint(0, 0))
            bx, by = pt.x(), pt.y()
            bw, bh = self._notice_bell.width(), self._notice_bell.height()
        except Exception:
            bw, bh = 34, 34
        x = bx + bw - pw
        x = max(8, min(x, cw.width() - pw - 8))
        y = by + bh + 6
        y = max(8, min(y, cw.height() - ph - 8))
        pop.setGeometry(x, y, pw, ph)

    def _toggle_notice_popover(self, *_a) -> None:
        pop = getattr(self, "_notice_popover", None)
        if pop is None:
            return
        if pop.isVisible():
            pop.hide()
            return
        self._close_popups()
        self._close_setup()
        self._close_controls()
        self._position_notice_popover()
        pop.show()
        pop.raise_()

    def _build_right_panel(self) -> QWidget:
        w = QWidget()
        w.setStyleSheet("background: transparent;")
        w.setMinimumWidth(240)
        w.setMaximumWidth(580)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(10)

        # No permanent notice box here: notices live in the header bell.
        # Page stack: logs with tabs (default), Systems, Windows, Network,
        # Status, Tasks(+routines), History & Knowledge.
        self._rail_stack = QStackedWidget()
        self._rail_stack.setStyleSheet("background: transparent;")
        self._rail_pages: dict[str, QWidget] = {}
        self._rail_pages["activity"] = self._build_logs_page()

        for name, panel in (("systems", self._sys_panel), ("windows", self._apps_panel),
                            ("network", self._net_panel), ("status", self._status_panel),
                            ("tasks", self._tasks_panel)):
            self._rail_pages[name] = self._scroll_page(panel)

        hist = HoloPanel("Conversations", "")
        hist.set_side("right", 7)
        self._history_panel = hist
        self._history_search = QLineEdit()
        self._history_search.setPlaceholderText("Filter session transcripts...")
        self._history_search.setFont(px_font(12))
        from gui.style import input_css
        self._history_search.setStyleSheet(input_css(12))
        self._history_search.textChanged.connect(self._filter_history)
        hist.body.addWidget(self._history_search)
        self._history_text = QTextEdit()
        self._history_text.setReadOnly(True)
        self._history_text.setFont(px_font(13))
        self._history_text.setStyleSheet(
            f"QTextEdit {{ color: {C.TEXT}; background: transparent; border: none; }}" + scroll_css())
        hist.body.addWidget(self._history_text)
        self._rail_pages["history"] = self._scroll_page(hist)

        for name in ("activity", "systems", "windows", "network", "status",
                     "tasks", "history"):
            self._rail_stack.addWidget(self._rail_pages[name])
        self._rail_page = "activity"
        self._rail_stack.setCurrentWidget(self._rail_pages["activity"])
        lay.addWidget(self._rail_stack, stretch=1)
        return w

    def _build_quick_drawer(self) -> QWidget:
        """Floating panel under the gear: the things you set once."""
        self._BTN_PRI, self._BTN_DIM = btn_css("primary"), btn_css("dim")
        w = HoloPanel("SETUP", "", parent=self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.hide()
        lay = w.body
        lay.setSpacing(5)

        def _btn(text, slot, style=None):
            b = QPushButton(text)
            b.setFixedHeight(30)
            b.setFont(px_font(11, QFont.Weight.DemiBold, spacing=1.2))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setStyleSheet(style or self._BTN_DIM)
            b.clicked.connect(slot)
            lay.addWidget(b)
            return b

        _btn("Remote control", self._open_remote, self._BTN_PRI)
        _btn("Create desktop shortcut", self._create_desktop_shortcut)
        self._autostart_btn = _btn("Auto-start: Off", self._toggle_autostart)
        _btn("Customise assistant", self._open_customize)
        _btn("Audio devices", self._open_audio_devices)
        _btn("Memory", self._open_memory_panel)
        _btn("Plugins", self._open_plugin_manager)
        _btn("Plugin settings", self._open_plugin_settings)
        _btn("Unlock PIN", self._set_unlock_pin)
        _btn("Engine && providers", self._open_providers)

        w.adjustSize()
        return w

    def _build_controls_drawer(self) -> QWidget:
        """The switches that get flicked every day, in their own panel."""
        w = HoloPanel("CONTROLS", "", parent=self.centralWidget())
        w.setObjectName("QuickDrawer")
        w.hide()
        lay = w.body
        lay.setSpacing(5)

        def _row(button, style=None):
            button.setFixedHeight(30)
            button.setFont(px_font(11, QFont.Weight.DemiBold, spacing=1.2))
            button.setCursor(Qt.CursorShape.PointingHandCursor)
            if style:
                button.setStyleSheet(style)
            lay.addWidget(button)
            return button

        fs_btn = _row(QPushButton("Fullscreen  [F11]"), self._BTN_DIM)
        fs_btn.clicked.connect(self._toggle_fullscreen)

        self._brief_btn = _row(QPushButton())
        self._brief_btn.clicked.connect(self._toggle_brief)

        self._wake_btn = _row(QPushButton())
        self._wake_btn.clicked.connect(self._toggle_wake_word)
        self._wake_sleep_btn = _row(QPushButton())
        self._wake_sleep_btn.clicked.connect(self._tap_wake_manual)
        # Neutral until the real state lands from the background warm-up.
        self._wake_btn.setText("Wake word")
        self._wake_btn.setStyleSheet(self._BTN_DIM)
        self._wake_sleep_btn.hide()

        self._ptt_btn = _row(QPushButton())
        self._ptt_btn.clicked.connect(self._toggle_ptt)
        self._refresh_talk_btns()

        self._hud_btn = _row(QPushButton())
        self._hud_btn.clicked.connect(self._toggle_hud_style)
        self._refresh_hud_btn()

        w.adjustSize()
        return w

    def _warm_wake_state(self) -> None:
        """Work out the wake-word state off the UI thread, once.

        It used to be resolved when the drawer opened, and that made opening the
        drawer take two seconds the first time — measured at 2.10s, all of it
        `import openwakeword` dragging in onnxruntime behind it. The button
        count had nothing to do with it; the Qt thread was simply waiting on an
        import. Afterwards the same check costs about a millisecond, so it only
        ever needed to happen somewhere other than in front of the user.
        """
        def work():
            try:
                self._wake_state()
            except Exception:
                pass
            self._wake_btns_sig.emit()
        threading.Thread(target=work, daemon=True, name="wake-state-warm").start()

    # ── Mark 58 Deck: open apps and weather, looked up off the UI thread ──────
    def _poll_apps(self) -> None:
        if self._apps_busy or not self.isVisible():
            return
        self._apps_busy = True

        def work():
            apps = []
            try:
                from core import appidentity, screenview
                from actions.window_control import _label
                own = appidentity.own_pids()
                seen = set()
                for row in screenview.taskbar_windows():
                    if row.get("pid") in own:
                        continue
                    name = _label(row)
                    if name.lower() in seen:
                        continue
                    seen.add(name.lower())
                    apps.append((name, bool(row.get("minimized"))))
            except Exception as e:
                print(f"[Deck] open apps not read: {type(e).__name__}: {e}")
            finally:
                self._apps_busy = False
            try:
                self._apps_sig.emit(apps)
            except RuntimeError:
                pass                       # the window was closed meanwhile
        threading.Thread(target=work, name="deck-apps", daemon=True).start()

    def _show_apps(self, apps: list) -> None:
        self._app_tiles.set_apps(apps)
        self._apps_panel.set_code(f"{len(apps)} OPEN" if apps else "")

    def _focus_app(self, name: str) -> None:
        def work():
            try:
                from actions.window_control import window_control
                print(f"[Deck] {window_control({'action': 'focus', 'app': name})[:120]}")
            except Exception as e:
                print(f"[Deck] could not bring {name} forward: {e}")
        threading.Thread(target=work, name="deck-focus", daemon=True).start()

    def _toggle_drawer(self, checked: bool):
        if checked:
            self._close_popups()
            self._close_controls()
            if hasattr(self, "_notice_popover"):
                self._notice_popover.hide()
            self._position_quick_drawer()
            self._quick_drawer.show()
            self._quick_drawer.raise_()
        else:
            self._quick_drawer.hide()

    def _toggle_controls(self, checked: bool):
        if checked:
            self._close_popups()
            self._close_setup()
            if hasattr(self, "_notice_popover"):
                self._notice_popover.hide()
            self._refresh_wake_btns()   # cheap now: the state was warmed at boot
            self._position_ctrl_drawer()
            self._ctrl_drawer.show()
            self._ctrl_drawer.raise_()
        else:
            self._ctrl_drawer.hide()

    def _close_setup(self):
        if hasattr(self, "_quick_drawer"):
            self._quick_drawer.hide()
        if hasattr(self, "_drawer_btn"):
            self._drawer_btn.setChecked(False)

    def _close_controls(self):
        if hasattr(self, "_ctrl_drawer"):
            self._ctrl_drawer.hide()
        if hasattr(self, "_ctrl_btn"):
            self._ctrl_btn.setChecked(False)

    def _place_drawer(self, drawer, left: int):
        _W = 250
        drawer.setFixedWidth(_W)
        drawer.adjustSize()
        cw = self.centralWidget()
        h = drawer.sizeHint().height()
        top_min = self._header.height() + 2 if hasattr(self, "_header") else 60
        if hasattr(self, "_dock"):
            bottom = cw.height() - 12
            top = max(top_min, bottom - h)
        else:
            top = top_min
        left = max(12, min(left, cw.width() - _W - 12))
        drawer.setGeometry(left, top, _W, h)

    def _position_quick_drawer(self):
        if hasattr(self, "_quick_drawer"):
            left = 12
            try:
                left = self._drawer_btn.mapTo(self.centralWidget(), QPoint(0, 0)).x() - 8
            except Exception:
                pass
            self._place_drawer(self._quick_drawer, left)

    def _position_ctrl_drawer(self):
        # Under its own header button rather than under the other one's.
        if hasattr(self, "_ctrl_drawer"):
            left = 12
            try:
                left = max(12, self._ctrl_btn.mapTo(self.centralWidget(),
                                                    QPoint(0, 0)).x() - 8)
            except Exception:
                pass
            self._place_drawer(self._ctrl_drawer, left)

    def _build_chat_dock(self) -> QWidget:
        """Floating-style rounded message composer with attached-file chip."""
        w = ComposerFrame()
        w.setMinimumHeight(56)
        lay = QVBoxLayout(w)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(6)

        # Removable filename chip shown right above the input row.
        self._file_chip = QFrame()
        self._file_chip.setObjectName("FileChip")
        self._file_chip.setStyleSheet(
            f"#FileChip {{ background: {C.PANEL2}; border: 1px solid {C.BORDER};"
            " border-radius: 10px; }")
        self._file_chip.setFixedHeight(28)
        chip_row = QHBoxLayout(self._file_chip)
        chip_row.setContentsMargins(10, 0, 4, 0)
        chip_row.setSpacing(6)
        self._file_chip_lbl = QLabel("")
        self._file_chip_lbl.setFont(px_font(12, QFont.Weight.Medium))
        self._file_chip_lbl.setStyleSheet(
            f"color: {C.TEXT}; background: transparent; border: none;")
        self._file_chip_lbl.setSizePolicy(QSizePolicy.Policy.Expanding,
                                          QSizePolicy.Policy.Preferred)
        chip_row.addWidget(self._file_chip_lbl, 1)
        chip_clear = IconButton("close", 22, colour="TEXT_MED", radius=6)
        chip_clear.setToolTip("Remove attached file")
        chip_clear.clicked.connect(self._clear_file)
        chip_row.addWidget(chip_clear)
        self._file_chip.hide()
        lay.addWidget(self._file_chip, stretch=0)

        lay.addWidget(self._build_input_row(), stretch=0)
        return w

    def _build_input_row(self) -> QWidget:
        """Unified command bar: attach & camera left, expanding input center,
        mic / voice / stop / send right with contextual emphasis."""
        box = QWidget()
        box.setStyleSheet("background: transparent;")
        row = QHBoxLayout(box)
        row.setContentsMargins(2, 2, 2, 2)
        row.setSpacing(4)

        self._drop_zone = FileDropZone(self)
        self._drop_zone.hide()
        self._drop_zone.file_selected.connect(self._on_file_selected)

        self._attach_btn = IconButton("attach", 36, colour="TEXT_MED", radius=18)
        self._attach_btn.setToolTip("Attach a file or folder")
        self._attach_btn.clicked.connect(self._browse_file)
        row.addWidget(self._attach_btn, 0, Qt.AlignmentFlag.AlignBottom)

        self._cam_btn = IconButton("camera", 36, colour="TEXT_MED", radius=18)
        self._cam_btn.setToolTip("Open camera preview")
        self._cam_btn.clicked.connect(self.start_camera_stream)
        row.addWidget(self._cam_btn, 0, Qt.AlignmentFlag.AlignBottom)

        self._input = ComposerInput()
        self._input.setPlaceholderText(f"Ask {self._assistant_name} anything...")
        self._input.setFont(px_font(15))
        self._input.setStyleSheet(
            f"QPlainTextEdit {{ background: transparent; color: {C.TEXT}; border: none; }}")
        self._input.returnPressed.connect(self._send)
        self._input.textChanged.connect(self._sync_composer_actions)
        row.addWidget(self._input, stretch=1)

        self._mute_btn = IconButton("mic", 36, colour="GREEN", radius=18)
        self._mute_btn.setToolTip("Mute or unmute the microphone  [F4]")
        self._mute_btn.clicked.connect(self._toggle_mute)
        row.addWidget(self._mute_btn, 0, Qt.AlignmentFlag.AlignBottom)

        self._composer_voice_btn = IconButton("voice", 36, colour="TEXT_MED", radius=18)
        self._composer_voice_btn.setToolTip("Open immersive voice mode")
        self._composer_voice_btn.clicked.connect(self._toggle_voice)
        row.addWidget(self._composer_voice_btn, 0, Qt.AlignmentFlag.AlignBottom)

        self._interrupt_btn = IconButton("stop", 36, colour="RED", radius=18, filled=True)
        self._interrupt_btn.setCheckable(True)
        self._interrupt_btn.setToolTip("Stop the assistant mid-sentence  [Esc]")
        self._interrupt_btn.clicked.connect(self._do_interrupt)
        row.addWidget(self._interrupt_btn, 0, Qt.AlignmentFlag.AlignBottom)

        send = self._send_btn = IconButton("send", 36, radius=18, filled=True)
        send.setToolTip("Send  [Enter]")
        send.clicked.connect(self._send)
        row.addWidget(send, 0, Qt.AlignmentFlag.AlignBottom)
        for button in (self._attach_btn, self._cam_btn, self._mute_btn,
                       self._composer_voice_btn, self._interrupt_btn, send):
            button.setFixedSize(36, 36)
            button.setAccessibleName(button.toolTip())
            button.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self._style_mute_btn()
        self._sync_composer_actions()
        return box

    def _sync_composer_actions(self) -> None:
        if not hasattr(self, "_send_btn") or not hasattr(self, "_input"):
            return
        normal = self._mode == "assistant"
        has_text = bool(self._input.text().strip())
        busy = self.hud.state in ("SPEAKING", "THINKING", "PROCESSING")
        self._cam_btn.setVisible(normal)
        self._composer_voice_btn.setVisible(normal and not has_text and not busy)
        self._interrupt_btn.setVisible(busy)
        self._send_btn.setVisible(normal and (has_text or not busy))
        self._send_btn.setEnabled(has_text)
        self._send_btn.set_look(kind="send", colour=(None if has_text else "TEXT_DIM"),
                                filled=has_text)

    def _build_content_panel(self) -> QWidget:
        """Rounded minimalist card below the stage for briefings, task timelines,
        reviews, and recoverable errors."""
        w = ModernPanel("Briefing", "")
        w.setObjectName("ContentPanel")
        w.hide()
        self._content_title_lbl = PanelText(w, "title")
        self._content_ts_lbl = PanelText(w, "code")

        dismiss = IconButton("close", 28, colour="TEXT_MED", radius=8)
        dismiss.setToolTip("Dismiss")
        dismiss.setAccessibleName("Dismiss panel")
        dismiss.clicked.connect(lambda: (w.hide(), self._refresh_workspace()))
        w.add_header_widget(dismiss)

        self._content_display = QTextEdit()
        self._content_display.setReadOnly(True)
        self._content_display.setFont(px_font(14))
        self._content_display.setMinimumHeight(60)
        self._content_display.setFrameShape(QFrame.Shape.NoFrame)
        self._content_display.setSizePolicy(
            QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding
        )
        self._content_display.setStyleSheet(f"""
            QTextEdit {{
                background: transparent;
                color: {C.TEXT};
                border: none;
                selection-background-color: {C.PRI_GHO};
            }}
        """ + scroll_css())
        w.body.addWidget(self._content_display)
        return w

    def _reveal_below_hud(self, panel: QWidget, want: int) -> None:
        """Show a panel under the HUD at a usable height.

        Checked every time, not only the first: showing the quiz gives the
        content panel a height of 0 while leaving it "visible", so the next
        search result, review or finished task landed in a panel nobody could
        see."""
        panel.show()
        split = self._center_split
        idx = split.indexOf(panel)
        sizes = split.sizes()
        if idx < 0 or sizes[idx] >= 60:
            return
        total = sum(sizes) or split.height()
        new = [0] * len(sizes)
        new[0] = max(total - want, 120)
        new[idx] = want
        split.setSizes(new)

    def _show_notice(self, title: str, text: str, kind: str = "info"):
        """Slot — Qt main thread. Posts a notice on the notice board."""
        try:
            self._notice_board.post(title, text, kind)
        except Exception as e:
            print(f"[Notice] not posted: {e}")

    def _show_content(self, title: str, text: str):
        """Slot — runs on Qt main thread. Updates and shows the content panel."""
        import time as _time
        # Opening a content card whose title matches a live notice
        # acknowledges that notice (on-demand opens never light a new row).
        try:
            self._notice_board.acknowledge_title(title)
        except Exception:
            pass
        # The panel opens below the head, so the head looks down at it. It is a
        # tiny thing that answers "did that land?" before you read a word.
        self.hud.glance(0.0, -0.85, hold=1.3)
        # Only the app's own label is upper-cased ("NEWS — …"); what follows the
        # dash is a search or a name in the user's language, and str.upper()
        # applies English rules to it (Turkish "istanbul" -> "ISTANBUL").
        label, dash, rest = str(title or "").partition(" — ")
        self._content_title_lbl.setText((label + dash + rest)[:64])
        self._content_ts_lbl.setText(_time.strftime("%H:%M"))
        self._content_display.setPlainText(text)
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start
        )
        # Provide a real recovery action for connection/provider errors.
        low = f"{title} {text}".lower()
        actions = []
        if hasattr(self._content_panel, "set_actions"):
            if any(k in low for k in ("unavailable", "provider", "api key", "disconnected", "offline")):
                actions.append(action("Open settings", self._settings, kind="primary",
                                      icon="gear", height=30))
                actions.append(action("Configure providers", self._open_providers, height=30))
            self._content_panel.set_actions(actions)
        self._content_panel.setMaximumHeight(168 if actions else 260)
        self._reveal_below_hud(self._content_panel, 152 if actions else 200)
        self._refresh_workspace()

    def _show_attendance(self, data):
        """Slot — Qt main thread. Update the live attendance pop-up (one pop-up at a time)."""
        try:
            ov = getattr(self, "_attendance_overlay", None)
            fresh = ov is None
            if fresh:
                from gui.attendance_panel import AttendancePanel
                ov = AttendancePanel(parent=self.centralWidget())
                self._attendance_overlay = ov
            ov.update_state(dict(data or {}))
            if fresh:
                self._show_popup(ov, 540, 380)
            else:
                ov.show()
                ov.raise_()
                self._fit_popup(ov)
        except Exception as e:
            print(f"[Attendance] panel failed: {type(e).__name__}: {e}")

    # ── the coding agent, live ───────────────────────────────────────────────
    # The panel under the head shows a coding job while it runs: what was asked,
    # the plan, every file with its state, and the steps as they happen. Drawn
    # from a snapshot the job publishes on every step, so this slot never reads
    # anything a worker thread is still changing.
    _JOB_STATES = {
        "waiting": ("TEXT_DIM", "○"), "writing": ("PRI", "✎"),
        "done": ("GREEN", "✓"), "fixing": ("ACC2", "↻"),
        "skipped": ("TEXT_DIM", "–"), "failed": ("RED", "✕"),
        "broken": ("RED", "!"),
    }
    _JOB_PHASES = ("reading", "planning", "writing", "checking", "testing")

    def _show_code_job(self, job: dict):
        """Slot — Qt main thread. Renders the coding agent's activity as a clean vertical timeline."""
        import time as _time
        if not job:
            return
        e = self._esc
        col = lambda name: getattr(C, name, C.TEXT)
        status = str(job.get("status", "") or "").lower()
        finished = job.get("finished")
        took = max(0.0, (finished or _time.time()) - job.get("started", _time.time()))

        phases = list(job.get("phases") or self._JOB_PHASES)
        here = phases.index(status) if status in phases else (
            len(phases) if finished else -1)

        parts = [f'<div style="color:{C.TEXT}; font-family:{DISPLAY_CSS}; font-size:13px; line-height:1.5;">']
        if job.get("request"):
            parts.append(
                f'<div style="font-size:14px; font-weight:600; color:{C.TEXT}; margin-bottom:10px;">'
                f'{e(job.get("request", ""))}</div>'
            )

        # Vertical activity timeline using actual phase events only.
        parts.append('<table cellspacing="0" cellpadding="2" width="100%">')
        for i, ph in enumerate(phases):
            if i < here or (finished and status == "done"):
                dot, badge, bcol, tcol = "●", "Completed", C.GREEN, C.TEXT
            elif i == here:
                if finished and status in ("failed", "cancelled"):
                    dot, badge, bcol, tcol = "●", status.capitalize(), C.RED, C.RED
                else:
                    dot, badge, bcol, tcol = "●", "Running", C.PRI, C.TEXT
            else:
                dot, badge, bcol, tcol = "○", "Pending", C.MUTED, C.TEXT_DIM
            parts.append(
                f'<tr>'
                f'<td width="20" style="color:{bcol}; font-size:12px;">{dot}</td>'
                f'<td width="92" style="color:{bcol}; font-size:12px; font-weight:500;">{badge}</td>'
                f'<td style="color:{tcol}; font-size:13px;">{e(ph.capitalize())}</td>'
                f'</tr>'
            )
        parts.append('</table>')

        if job.get("summary"):
            parts.append(
                f'<div style="color:{C.TEXT}; border-left:2px solid {C.PRI};'
                f' padding-left:10px; margin:10px 0;">{e(job["summary"])}</div>'
            )
        files = job.get("files") or {}
        if files:
            parts.append(f'<div style="color:{C.MUTED}; font-size:12px; margin-top:10px; font-weight:600;">Files</div>')
            for path, f in files.items():
                cname, mark = self._JOB_STATES.get(f.get("state", ""), ("TEXT_DIM", "·"))
                verb = "new " if f.get("action") == "create" else ""
                parts.append(
                    f'<div style="margin-top:2px;"><span style="color:{col(cname)};">{mark}</span>&nbsp;&nbsp;'
                    f'<span style="color:{C.TEXT};">{e(path)}</span>&nbsp;&nbsp;'
                    f'<span style="color:{C.TEXT_MED}; font-size:12px;">{verb}{e(f.get("what", ""))[:110]}'
                    f'</span></div>'
                )
        steps = job.get("steps") or []
        if steps:
            parts.append(f'<div style="color:{C.MUTED}; font-size:12px; margin-top:10px; font-weight:600;">Activity details</div>')
            for t, msg in reversed(steps[-14:]):
                parts.append(
                    f'<div style="font-size:12px; margin-top:2px;"><span style="color:{C.TEXT_DIM};">'
                    f'{float(t):5.1f}s</span>&nbsp;&nbsp;{e(msg)}</div>'
                )
        parts.append("</div>")

        folder = str(job.get("folder") or "").strip()
        model = str(job.get("model") or "").strip()
        suffix = " · ".join(x for x in (folder, model) if x)
        title = f"Coding task — {suffix}" if suffix else "Coding task"
        first = self._content_title_lbl.text() != title
        self._content_title_lbl.setText(title[:64])
        self._content_ts_lbl.setText(f"{took:.0f}s")
        bar = self._content_display.verticalScrollBar()
        keep = 0 if first else bar.value()
        self._content_display.setHtml("".join(parts))
        bar.setValue(keep)
        if hasattr(self._content_panel, "set_actions"):
            acts = []
            if not finished and self.on_interrupt:
                acts.append(action("Cancel task", self._do_interrupt, kind="danger",
                                   icon="stop", height=30))
            self._content_panel.set_actions(acts)
        if first:
            self.hud.glance(0.0, -0.85, hold=1.3)
        self._content_panel.setMaximumHeight(240)
        self._reveal_below_hud(self._content_panel, 210)
        self._refresh_workspace()

    # ── document review ──────────────────────────────────────────────────────
    # Rendered as rich text into the content panel that already exists, rather
    # than into a panel of its own. A review is read, not clicked, so QTextEdit
    # gives scrolling, selection and copy for nothing, and the HUD gains no
    # widget it has to lay out. Severity decides colour and order here because
    # that is presentation; the plugin supplies no styling and knows no palette,
    # which is also what lets a re-theme repaint a review correctly.

    # Severity is marked by a symbol and a colour, not by a word. The findings
    # themselves are in the user's language, and "[SERIOUS]" sitting inside a
    # Turkish sentence is the kind of seam this project tries not to have —
    # while translating the tag would mean a table per language, which is worse.
    # A shape carries it in every language, and shape plus colour still reads
    # for someone who cannot separate red from amber. What the marks mean
    # arrives the way everything else does: JARVIS says it out loud.
    _REVIEW_MARKS = {"serious": ("RED", "▲"), "caution": ("ACC2", "●"), "note": ("PRI_DIM", "·")}

    @staticmethod
    def _esc(s) -> str:
        return (str(s or "").replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;").replace("\n", "<br>"))

    def _show_review(self, title: str, summary: str, findings, unclear):
        """Slot — Qt main thread. Lays a document review into the content panel."""
        e = self._esc
        parts = [f'<div style="color:{C.TEXT}; font-family:{DISPLAY_CSS}; font-size:13px;">']

        if summary:
            parts.append(
                f'<div style="color:{C.WHITE}; border-left:2px solid {C.PRI};'
                f' padding-left:8px; margin-bottom:10px;">{e(summary)}</div>')

        for f in (findings or []):
            key, mark = self._REVIEW_MARKS.get(f.get("severity"), ("PRI_DIM", "·"))
            colour = getattr(C, key)
            parts.append(f'<div style="margin-bottom:11px;">')
            parts.append(
                f'<span style="color:{colour}; font-weight:bold;">{mark}</span> '
                f'<span style="color:{C.WHITE}; font-weight:bold;">'
                f'{e(f.get("heading"))}</span>')
            if f.get("detail"):
                parts.append(f'<div style="margin-left:12px;">{e(f["detail"])}</div>')
            if f.get("quote"):
                # The document's own wording, visually separated from the
                # explanation so the two are never mistaken for each other.
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_DIM};'
                    f' border-left:1px solid {C.BORDER}; padding-left:7px;">'
                    f'&ldquo;{e(f["quote"])}&rdquo;</div>')
            if f.get("suggestion"):
                parts.append(
                    f'<div style="margin-left:12px; color:{C.PRI};">'
                    f'&rarr; {e(f["suggestion"])}</div>')
            parts.append('</div>')

        if unclear:
            parts.append(
                f'<div style="margin-top:6px; border-top:1px solid {C.BORDER};'
                f' padding-top:7px; color:{C.TEXT_MED};">'
                'The document does not settle:</div>')
            for u in unclear:
                parts.append(
                    f'<div style="margin-left:12px; color:{C.TEXT_MED};">'
                    f'&middot; {e(u)}</div>')
        parts.append('</div>')

        import time as _time
        self.hud.glance(0.0, -0.85, hold=1.3)
        # Left as written, not upper-cased. The other content-panel titles are
        # the app's own English labels, but this one is the document's name in
        # the user's language, and str.upper() applies English casing rules to
        # it: Turkish "Sözleşmesi" comes back "SÖZLEŞMESI", having lost the
        # dotted capital İ. Python has no locale-aware upper to reach for, and
        # imposing one language's rules on all of them is the bug, not the fix.
        self._content_title_lbl.setText((title or "Document")[:48])
        self._content_ts_lbl.setText(_time.strftime("%H:%M:%S"))
        self._content_display.setHtml("".join(parts))
        self._content_display.moveCursor(
            self._content_display.textCursor().MoveOperation.Start)
        self._reveal_below_hud(self._content_panel, 260)

    # ── quiz panel ───────────────────────────────────────────────────────────
    # An interactive twin of the content panel. The plugin only ever hands over
    # questions; everything about asking, marking and reporting happens here,
    # and the finished result is pushed back into the conversation the same way
    # a dropped file is — as a message JARVIS reads and responds to. That keeps
    # the tool call short (it returns the moment the board is up) and leaves the
    # talking to the assistant, in the user's own language.

    def _quiz_btn(self, text: str, primary: bool = False) -> QPushButton:
        b = QPushButton(text)
        b.setFont(px_font(12, QFont.Weight.DemiBold if primary else QFont.Weight.Normal,
                          spacing=1.0 if primary else 0.0))
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setMinimumHeight(30)
        b.setStyleSheet(btn_css("primary" if primary else "dim"))
        return b

    def _build_quiz_panel(self) -> QWidget:
        w = ModernPanel("Quiz", "")
        w.setObjectName("QuizPanel")
        w.hide()
        self._quiz_title_lbl = PanelText(w, "title")
        self._quiz_count_lbl = PanelText(w, "code")

        quit_btn = IconButton("close", 28, colour="TEXT_MED", radius=8)
        quit_btn.setToolTip("Dismiss quiz")
        quit_btn.clicked.connect(self._hide_quiz)
        w.add_header_widget(quit_btn)

        lay = w.body
        lay.setSpacing(8)

        self._quiz_q_lbl = QLabel("")
        self._quiz_q_lbl.setWordWrap(True)
        self._quiz_q_lbl.setFont(px_font(15))
        self._quiz_q_lbl.setStyleSheet(f"color: {C.WHITE}; background: transparent;")
        lay.addWidget(self._quiz_q_lbl)

        self._quiz_answers = QWidget()
        self._quiz_answers.setStyleSheet("background: transparent;")
        self._quiz_answers_lay = QVBoxLayout(self._quiz_answers)
        self._quiz_answers_lay.setContentsMargins(0, 2, 0, 0)
        self._quiz_answers_lay.setSpacing(5)
        lay.addWidget(self._quiz_answers)

        self._quiz_note_lbl = QLabel("")
        self._quiz_note_lbl.setWordWrap(True)
        self._quiz_note_lbl.setFont(px_font(12))
        self._quiz_note_lbl.setStyleSheet(f"color: {C.TEXT_MED}; background: transparent;")
        self._quiz_note_lbl.hide()
        lay.addWidget(self._quiz_note_lbl)

        foot = QHBoxLayout()
        foot.addStretch()
        self._quiz_next_btn = self._quiz_btn("NEXT  →", primary=True)
        self._quiz_next_btn.setFixedWidth(120)
        self._quiz_next_btn.clicked.connect(self._quiz_next)
        self._quiz_next_btn.hide()
        foot.addWidget(self._quiz_next_btn)
        lay.addLayout(foot)

        self._quiz = None
        return w

    def _show_quiz(self, topic: str, questions, grader=None):
        """Slot — Qt main thread. Puts a fresh quiz on the board."""
        if not questions:
            return
        self._quiz = {
            "topic": topic or "",
            "questions": list(questions),
            "grader": grader,
            "i": 0,
            "results": [],
            "answered": False,
        }
        self._quiz_title_lbl.setText((topic or "quiz").upper()[:48])
        self.hud.glance(0.0, -0.85, hold=1.3)
        self._reveal_below_hud(self._quiz_panel, 250)
        self._quiz_render()

    def _hide_quiz(self):
        self._quiz = None
        self._quiz_panel.hide()

    def _quiz_clear_answers(self):
        while self._quiz_answers_lay.count():
            item = self._quiz_answers_lay.takeAt(0)
            child = item.widget()
            if child is not None:
                child.setParent(None)
                child.deleteLater()

    def _quiz_render(self):
        q = self._quiz["questions"][self._quiz["i"]]
        n, total = self._quiz["i"] + 1, len(self._quiz["questions"])
        self._quiz_count_lbl.setText(f"{n} / {total}")
        self._quiz_q_lbl.setText(q.get("question", ""))
        self._quiz_note_lbl.hide()
        self._quiz_next_btn.hide()
        self._quiz["answered"] = False
        self._quiz_clear_answers()

        opts = q.get("options") or []
        if opts:
            for text in opts:
                b = self._quiz_btn("   " + text)
                b.clicked.connect(lambda _=False, t=text: self._quiz_submit(t))
                self._quiz_answers_lay.addWidget(b)
        else:
            row = QWidget(); row.setStyleSheet("background: transparent;")
            h = QHBoxLayout(row); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(6)
            field = QLineEdit()
            field.setFont(hud_font(9))
            field.setPlaceholderText("your answer")
            field.setStyleSheet(f"""
                QLineEdit {{
                    background: {C.PANEL2}; color: {C.WHITE};
                    border: 1px solid {C.BORDER}; border-radius: 2px; padding: 4px 7px;
                }}
                QLineEdit:focus {{ border-color: {C.PRI_DIM}; }}
            """)
            send = self._quiz_btn("ANSWER", primary=True)
            send.setFixedWidth(90)
            field.returnPressed.connect(lambda: self._quiz_submit(field.text()))
            send.clicked.connect(lambda: self._quiz_submit(field.text()))
            h.addWidget(field, stretch=1)
            h.addWidget(send)
            self._quiz_answers_lay.addWidget(row)
            field.setFocus()

    def _quiz_submit(self, given: str):
        if self._quiz is None or self._quiz["answered"]:
            return
        self._quiz["answered"] = True
        q = self._quiz["questions"][self._quiz["i"]]
        grader = self._quiz.get("grader")
        verdict = None
        if callable(grader):
            try:
                verdict = grader(q, given)
            except Exception:
                verdict = None
        self._quiz["results"].append({
            "question": q.get("question", ""),
            "type": q.get("type", ""),
            "given": str(given or "").strip(),
            "answer": q.get("answer", ""),
            "correct": verdict,
        })

        for i in range(self._quiz_answers_lay.count()):
            wdg = self._quiz_answers_lay.itemAt(i).widget()
            if wdg is not None:
                wdg.setEnabled(False)

        if verdict is True:
            mark, colour = "✓  correct", C.GREEN
        elif verdict is False:
            mark, colour = "✕  " + str(q.get("answer", "")), C.RED
        else:
            # Open answers and near-miss gap-fills are JARVIS's to judge. Saying
            # so is honest; marking it wrong here would be a guess.
            mark, colour = "…  noted — I'll go over this one with you", C.ACC2
        note = q.get("note") or ""
        self._quiz_note_lbl.setText(mark + (("\n" + note) if note else ""))
        self._quiz_note_lbl.setStyleSheet(f"color: {colour}; background: transparent;")
        self._quiz_note_lbl.show()

        last = self._quiz["i"] >= len(self._quiz["questions"]) - 1
        self._quiz_next_btn.setText("FINISH  →" if last else "NEXT  →")
        self._quiz_next_btn.show()
        self._quiz_next_btn.setFocus()

    def _quiz_next(self):
        if self._quiz is None:
            return
        if self._quiz["i"] >= len(self._quiz["questions"]) - 1:
            self._quiz_finish()
        else:
            self._quiz["i"] += 1
            self._quiz_render()

    def _quiz_finish(self):
        if self._quiz is None:
            return
        topic = self._quiz["topic"]
        results = self._quiz["results"]
        right = sum(1 for r in results if r["correct"] is True)
        unsure = sum(1 for r in results if r["correct"] is None)
        total = len(results)
        self._quiz_panel.hide()
        self._quiz = None

        self._log.append_log(f"QUIZ: {topic or 'quiz'} — {right}/{total} correct")

        # Hand it back to JARVIS as a message, not as a tool return: the tool
        # call ended minutes ago. This is the same channel a dropped file uses.
        lines = [f"[QUIZ_DONE] topic={topic or 'general'} | "
                 f"auto-marked {right}/{total} correct"
                 + (f", {unsure} still need your marking" if unsure else "")]
        for i, r in enumerate(results, 1):
            state = ("correct" if r["correct"] is True
                     else "wrong" if r["correct"] is False else "NEEDS MARKING")
            lines.append(
                f"{i}. [{r['type']}] {r['question']} | they answered: "
                f"{r['given'] or '(blank)'} | expected: {r['answer']} | {state}")
        lines.append(
            "Mark every question flagged NEEDS MARKING yourself — accept an answer "
            "that means the same thing. Then tell them how they did in their own "
            "language: the score, what they got wrong and why, in a couple of "
            "sentences. Offer another round only if it fits. "
            "Remember something only if it would still matter next week — that they "
            "are working through a subject, or keep missing the same thing. A score "
            "from one session is not worth a memory, and a memory per quiz would "
            "bury the things that are.")
        msg = "\n".join(lines)
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def _build_footer(self) -> QWidget:
        """The dock: status on the left, the round buttons in the middle,
        the shortcuts on the right. The two drawers are split by how often a
        thing is touched: the ones you set once behind SETUP, the everyday
        switches behind CONTROLS."""
        dock = Dock()
        self._dock = dock
        self._drawer_btn = dock.add_button(DockButton("gear", "SETUP"))
        self._drawer_btn.setCheckable(True)
        self._drawer_btn.setToolTip("Setup — things you set once")
        self._drawer_btn.clicked.connect(self._toggle_drawer)
        self._ctrl_btn = dock.add_button(DockButton("sliders", "CONTROLS"))
        self._ctrl_btn.setCheckable(True)
        self._ctrl_btn.setToolTip("Controls — the everyday switches")
        self._ctrl_btn.clicked.connect(self._toggle_controls)
        b = dock.add_button(DockButton("look", "LOOK"))
        b.setToolTip("Appearance — colour, centre, panels, motion")
        b.clicked.connect(self._open_appearance)
        b = dock.add_button(DockButton("plug", "PLUGINS"))
        b.setToolTip("Plugins")
        b.clicked.connect(self._open_plugin_manager)
        b = dock.add_button(DockButton("chip", "MEMORY"))
        b.setToolTip("What the assistant remembers")
        b.clicked.connect(self._open_memory_panel)
        self._fs_btn = dock.add_button(DockButton("expand", "SCREEN"))
        self._fs_btn.setToolTip("Fullscreen  [F11]")
        self._fs_btn.clicked.connect(self._toggle_fullscreen)
        dock.finish()
        self._status_strip = dock
        dock.set_shortcuts((("F4", "MUTE"), ("F11", "FULLSCREEN"), ("ESC", "INTERRUPT")))
        self._refresh_status_strip()
        return dock

    # ── Mark 58: modules, lines to the core, start-up, appearance ────────────
    def _modules(self):
        """(look key, panel, side) for every panel that stands round the core."""
        out = []
        for key, name in (("systems", "_sys_panel"), ("windows", "_apps_panel"),
                          ("network", "_net_panel"), ("status", "_status_panel"),
                          ("tasks", "_tasks_panel")):
            if hasattr(self, name):
                out.append((key, getattr(self, name), "left"))
        return out

    def _update_connectors(self) -> None:
        """Panel-to-core connectors are retired (flat matte); kept for callers."""
        return

    def _start_boot(self) -> None:
        try:
            self.hud.start_boot()
            i = 0
            for _key, panel, _side in self._modules():
                if panel.isVisible():
                    panel.start_reveal(180 + i * 120)
                    i += 1
        except Exception as e:
            print(f"[HUD] start-up build skipped: {e}")

    def _on_look_changed(self, key: str) -> None:
        if key == "appearance":
            old = current_palette()
            set_appearance(LOOK["appearance"], _read_full_config().get("ui_color", ""))
            retheme_all_widgets(old, current_palette())
            # Refresh code syntax highlighters so tokens re-colour immediately.
            if hasattr(self, "_chat"):
                from gui.message import CodeHighlighter
                for ed in self._chat.findChildren(QWidget):
                    hl = getattr(ed, "_highlighter", None)
                    if isinstance(hl, CodeHighlighter):
                        hl.refresh_palette()
        self._fit_side_columns()
        self._apply_look_modules()
        root = self.centralWidget()
        root.update()
        for w in root.findChildren(QWidget):
            w.update()

    def _open_appearance(self) -> None:
        if self._appearance_overlay is not None:
            try:
                self._appearance_overlay.hide()
                self._appearance_overlay.deleteLater()
            except RuntimeError:
                pass
        self._close_setup()
        self._close_controls()
        cfg = _read_full_config()
        ov = AppearanceOverlay(self.hud.hud_style, cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
                               parent=self.centralWidget())
        ov.centre_picked.connect(self._set_hud_style)
        ov.accent_picked.connect(self._set_accent)
        ov.custom_colour.connect(self._open_customize)
        ov.closed.connect(lambda o=ov: self._appearance_closed(o))
        self._appearance_overlay = ov
        self._centre_overlay(ov)

    def _appearance_closed(self, ov) -> None:
        self._appearance_overlay = None
        try:
            again = bool(ov.property("reopen"))
        except RuntimeError:
            again = False
        if again:
            QTimer.singleShot(0, self._open_appearance)

    def _set_hud_style(self, style: str) -> None:
        from memory.config_manager import save_hud_style
        save_hud_style(style)
        self.hud.set_hud_style(style, animate=LOOK.motion > 0)
        if hasattr(self, "_style_switch"):
            self._style_switch.set_current(style, animate=LOOK.motion > 0)
        self._refresh_hud_btn()
        QTimer.singleShot(0, self._update_connectors)

    def _set_accent(self, hx: str) -> None:
        self._preview_ui_color(hx)
        try:
            from memory.config_manager import update_config
            update_config(ui_color=hx.strip().lower())
        except Exception as e:
            self._log.append_log(f"ERR: Colour not saved — {e}")
        self._on_look_changed("accent")

    def _browse_file(self, *_a):
        """Paperclip button: reuse the existing file/folder picker."""
        if hasattr(self, "_drop_zone"):
            self._drop_zone._browse()

    def _fit_chat_dock(self, chip_visible: bool) -> None:
        if hasattr(self, "_chat_dock"):
            self._chat_dock.updateGeometry()

    def _clear_file(self, *_a):
        """Remove the attached file from the chip and the picker state."""
        self._current_file = None
        if hasattr(self, "_drop_zone"):
            self._drop_zone.clear_file()
        if hasattr(self, "_file_chip"):
            self._file_chip.hide()
        self._fit_chat_dock(False)
        if hasattr(self, "_input"):
            self._input.setFocus()

    def _on_file_selected(self, path: str):
        self._current_file = path
        p    = Path(path)
        cat  = _file_category(p)
        icon, _ = _FILE_ICONS.get(cat, _FILE_ICONS["unknown"])
        if cat == "folder":
            n = self._drop_zone._folder_files
            self._file_chip_lbl.setText(f"{p.name}  ·  {n} files")
            self._file_chip.show()
            self._fit_chat_dock(True)
            self._log.append_log(f"FOLDER: {p.name} ({n} files) loaded")
            if self.on_text_command:
                msg = (
                    f"[FOLDER_UPLOADED] path={path} | name={p.name} | files={n} | "
                    f"Briefly tell the user the project folder '{p.name}' is loaded "
                    f"and that you can improve, fix or extend it with the coding "
                    f"model — ask what they want changed. When they say, call "
                    f"dev_agent with mode='improve' and their request as the "
                    f"description."
                )
                threading.Thread(target=self.on_text_command, args=(msg,),
                                 daemon=True).start()
            return
        size = _fmt_size(p.stat().st_size)
        self._file_chip_lbl.setText(f"{p.name}  ·  {size}")
        self._file_chip.show()
        self._fit_chat_dock(True)
        self._log.append_log(f"FILE: {p.name} ({size}) loaded")
        if self.on_text_command:
            msg = (
                f"[FILE_UPLOADED] path={path} | name={p.name} | "
                f"type={p.suffix.lstrip('.')} | size={size} | "
                f"Briefly tell the user you can see the file '{p.name}' "
                f"({size}) has been uploaded and ask what they'd like to do with it."
            )
            threading.Thread(target=self.on_text_command, args=(msg,), daemon=True).start()

    def notify_phone_connected(self) -> None:
        if self._remote_overlay and self._remote_overlay.isVisible():
            self._remote_overlay.mark_connected()

    def _open_remote(self):
        if not self.on_remote_clicked:
            self._log.append_log("SYS: Dashboard not running — remote unavailable.")
            return
        result = self.on_remote_clicked()
        if not result:
            self._log.append_log("SYS: Could not generate remote key.")
            return
        url    = result[0]
        key    = result[1]
        auto   = result[2] if len(result) >= 3 else ""
        manual = result[3] if len(result) >= 4 else url
        berr   = result[4] if len(result) >= 5 else ""
        if self._remote_overlay:
            try:
                self._remote_overlay._do_close()
            except RuntimeError:
                pass
        cw  = self.centralWidget()
        ow, oh = RemoteKeyOverlay._OW, RemoteKeyOverlay._OH
        ov  = RemoteKeyOverlay(url, key, auto_login_url=auto, manual_url=manual,
                               expiry_secs=600, parent=cw,
                               bind_error=berr)
        ov.set_new_key_callback(self.on_remote_clicked)
        ov.closed.connect(lambda: setattr(self, '_remote_overlay', None))
        self._show_popup(ov, ow, oh)
        self._remote_overlay = ov
        self._log.append_log(f"SYS: Remote key generated — manual: {manual or url}")

    # ── Auto-start ──────────────────────────────────────────────────────────────

    def _check_autostart(self) -> bool:
        """Returns True if auto-start is currently registered on this OS."""
        try:
            if _OS == "Windows":
                import winreg
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_READ)
                try:
                    winreg.QueryValueEx(key, "JARVIS_AI")
                    return True
                except FileNotFoundError:
                    return False
                finally:
                    winreg.CloseKey(key)
            elif _OS == "Darwin":
                return (Path.home() / "Library" / "LaunchAgents"
                        / "com.jarvis.assistant.plist").exists()
            else:
                return (Path.home() / ".config" / "autostart" / "jarvis.desktop").exists()
        except Exception:
            return False

    def _toggle_autostart(self):
        currently_on = self._check_autostart()
        try:
            script = str(Path(__file__).resolve().parent.parent / "main.py")
            if _OS == "Windows":
                import winreg
                reg = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                    r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_ALL_ACCESS)
                if currently_on:
                    winreg.DeleteValue(reg, "JARVIS_AI")
                else:
                    pythonw = Path(sys.executable).parent / "pythonw.exe"
                    exe = str(pythonw if pythonw.exists() else sys.executable)
                    winreg.SetValueEx(reg, "JARVIS_AI", 0, winreg.REG_SZ,
                                      f'"{exe}" "{script}"')
                winreg.CloseKey(reg)
            elif _OS == "Darwin":
                plist_dir = Path.home() / "Library" / "LaunchAgents"
                plist_dir.mkdir(parents=True, exist_ok=True)
                plist = plist_dir / "com.jarvis.assistant.plist"
                if currently_on:
                    plist.unlink(missing_ok=True)
                else:
                    plist.write_text(
                        '<?xml version="1.0" encoding="UTF-8"?>\n'
                        '<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" '
                        '"http://www.apple.com/DTDs/PropertyList-1.0.dtd">\n'
                        '<plist version="1.0"><dict>\n'
                        '  <key>Label</key><string>com.jarvis.assistant</string>\n'
                        '  <key>ProgramArguments</key><array>\n'
                        f'    <string>{sys.executable}</string>\n'
                        f'    <string>{script}</string>\n'
                        '  </array>\n'
                        '  <key>RunAtLoad</key><true/>\n'
                        '</dict></plist>\n'
                    )
            else:
                desk_dir = Path.home() / ".config" / "autostart"
                desk_dir.mkdir(parents=True, exist_ok=True)
                desk = desk_dir / "jarvis.desktop"
                if currently_on:
                    desk.unlink(missing_ok=True)
                else:
                    desk.write_text(
                        "[Desktop Entry]\n"
                        f"Name={self._assistant_name}\n"
                        f"Exec={sys.executable} {script}\n"
                        "Type=Application\nTerminal=false\n"
                        "X-GNOME-Autostart-enabled=true\n"
                    )
            enabled = not currently_on
            self._update_autostart_btn(enabled)
            self._log.append_log(
                f"SYS: Auto-start {'enabled' if enabled else 'disabled'}.")
        except Exception as e:
            self._log.append_log(f"ERR: Auto-start failed — {e}")

    def _update_autostart_btn(self, enabled: bool):
        if not hasattr(self, '_autostart_btn'):
            return
        self._autostart_btn.setText("Auto-start: On" if enabled else "Auto-start: Off")
        self._autostart_btn.setStyleSheet(btn_css("on" if enabled else "off"))

    def _set_unlock_pin(self):
        """The PIN that opens the lock screen another way (core/inputlock) -
        when Face Lock does not recognise the owner. Only its hash is kept."""
        from PyQt6.QtWidgets import QInputDialog, QLineEdit, QMessageBox
        from core import inputlock
        pw = QLineEdit.EchoMode.Password
        current = ""
        if inputlock.has_pin():
            current, ok = QInputDialog.getText(self, "Unlock PIN", "Your current PIN:", pw)
            if not ok:
                return
        pin, ok = QInputDialog.getText(
            self, "Unlock PIN",
            "A new PIN (at least 4 characters). It opens the lock screen when Face Lock "
            "does not recognise you:", pw)
        if not ok:
            return
        problem = inputlock.pin_problem(pin)
        if problem:
            QMessageBox.warning(self, "Unlock PIN", f"That PIN cannot be used: {problem}.")
            return
        again, ok = QInputDialog.getText(self, "Unlock PIN", "The same PIN again:", pw)
        if not ok:
            return
        if again.strip() != pin.strip():
            QMessageBox.warning(self, "Unlock PIN", "The two PINs are not the same. Nothing was changed.")
            return
        if inputlock.set_pin(pin, current):
            QMessageBox.information(self, "Unlock PIN", "Saved.")
        else:
            QMessageBox.warning(self, "Unlock PIN", "That is not your current PIN. Nothing was changed.")

    def _toggle_brief(self):
        from memory.config_manager import get_brief_enabled, save_brief_enabled
        new_val = not get_brief_enabled()
        save_brief_enabled(new_val)
        self._update_brief_btn(new_val)
        # The briefing is a routine now (core/routines); the switch drives it.
        try:
            from core.routines import desktop as _routines
            _routines.set_builtin_enabled("briefing", new_val)
        except Exception as e:
            print(f"[Routines] briefing switch not mirrored: {e}")

    # ── Wake word settings ───────────────────────────────────────────────────

    def _wake_state(self) -> dict:
        """Combined state for the two wake-word buttons. Readiness is a cheap,
        deterministic on-disk check now (see core.wake_word.is_ready), so there
        is nothing to cache — the button never flickers to a stale value."""
        if self.wake_get_state:
            try:
                s = self.wake_get_state()
                return {"ready": bool(s.get("ready")),
                        "enabled": bool(s.get("enabled")),
                        "awake": bool(s.get("awake"))}
            except Exception:
                pass
        # Before JarvisLive has wired its callback (drawer built at startup).
        ready, enabled = False, False
        try:
            from core.wake_word import is_ready
            from memory.config_manager import get_wake_word_enabled
            ready, enabled = is_ready(), get_wake_word_enabled()
        except Exception:
            pass
        return {"ready": ready, "enabled": enabled, "awake": True}

    def _refresh_wake_btns(self):
        if not hasattr(self, '_wake_btn'):
            return
        st = self._wake_state()
        _on, _off = btn_css("on"), btn_css("off")
        self._wake_btn.setEnabled(True)
        if not st["ready"]:
            self._wake_btn.setText("Wake word: Download")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()
        elif st["enabled"]:
            self._wake_btn.setText("Wake word: On")
            self._wake_btn.setStyleSheet(_on)
            self._wake_sleep_btn.show()
            self._wake_sleep_btn.setText("Sleep now" if st["awake"] else "Wake now")
            self._wake_sleep_btn.setStyleSheet(_off)
        else:
            self._wake_btn.setText("Wake word: Off")
            self._wake_btn.setStyleSheet(_off)
            self._wake_sleep_btn.hide()

    def _refresh_talk_btns(self):
        """Repaint the push-to-talk row from the saved setting."""
        if not hasattr(self, "_ptt_btn"):
            return
        from core.hotkey import chord_label
        from memory.config_manager import get_push_to_talk_enabled

        ptt = get_push_to_talk_enabled()
        self._ptt_btn.setText(f"Push-to-talk: {chord_label()}" if ptt
                              else "Push-to-talk: Off")
        self._ptt_btn.setStyleSheet(btn_css("on" if ptt else "off"))
        self._ptt_btn.setToolTip(
            "Microphone stays closed until you hold the key — nothing is sent "
            "while you are not holding it." if ptt
            else "Hold a key to talk instead of streaming the mic continuously.")

    def _refresh_hud_btn(self):
        from memory.config_manager import get_hud_style
        style = get_hud_style()
        # None of them is "off", so all read as active — this is a choice
        # between looks, not a switch with a disabled side. Each tap moves on.
        self._hud_btn.setText({
            "face": "Style: Animated avatar",
            "orb": "Style: Living orb",
            "core": "Style: Reactor core",
        }.get(style, "Style: Deck core"))
        self._hud_btn.setStyleSheet(btn_css("choice"))
        self._hud_btn.setToolTip({
            "face": "An animated head that speaks your words and shows what Veridic 1.0 is "
                    "doing. Tap to switch to the living orb.",
            "orb": "A fluid, glass-like orb that breathes and reacts smoothly to audio. "
                   "Tap to switch to the deck core.",
            "core": "A 3-D reactor core that turns with the state and moves with your "
                    "voice. Tap to switch to the animated avatar.",
        }.get(style, "Rings around the voice: cyan while listening, amber while speaking. "
                     "Tap to switch to the reactor core."))

    def _toggle_hud_style(self):
        """Swap the centrepiece. All objects stay in memory, so the change is
        instant and switching back costs nothing."""
        from memory.config_manager import HUD_STYLES, get_hud_style, save_hud_style
        now = get_hud_style()
        want = HUD_STYLES[(HUD_STYLES.index(now) + 1) % len(HUD_STYLES)] if now in HUD_STYLES else "orb"
        save_hud_style(want)
        try:
            self.hud.set_hud_style(want, animate=LOOK.motion > 0)
            if hasattr(self, "_style_switch"):
                self._style_switch.set_current(want, animate=LOOK.motion > 0)
        except Exception:
            pass
        self._refresh_hud_btn()
        self._log.append_log({
            "face": "SYS: HUD switched to the animated avatar.",
            "orb": "SYS: HUD switched to the living orb.",
            "core": "SYS: HUD switched to the reactor core.",
        }.get(want, "SYS: HUD switched to the deck core."))

    def _toggle_ptt(self):
        from memory.config_manager import (get_push_to_talk_enabled,
                                           save_push_to_talk_enabled)
        want = not get_push_to_talk_enabled()
        save_push_to_talk_enabled(want)
        scope = None
        if self.on_push_to_talk:
            try:
                scope = self.on_push_to_talk(want)
            except Exception as e:
                self._log.append_log(f"ERR: Push-to-talk failed — {e}")
                save_push_to_talk_enabled(False)
                want = False
        self._apply_ptt_shortcut(want and scope != "global")
        self._refresh_talk_btns()

    def _apply_ptt_shortcut(self, needed: bool):
        """Bind the chord inside the window when no global hook is available.

        On macOS and Linux there is no dependency-free way to read global key
        state, so the chord is at least live whenever this window has focus.
        Qt gives no key-release for a QShortcut, so a press latches the mic open
        and a short timer closes it; held down, auto-repeat keeps pushing that
        timer out, which behaves like holding a key.
        """
        from PyQt6.QtGui import QKeySequence, QShortcut
        from core.hotkey import qt_sequence

        if not needed:
            sc = getattr(self, "_ptt_sc", None)
            if sc is not None:
                sc.setEnabled(False)
                self._ptt_sc = None
            self._ptt_hold(False)
            return
        if getattr(self, "_ptt_sc", None) is not None:
            return

        self._ptt_release = QTimer(self)
        self._ptt_release.setSingleShot(True)
        self._ptt_release.setInterval(420)
        self._ptt_release.timeout.connect(lambda: self._ptt_hold(False))

        def _press():
            self._ptt_hold(True)
            self._ptt_release.start()

        self._ptt_sc = QShortcut(QKeySequence(qt_sequence()), self)
        self._ptt_sc.setAutoRepeat(True)
        self._ptt_sc.activated.connect(_press)

    def _ptt_hold(self, held: bool):
        """Report a windowed press/release to whoever owns the microphone."""
        cb = getattr(self, "ptt_hold", None)
        if cb:
            try:
                cb(bool(held))
            except Exception:
                pass

    def _toggle_wake_word(self):
        st = self._wake_state()
        if not st["ready"]:
            # First time: download openwakeword + model in a worker thread.
            self._wake_btn.setText("⬇  DOWNLOADING… (one-time)")
            self._wake_btn.setEnabled(False)
            def _work():
                try:
                    from core.wake_word import install_and_download
                    ok, msg = install_and_download(
                        logger=lambda m: self._log_sig.emit(f"SYS: {m}"))
                except Exception as e:
                    ok, msg = False, str(e)
                if ok and self.on_wake_toggle:
                    try:
                        self.on_wake_toggle(True)   # auto-enable after a successful download
                    except Exception:
                        pass
                self._wake_dl_sig.emit(ok, msg)
            threading.Thread(target=_work, daemon=True).start()
            return
        # Already downloaded → just flip enabled/disabled through JarvisLive.
        if self.on_wake_toggle:
            try:
                self.on_wake_toggle(not st["enabled"])
            except Exception:
                pass
        self._refresh_wake_btns()

    def _on_wake_install_done(self, ok: bool, msg: str):
        self._log_sig.emit(f"SYS: {'Wake word ready.' if ok else 'Wake word setup failed: ' + msg}")
        self._refresh_wake_btns()

    def _tap_wake_manual(self):
        if self.on_wake_manual:
            try:
                self.on_wake_manual()
            except Exception:
                pass
        self._refresh_wake_btns()

    def _update_brief_btn(self, enabled: bool):
        if not hasattr(self, '_brief_btn'):
            return
        self._brief_btn.setText("Morning brief: On" if enabled else "Morning brief: Off")
        self._brief_btn.setStyleSheet(btn_css("on" if enabled else "off"))

    def _open_customize(self):
        cfg = _read_full_config()
        if self._customize_overlay:
            try:
                self._customize_overlay.hide()
            except RuntimeError:
                pass
        cw = self.centralWidget()
        ov = CustomizeOverlay(
            cfg.get("assistant_name", "Veridic 1.0") or "Veridic 1.0",
            cfg.get("user_name", ""),
            cfg.get("ui_color", "") or DEFAULT_UI_COLOR,
            cfg.get("voice_name", ""),
            parent=cw,
        )
        ov.on_preview = self._preview_ui_color
        ov.saved.connect(self._apply_name_update)
        self._show_popup(ov, CustomizeOverlay._OW, CustomizeOverlay._OH)
        self._customize_overlay = ov

    def _preview_ui_color(self, hex_color: str):
        """Live preview — paints the whole interface the new colour (does NOT write to config)."""
        old = current_palette()
        if apply_ui_accent(hex_color):
            retheme_all_widgets(old, current_palette())

    def _update_window_title(self):
        name = self._assistant_name
        self.setWindowTitle(APP_VERSION if name.casefold() == APP_VERSION.casefold()
                            else f"{name} — {APP_VERSION}")

    def _apply_name_update(self, name: str, user_name: str, ui_color: str = "",
                           voice: str = ""):
        """Update all name/theme-dependent UI elements and persist to config."""
        self._assistant_name = name.strip() or "Veridic 1.0"
        display = self._assistant_name.upper()
        self._update_window_title()
        self._nav_rail.brand.setText(self._assistant_name)
        self._nav_rail.brand.setAccessibleName(self._assistant_name)
        self._nav_rail.brand.setToolTip(f"{self._assistant_name}  •  Toggle sidebar (Ctrl+B)")
        self._user_name = user_name.strip()
        if hasattr(self, "_input"):
            self._input.setPlaceholderText(f"Ask {self._assistant_name} anything...")
        self._tick_clock()
        self._title_lbl.setToolTip(self._subtitle(display))
        self._log._ai_name_lc = self._assistant_name.lower()
        if hasattr(self, "_chat"):
            self._chat._ai_name_lc = self._assistant_name.lower()
        if hasattr(self, "_sys_log"):
            self._sys_log._ai_name_lc = self._assistant_name.lower()
        self.hud._assistant_name = display

        color_changed = False
        if ui_color:
            old = current_palette()
            if apply_ui_accent(ui_color):
                # Live-paint the whole interface (panels, buttons, borders, HUD)
                retheme_all_widgets(old, current_palette())
                color_changed = old["PRI"] != C.PRI

        # Voice change → persist and, if it actually changed, rebuild the Live
        # session so the new voice takes effect (it's fixed at connect time).
        voice_changed = False
        if voice:
            from memory.config_manager import get_voice, save_voice
            if voice != get_voice():
                save_voice(voice)
                voice_changed = True

        try:
            from memory.config_manager import update_config
            fields = {"assistant_name": self._assistant_name, "user_name": user_name.strip()}
            if ui_color:
                fields["ui_color"] = ui_color.strip().lower()
            update_config(**fields)
            self._log.append_log(f"SYS: Identity updated — {display}")
            if color_changed:
                self._log.append_log(f"SYS: UI colour applied — {ui_color}")
            if voice_changed:
                self._log.append_log(f"SYS: Voice set — {voice}")
        except Exception as e:
            self._log.append_log(f"ERR: Config save failed — {e}")

        self._refresh_identity_rows()

        if voice_changed and self.on_voice_change:
            self.on_voice_change()

    def _centre_overlay(self, ov) -> None:
        """Place a floating overlay in the middle of the HUD and show it."""
        self._show_popup(ov)

    # ── Pop-ups: one at a time, always inside the window ─────────────────────
    _POPUP_TYPES = ("SetupOverlay", "CustomizeOverlay", "PluginManagerOverlay",
                    "AudioDeviceOverlay", "MemoryOverlay", "PluginSettingsOverlay",
                    "RemoteKeyOverlay", "ProvidersOverlay", "AppearanceOverlay",
                    "AttendancePanel")

    def _popups(self) -> list:
        cw = self.centralWidget()
        if cw is None:
            return []
        return [w for w in cw.children()
                if isinstance(w, QWidget) and type(w).__name__ in self._POPUP_TYPES]

    def _close_popups(self, keep=None) -> None:
        """Close every open pop-up except `keep` (and first-run setup, which
        stays until it is done)."""
        for w in self._popups():
            if w is keep or not w.isVisible() or type(w).__name__ == "SetupOverlay":
                continue
            try:
                if hasattr(w, "_do_close"):
                    w._do_close()
                else:
                    w.hide()
            except RuntimeError:
                pass

    def _show_popup(self, ov, w: int | None = None, h: int | None = None) -> None:
        """Show a pop-up: the others close, the drawers close, and it is
        fitted between the header and the dock - now and on every resize."""
        if self._mode == "floating":
            self._toggle_float()
        self._close_popups(keep=ov)
        self._close_setup()
        self._close_controls()
        if hasattr(self, "_notice_popover"):
            self._notice_popover.hide()
        if w is None or h is None:
            ov.adjustSize()
            hint = ov.sizeHint()
            w = w or max(ov.width(), hint.width())
            h = h or max(ov.height(), hint.height())
        ov._want = (int(w), int(h))
        self._fit_popup(ov)
        ov.show()
        ov.raise_()

    def _fit_popup(self, ov) -> None:
        cw = self.centralWidget()
        want_w, want_h = getattr(ov, "_want", (ov.width(), ov.height()))
        top = (self._header.height() + 6) if hasattr(self, "_header") else 8
        bottom = cw.height() - ((self._dock.height() + 4) if hasattr(self, "_dock") else 8)
        if bottom - top < 320:                       # tiny window: use all of it
            top, bottom = 6, cw.height() - 6
        avail_w = max(200, cw.width() - 24)
        if ov.minimumWidth() == ov.maximumWidth() and ov.minimumWidth() > avail_w:
            ov.setFixedWidth(avail_w)
        w = min(want_w, avail_w)
        if ov.minimumWidth() == ov.maximumWidth():
            w = ov.minimumWidth()
        h = max(120, min(want_h, bottom - top))
        ov.setGeometry((cw.width() - w) // 2, top + max(0, (bottom - top - h) // 2), w, h)

    # ── Audio devices ────────────────────────────────────────────────────────

    def _open_audio_devices(self):
        ov = AudioDeviceOverlay(parent=self.centralWidget())
        ov.picked.connect(self._on_audio_devices_applied)
        self._centre_overlay(ov)
        self._audio_overlay = ov            # keep a reference so it isn't GC'd

    def _on_audio_devices_applied(self):
        self._log.append_log("SYS: Audio devices updated.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Engine & providers ───────────────────────────────────────────────────

    def _open_providers(self):
        """Open the engine panel. Everything it needs is imported on this call.

        A failure here must not take the drawer with it — the folder can be
        deleted, which is the point of it being a folder, and the honest answer
        to that is a line in the log rather than a traceback.
        """
        try:
            ov = ProvidersOverlay(parent=self.centralWidget())
        except ImportError:
            self._log.append_log(
                "SYS: The providers folder is not installed — "
                "the assistant runs on Gemini Live.")
            return
        except Exception as e:
            self._log.append_log(f"SYS: Provider settings unavailable: {e}")
            return
        ov.changed.connect(self._on_providers_applied)
        self._centre_overlay(ov)
        self._providers_overlay = ov        # keep a reference so it isn't GC'd

    def _on_providers_applied(self):
        """Rebuild the session so the new engine takes over.

        Reuses the audio-device callback rather than adding a second one: both
        mean 'the conversation has to be rebuilt', main.py already keeps the
        transcript across such a rebuild through session resumption, and one
        path that is known to work is better than two that look alike."""
        self._refresh_identity_rows()
        self._log.append_log("SYS: Engine settings saved — reconnecting.")
        if self.on_audio_device_change:
            self.on_audio_device_change()

    # ── Memory panel ─────────────────────────────────────────────────────────

    def _open_memory_panel(self):
        ov = MemoryOverlay(parent=self.centralWidget())
        self._centre_overlay(ov)
        self._memory_overlay = ov

    # ── Irreversible-action confirmation ─────────────────────────────────────

    def _show_confirm_banner(self, title: str, detail: str):
        if getattr(self, "_settings_dialog", None):
            self._settings_dialog.reject()
        self._hide_confirm_banner()
        ov = ConfirmBanner(title, detail, parent=self.centralWidget())
        ov.answered.connect(self._on_confirm_answered)
        self._centre_overlay(ov)
        self._confirm_overlay = ov

    def _hide_confirm_banner(self):
        ov = getattr(self, "_confirm_overlay", None)
        if ov is not None:
            ov.hide()
            ov.deleteLater()
            self._confirm_overlay = None

    def _on_confirm_answered(self, accepted: bool):
        # Tear the banner down first: core.confirm.resolve() may be about to
        # shut the machine down, and a live widget mid-callback is not where you
        # want to be when that happens.
        self._hide_confirm_banner()
        try:
            from core.confirm import resolve
            resolve(bool(accepted))
        except Exception as e:
            self._log.append_log(f"ERR: Confirmation failed — {e}")

    def _open_plugin_manager(self):
        plugins = self.get_plugins() if self.get_plugins else []
        cw = self.centralWidget()
        ov = PluginManagerOverlay(plugins, parent=cw)
        self._show_popup(ov, ov.sizeHint().width(), ov.sizeHint().height())
        self._plugin_manager_overlay = ov   # keep a reference so it isn't GC'd

    def _open_plugin_settings(self):
        sections = self.get_plugin_settings() if self.get_plugin_settings else []
        cw = self.centralWidget()
        ov = PluginSettingsOverlay(sections, parent=cw)
        self._show_popup(ov, PluginSettingsOverlay._OW, 560)
        self._plugin_settings_overlay = ov   # keep a reference so it isn't GC'd

    # ── Clipboard intelligence ───────────────────────────────────────────────────

    def _on_clipboard_changed(self):
        try:
            text = QApplication.clipboard().text().strip()
            if len(text) >= 10:
                self._clipboard_sig.emit(text)
        except Exception:
            pass

    def _show_clipboard_panel(self, text: str):
        self._clipboard_panel.show_clipboard(text)
        self._position_clipboard_panel()

    def _position_clipboard_panel(self):
        cw = self.centralWidget()
        pw = ClipboardPanel._W
        ph = self._clipboard_panel.sizeHint().height() or ClipboardPanel._H
        x = (cw.width() - pw) // 2
        y = cw.height() - ph - 6
        self._clipboard_panel.setGeometry(x, y, pw, ph)
        self._clipboard_panel.raise_()

    def _on_clipboard_action(self, cmd: str):
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(cmd,), daemon=True).start()

    # ────────────────────────────────────────────────────────────────────────────

    def _escape(self):
        if self._restricted_overlay():
            return
        for widget in self._popups():
            if widget.isVisible():
                self._close_popups()
                return
        if self._notice_popover.isVisible():
            self._notice_popover.hide()
        elif self._quick_drawer.isVisible() or self._ctrl_drawer.isVisible():
            self._close_setup()
            self._close_controls()
        else:
            self._do_interrupt()

    def _do_interrupt(self):
        if self.on_interrupt:
            self.on_interrupt()
            self.hud._visemes = None
            self.hud._vis_i = None
        if hasattr(self, "_interrupt_btn"):
            self._interrupt_btn.setChecked(bool(self.hud.speaking))

    def _toggle_mute(self):
        # A deliberate press settles the question: whatever the video did, or is
        # about to do, the user has now said what they want.
        self._video_auto_muted = False
        self._set_muted(not self._muted)

    def _set_muted(self, muted: bool, note: str = ""):
        muted = bool(muted)
        if muted == self._muted:
            return
        self._muted = muted
        self.hud.muted = muted
        self._style_mute_btn()
        if muted:
            self._apply_state("MUTED")
            self._log.append_log("SYS: Microphone muted." + (f" {note}" if note else ""))
        else:
            self._apply_state("LISTENING")
            self._log.append_log("SYS: Microphone active." + (f" {note}" if note else ""))

    def _style_mute_btn(self):
        if hasattr(self, "_mute_btn"):
            if self._muted:
                self._mute_btn.set_look("mic_off", "", "RED", filled=True)
            else:
                self._mute_btn.set_look("mic", "", "GREEN", filled=False)
        if hasattr(self, "_voice_dock"):
            busy = self.hud.state in ("SPEAKING", "THINKING", "PROCESSING")
            self._voice_dock.sync_state(self._muted, busy)
        self._refresh_status_strip()

    def _send(self):
        txt = self._input.text().strip()
        if not txt:
            return
        if not self.on_text_command:
            self._show_notice("Assistant unavailable", "Connect an AI provider in Settings to send this message.", "warning")
            return
        self._input.clear()
        self._sync_composer_actions()
        self._chat_open = True
        self._chat_unread = 0
        self._log.append_log(f"You: {txt}")
        if self.on_text_command:
            threading.Thread(target=self.on_text_command, args=(txt,), daemon=True).start()

    def _apply_state(self, state: str):
        if self.hud.speaking and state != "SPEAKING":
            self.hud._visemes = None
            self.hud._vis_i = None
        self.hud.state    = state
        self.hud.speaking = (state == "SPEAKING")
        if hasattr(self, "_state_chip"):
            self._state_chip.set_state("MUTED" if self._muted else state)
        busy = state in ("SPEAKING", "THINKING", "PROCESSING")
        if hasattr(self, "_voice_dock"):
            self._voice_dock.sync_state(self._muted, busy)
        self._sync_composer_actions()

    def _apply_caption(self, text: str):
        self.hud.set_caption(text)
        self._chat.set_partial(text if self._mode == "assistant" else "")

    def _check_config(self) -> bool:
        d = _read_full_config()
        if not d.get("os_system"):
            return False
        providers = d.get("providers") if isinstance(d.get("providers"), dict) else {}
        # A Gemini key, or a choice to run without one: a local engine needs no key.
        return bool(d.get("gemini_api_key") or d.get("local_only")
                    or str(providers.get("mode") or "").lower() == "pipeline")

    def _show_setup(self):
        ov = SetupOverlay(self.centralWidget())
        ov.done.connect(self._on_setup_done)
        self._show_popup(ov, 460, 440)
        self._overlay = ov

    def _on_setup_done(self, key: str, os_name: str):
        # Merged into the settings, never written over them. This used to replace
        # the whole file with these two keys, so re-entering a key after an
        # "API key invalid" error erased every other setting — the wake word, the
        # local engine, plugin credentials, the assistant's name.
        from memory.config_manager import update_config
        fields = {"os_system": os_name, "local_only": not key}
        if key:
            fields["gemini_api_key"] = key
        update_config(**fields)
        try:
            from core import gemini as _gemini
            _gemini.api_key(refresh=True)
        except Exception:
            pass
        if not key:
            QTimer.singleShot(400, self._open_providers)
        self._ready = True
        if self._overlay:
            self._overlay.hide()
            self._overlay = None
        self._apply_state("LISTENING")
        self._assistant_name = _read_full_config().get("assistant_name", "Veridic 1.0") or "Veridic 1.0"
        self._log.append_log(f"SYS: Initialised. OS={os_name.upper()}. {self._assistant_name} online.")


