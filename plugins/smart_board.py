"""Veridic Plugin: Voice-Controlled Classroom Smart Board, Note 3 & Presentation Controller.
Provides hands-free control of classroom Note 3 (EasiNote) interactive whiteboard software,
PowerPoint presentations, and PDF slides:
- Realistic handwritten chalkboard notes generation and live clipboard paste into Note 3 (Ctrl+V)
- New page creation (Ctrl+M / Ctrl+N), next slide, previous slide, jump to beginning/end
- Fullscreen slideshow start (Shift+F5) and exit (ESC)
- Virtual laser pointer (Ctrl+L), pen annotation (Ctrl+P), eraser (E), arrow (Ctrl+A)
- Digital whiteboard launcher and clean session management
"""
from __future__ import annotations
import ctypes
import io
import math
import tempfile
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from PIL import Image, ImageDraw, ImageFont
try:
    import win32clipboard
    _HAS_WIN32CLIPBOARD = True
except ImportError:
    _HAS_WIN32CLIPBOARD = False

PLUGIN = {
    "name": "smart_board",
    "description": (
        "Voice-controlled Classroom Smart Board & Presentation Controller. Writes accurate handwritten notes "
        "directly onto the built-in Smart Blackboard. Also supports open_whiteboard, new_page, clear_screen, save, "
        "presentation controls (next, previous, start, exit, black_screen, white_screen, laser_pointer, pen, eraser, arrow), "
        "side-by-side diagram+notes, live graph plotter, step-by-step reveal, and voice-to-PDF snapshot + class share."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "action": {
                "type": "STRING",
                "description": (
                    "Smart board action: 'handwritten_notes' (generate and paste handwritten notes onto Note 3 or animate "
                    "them on the built-in Smart Blackboard), 'open_whiteboard' (launch Note 3/smart board), 'next' (advance page/slide), "
                    "'previous' (previous page/slide), 'new_page' (add new blank page), 'pen' (activate drawing pen/marker), "
                    "'eraser' (activate eraser), 'clear_screen' (clear canvas/board), 'save' (save whiteboard session), "
                    "'close_whiteboard' (close Note 3), 'start' (fullscreen slideshow/presentation), 'exit' (exit presentation/desktop mode), "
                    "'black_screen' (blackboard screen), 'white_screen' (whiteboard screen), 'laser_pointer' (laser cursor), "
                    "'arrow' (standard pointer), 'side_by_side' (diagram on left + notes on right), 'plot_graph' (plot y = f(x) with "
                    "roots/vertex/intersections), 'next_step' (reveal next line of a queued derivation), 'send_board_pdf' (export the board as PDF "
                    "and send to the class on Telegram/WhatsApp)."
                ),
                "enum": [
                    "handwritten_notes",
                    "next",
                    "previous",
                    "new_page",
                    "start",
                    "exit",
                    "black_screen",
                    "white_screen",
                    "laser_pointer",
                    "pen",
                    "eraser",
                    "clear_screen",
                    "save",
                    "close_whiteboard",
                    "arrow",
                    "first",
                    "last",
                    "open_whiteboard",
                    "open_presentation",
                    "side_by_side",
                    "plot_graph",
                    "next_step",
                    "send_board_pdf",
                ],
            },
            "topic": {
                "type": "STRING",
                "description": (
                    "Subject or topic for handwritten notes on Note 3 / Smart Blackboard (e.g. 'Quadratic Equations', "
                    "'Arithmetic Progression', 'Triangles BPT Theorem', 'Trigonometry', 'Circles', 'Newton Laws', etc.)."
                ),
            },
            "content": {
                "type": "STRING",
                "description": "Optional specific text, formulas, or bullet points to write on the Note 3 whiteboard.",
            },
            "file_path": {
                "type": "STRING",
                "description": "Path to presentation or document file (PPTX, PDF) to open on the smart board.",
            },
            "count": {
                "type": "STRING",
                "description": "Number of slides to skip or move forward/backward (default: 1).",
            },
            "second_equation": {
                "type": "STRING",
                "description": "Optional second equation f(x) = g(x) when plotting two curves and their intersection.",
            },
            "chat_target": {
                "type": "STRING",
                "description": "Optional chat/chat_id target for the class share. Defaults to the configured classroom group.",
            },
            "reveal_all": {
                "type": "STRING",
                "description": "When true for next_step, flush the whole queued derivation at once.",
            },
        },
        "required": ["action"],
    },
}
# Windows Virtual Key Codes
VK_ESCAPE = 0x1B
VK_SPACE = 0x20
VK_PRIOR = 0x21   # Page Up
VK_NEXT = 0x22    # Page Down
VK_END = 0x23     # End
VK_HOME = 0x24    # Home
VK_LEFT = 0x25    # Left Arrow
VK_UP = 0x26      # Up Arrow
VK_RIGHT = 0x27   # Right Arrow
VK_DOWN = 0x28    # Down Arrow
VK_F5 = 0x74      # F5
VK_SHIFT = 0x10   # Shift
VK_CONTROL = 0x11 # Ctrl
VK_MENU = 0x12    # Alt
VK_DELETE = 0x2E  # Delete
VK_F4 = 0x73      # F4
VK_A = 0x41       # 'A'
VK_B = 0x42       # 'B'
VK_E = 0x45       # 'E'
VK_L = 0x4C       # 'L'
VK_M = 0x4D       # 'M' (New page in Note 3)
VK_N = 0x4E       # 'N' (New page)
VK_P = 0x50       # 'P' (Pen)
VK_S = 0x53       # 'S' (Save)
VK_V = 0x56       # 'V' (Paste in Note 3)
VK_W = 0x57       # 'W'
BASE_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
WHITEBOARD_NOTES_DIR = BASE_DIR / "memory" / "whiteboard_notes"
WHITEBOARD_NOTES_DIR.mkdir(parents=True, exist_ok=True)
# ═══════════════════════════════════════════════════════════════════════════════
# WINDOWS HELPERS & WHITEBOARD CONTROLS
# ═══════════════════════════════════════════════════════════════════════════════

def _clean_stale_note_locks() -> None:
    """Removes stale recovery flags from Note 3 to prevent startup crashes."""
    try:
        appdata = os.environ.get("APPDATA", "")
        if not appdata:
            return
        note_appdata = Path(appdata) / "Note"
        if note_appdata.exists():
            for filename in ("~Recovering", "last"):
                p = note_appdata / filename
                if p.exists():
                    try:
                        p.unlink()
                    except Exception:
                        pass
    except Exception:
        pass

def _focus_presentation_window() -> bool:
    """Attempt to bring any active Note 3, smart board, presentation window to foreground."""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        target_hwnds = []
        def enum_cb(hwnd, lparam):
            if user32.IsWindowVisible(hwnd):
                length = user32.GetWindowTextLengthW(hwnd)
                buff = ctypes.create_unicode_buffer(length + 1)
                user32.GetWindowTextW(hwnd, buff, length + 1)
                title = buff.value.lower()
                pid = ctypes.c_ulong()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                # Check title keywords
                for keyword in ("note", "easinote", "easirunner", "powerpoint", "slide show", "slides", "acrobat", "foxit", "pdf", "whiteboard", "paint"):
                    if keyword in title:
                        target_hwnds.append((hwnd, buff.value))
                        return True
            return True
        WNDENUMPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        user32.EnumWindows(WNDENUMPROC(enum_cb), 0)
        if target_hwnds:
            hwnd = target_hwnds[0][0]
            user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            user32.SetForegroundWindow(hwnd)
            time.sleep(0.08)
            return True
    except Exception:
        pass
    return False

def _press_key(vk: int, repeat: int = 1, delay: float = 0.05) -> None:
    """Simulate single key press with optional repetition."""
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    for _ in range(repeat):
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(delay)
        user32.keybd_event(vk, 0, 0x0002, 0)  # KEYEVENTF_KEYUP
        time.sleep(0.05)

def _hotkey(*vks: int) -> None:
    """Simulate key combination press (e.g. Ctrl + P)."""
    if sys.platform != "win32":
        return
    user32 = ctypes.windll.user32
    for vk in vks:
        user32.keybd_event(vk, 0, 0, 0)
        time.sleep(0.02)
    for vk in reversed(vks):
        user32.keybd_event(vk, 0, 0x0002, 0)
        time.sleep(0.02)

def _safe_open_file(filepath: Path | str) -> bool:
    """Safely open any file, document, or presentation without crashing or raising Errno 22."""
    try:
        p = Path(filepath).expanduser().resolve()
        if not p.exists():
            return False
        if sys.platform != "win32":
            subprocess.Popen(["xdg-open", str(p)])
            return True
        # 1. Explorer launcher (safest on Windows, never throws Errno 22)
        try:
            subprocess.Popen(
                ["explorer.exe", str(p)],
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            return True
        except Exception:
            pass
        # 2. os.startfile with strict error shield
        try:
            os.startfile(str(p))
            return True
        except Exception:
            pass
        # 3. cmd /c start fallback
        try:
            subprocess.Popen(
                f'cmd /c start "" "{p}"',
                shell=True,
                creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0,
            )
            return True
        except Exception:
            pass
    except Exception as e:
        print(f"[smart_board] _safe_open_file failed: {e}")
    return False

def _launch_whiteboard() -> tuple[bool, str]:
    """Launch Note 3 / EasiNote smart board, or fallback to MS Whiteboard / MS Paint."""
    _clean_stale_note_locks()
    # 1. Primary: Launch Note 3 / EasiNote Interactive Whiteboard
    note_candidates = [
        Path(r"C:\Users\Public\Desktop\Note.lnk"),
        Path(r"C:\ProgramData\Microsoft\Windows\Start Menu\Programs\Note\Note.lnk"),
        Path(r"C:\Program Files (x86)\ShiRui\Note\Main\EasiRunner.exe"),
        Path(r"C:\Program Files (x86)\ShiRui\Note\Main\Note.exe"),
    ]
    for nc in note_candidates:
        if nc.exists():
            try:
                if nc.suffix.lower() == ".lnk":
                    os.startfile(str(nc))
                else:
                    subprocess.Popen([str(nc)], cwd=str(nc.parent))
                time.sleep(1.5)
                _focus_presentation_window()
                return True, "Note 3 Interactive Smart Board"
            except Exception as e:
                print(f"[smart_board] Note 3 launch failed: {e}")
    try:
        # 2. Secondary: Microsoft Whiteboard URI
        os.startfile("ms-whiteboard:")
        return True, "Microsoft Whiteboard"
    except Exception:
        pass
    try:
        # 3. Tertiary: MS Paint digital canvas
        subprocess.Popen(["mspaint.exe"])
        return True, "Digital Canvas"
    except Exception:
        pass
    return False, ""

def _copy_image_to_clipboard(img: Image.Image) -> bool:
    """Put PIL image into Windows clipboard in CF_DIB format for instant pasting."""
    if sys.platform != "win32":
        return False
    try:
        if _HAS_WIN32CLIPBOARD:
            output = io.BytesIO()
            img.convert("RGB").save(output, "BMP")
            data = output.getvalue()[14:]  # Remove 14-byte BMP header to obtain DIB
            output.close()
            win32clipboard.OpenClipboard()
            try:
                win32clipboard.EmptyClipboard()
                win32clipboard.SetClipboardData(win32clipboard.CF_DIB, data)
                return True
            finally:
                win32clipboard.CloseClipboard()
    except Exception as e:
        print(f"[smart_board] win32clipboard failed: {e}")
    # Fallback via temporary file + PowerShell clipboard
    try:
        temp_path = WHITEBOARD_NOTES_DIR / "_temp_clipboard.bmp"
        img.convert("RGB").save(temp_path, "BMP")
        ps_cmd = f"Add-Type -AssemblyName System.Windows.Forms; [System.Windows.Forms.Clipboard]::SetImage([System.Drawing.Image]::FromFile('{temp_path}'))"
        subprocess.run(["powershell", "-NoProfile", "-Command", ps_cmd], check=False, creationflags=subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0)
        return True
    except Exception as e2:
        print(f"[smart_board] PowerShell clipboard fallback failed: {e2}")
        return False
# ═══════════════════════════════════════════════════════════════════════════════
# HIGH-SPEED OFFLINE CURRICULUM BANK & DYNAMIC NOTE GENERATOR
# ═══════════════════════════════════════════════════════════════════════════════
OFFLINE_NOTE_BANK: Dict[str, Dict[str, Any]] = {
    "quadratic": {
        "title": "QUADRATIC EQUATIONS (NCERT CH 4)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- A Quadratic Equation has degree 2: the highest power of the variable x is 2.",
            "- Geometrically, it forms a Parabola; its real solutions are the x-intercepts where y = 0."
        ],
        "formulas": [
            "Standard Form:       ax² + bx + c = 0    (where a != 0, and a, b, c are Real Numbers)",
            "Discriminant:          D = b² - 4ac",
            "Quadratic / Sridharacharya Formula:  x = (-b +- sqrt(D)) / 2a",
            "Nature of Roots:   D > 0 (2 Real Distinct)  |  D = 0 (2 Real Equal)  |  D < 0 (No Real Roots)"
        ],
        "steps": [
            "Step 1: Rearrange the equation into standard form: ax² + bx + c = 0.",
            "Step 2: Calculate Discriminant D = b² - 4ac to check if real roots exist (D >= 0).",
            "Step 3: Factorisation: find numbers p, q such that p + q = b and p * q = a * c.",
            "Step 4: Group terms: (px + r)(qx + s) = 0, giving two roots x = -r/p and x = -s/q."
        ],
        "traps": [
            "- Trap 1: Forgetting a != 0. If the x² term vanishes, it becomes linear, not quadratic!",
            "- Trap 2: Sign error in -b when b is negative! E.g. if b = -5, then -b = -(-5) = +5.",
            "- Trap 3: Dividing both sides by x drops the root x = 0! Always factorise instead."
        ]
    },
    "ap": {
        "title": "ARITHMETIC PROGRESSIONS - AP (NCERT CH 5)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- An AP is a sequence of numbers where each term is obtained by adding a fixed number d to the preceding term.",
            "- The fixed constant d is called the Common Difference: d = a_(k+1) - a_k (can be positive, negative, or zero)."
        ],
        "formulas": [
            "General Form:         a, a + d, a + 2d, a + 3d, ...",
            "n-th Term Formula:   a_n = a + (n - 1)d       (where a = first term, d = common diff)",
            "Sum of First n Terms: S_n = n/2 [2a + (n - 1)d] = n/2 [a + l]   (where l = last term)",
            "Arithmetic Mean:      If a, b, c are in AP, then b = (a + c) / 2"
        ],
        "steps": [
            "Step 1: Identify the first term 'a' and calculate common difference 'd = a_2 - a_1'.",
            "Step 2: For checking if an AP exists: verify that a_2 - a_1 == a_3 - a_2 == d.",
            "Step 3: To find n-th term from end: use L - (n - 1)d, where L is the last term.",
            "Step 4: To find number of terms 'n': set a_n = last term and solve for n (n must be a positive integer)."
        ],
        "traps": [
            "- Trap 1: Taking n as a fraction or negative number. Number of terms 'n' is ALWAYS in Natural Numbers (N).",
            "- Trap 2: Forgetting brackets when d is negative! E.g. a + (n - 1)(-3) is NOT a + n - 1 - 3.",
            "- Trap 3: Confusing a_n (the value of the term) with n (the position/rank of the term)."
        ]
    },
    "triangle": {
        "title": "TRIANGLES & BPT THEOREM (NCERT CH 6)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- Two figures having the same shape but not necessarily the same size are Similar (~).",
            "- In Similar Triangles: (i) Corresponding angles are equal, (ii) Corresponding sides are in the same ratio."
        ],
        "formulas": [
            "Basic Proportionality Theorem (BPT / Thales): If DE || BC, then AD / DB = AE / EC",
            "Corollary to BPT:                             AD / AB = AE / AC   and   DB / AB = EC / AC",
            "Converse of BPT:   If AD / DB = AE / EC, then the line DE is parallel to side BC (DE || BC)",
            "Similarity Criteria: AAA (or AA) Criterion  |  SAS Criterion  |  SSS Criterion"
        ],
        "steps": [
            "Step 1: In proofs, write Given, To Prove, Construction, and Proof clearly for CBSE marking scheme.",
            "Step 2: Draw altitude DM perpendicular to AC and EN perpendicular to AB.",
            "Step 3: Ratio of areas: Area(ADE)/Area(BDE) = (1/2*AD*EN)/(1/2*DB*EN) = AD/DB.",
            "Step 4: Since triangles on the same base between same parallels have equal area: Area(BDE) = Area(CDE)."
        ],
        "traps": [
            "- Trap 1: Writing Congruence symbol instead of Similarity (~) symbol in CBSE board exam.",
            "- Trap 2: Incorrect vertex correspondence! If Triangle ABC ~ Triangle DEF, then AB/DE = BC/EF = AC/DF.",
            "- Trap 3: Forgetting to mention the specific similarity criterion (e.g., 'By AA Similarity')."
        ]
    },
    "trigonometry": {
        "title": "TRIGONOMETRY & IDENTITIES (NCERT CH 8)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- Trigonometry studies the relationship between lengths of sides and angles in a Right-Angled Triangle.",
            "- Mnemonic: PBP / HHB (Pandit Badri Prasad / Har Har Bole) -> sin = P/H, cos = B/H, tan = P/B."
        ],
        "formulas": [
            "Ratios:   sin θ = P/H,  cos θ = B/H,  tan θ = P/B,  cosec θ = 1/sin θ,  sec θ = 1/cos θ,  cot θ = 1/tan θ",
            "Identity 1:   sin² θ + cos² θ = 1            => sin² θ = 1 - cos² θ",
            "Identity 2:   1 + tan² θ = sec² θ            => sec² θ - tan² θ = 1",
            "Identity 3:   1 + cot² θ = cosec² θ          => cosec² θ - cot² θ = 1",
            "Key Values:   sin 30° = 1/2, sin 45° = 1/√2, sin 60° = √3/2, tan 45° = 1, tan 60° = √3"
        ],
        "steps": [
            "Step 1: Always identify the reference angle θ: the side opposite to θ is Perpendicular (P).",
            "Step 2: The side adjacent to θ (between θ and 90°) is Base (B); hypotenuse is opposite 90°.",
            "Step 3: For proving identities: convert unfamiliar terms (tan, sec, cot, cosec) into sin θ and cos θ.",
            "Step 4: Take common terms or LCM of denominators and apply the fundamental Pythagorean identities."
        ],
        "traps": [
            "- Trap 1: Writing (sin θ)² as sin θ². The correct notation is sin² θ.",
            "- Trap 2: Mixing up Perpendicular and Base when reference angle changes from Angle A to Angle C.",
            "- Trap 3: Assuming sin(A + B) = sin A + sin B. This is strictly FALSE in mathematics!"
        ]
    },
    "circle": {
        "title": "CIRCLES & TANGENTS (NCERT CH 10)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- A Tangent is a line that touches the circle at exactly ONE point (the Point of Contact).",
            "- A Secant is a line that intersects the circle at TWO distinct points."
        ],
        "formulas": [
            "Theorem 10.1: The tangent at any point of a circle is perpendicular to radius: OP is perp to AB",
            "Theorem 10.2: The lengths of tangents drawn from an external point to a circle are EQUAL: PA = PB",
            "Right Triangle Property: If OP is joined to center O, then Triangle OPA ~= Triangle OPB (RHS Congruence)",
            "Angle Property: The angle between two tangents is supplementary to the angle subtended at center"
        ],
        "steps": [
            "Step 1: Mark external point P, points of contact A and B, and circle center O.",
            "Step 2: Join OA, OB, and OP. Recall that Angle OAP = Angle OBP = 90° by Theorem 10.1.",
            "Step 3: In right triangles OAP and OBP: OA = OB (radii), OP = OP (common), Angle OAP = Angle OBP = 90°.",
            "Step 4: Therefore Triangle OPA ~= Triangle OPB (RHS), which implies PA = PB (CPCT). Hence proved!"
        ],
        "traps": [
            "- Trap 1: Claiming a circle can have infinite tangents from an external point. (Exactly 2 tangents).",
            "- Trap 2: Forgetting that a tangent can NEVER enter the interior of the circle.",
            "- Trap 3: Forgetting the 90° angle at point of contact when applying Pythagoras theorem (OP² = OA² + AP²)."
        ]
    },
    "real_numbers": {
        "title": "REAL NUMBERS & HCF / LCM (NCERT CH 1)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- Fundamental Theorem of Arithmetic: Every composite number can be factored uniquely as a product of primes.",
            "- Rational Numbers have terminating or non-terminating repeating decimals; Irrationals never terminate or repeat."
        ],
        "formulas": [
            "Product Rule for 2 Numbers:   HCF(a, b) * LCM(a, b) = a * b",
            "HCF Calculation:              Product of smallest powers of each common prime factor",
            "LCM Calculation:              Product of greatest powers of all prime factors involved",
            "Proof of Irrationality:       Assume rational (p/q with coprime p, q) and derive contradiction"
        ],
        "steps": [
            "Step 1: Express both numbers as prime factorisations using factor tree method.",
            "Step 2: For HCF: pick common prime factors with their least powers and multiply.",
            "Step 3: For LCM: pick all distinct prime factors with their highest powers and multiply.",
            "Step 4: Verify that HCF * LCM == a * b to confirm your arithmetic answer."
        ],
        "traps": [
            "- Trap 1: Applying HCF(a, b, c) * LCM(a, b, c) = a * b * c. (Only valid for TWO numbers!).",
            "- Trap 2: Forgetting to state that p and q are COPRIME integers in the root 2 / root 5 proof.",
            "- Trap 3: Dividing prime factors incorrectly. Check prime factors strictly: 2, 3, 5, 7, 11, 13..."
        ]
    },
    "coordinate_geometry": {
        "title": "COORDINATE GEOMETRY (NCERT CH 7)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- Connects Algebra and Geometry using the Cartesian coordinate plane.",
            "- Every point is represented by an ordered pair (x, y): x is Abscissa, y is Ordinate."
        ],
        "formulas": [
            "Distance Formula:    d = sqrt((x_2 - x_1)² + (y_2 - y_1)²)",
            "Distance from Origin: d = sqrt(x² + y²)",
            "Section Formula (Internal):  P(x, y) = ((m*x_2 + n*x_1)/(m + n),  (m*y_2 + n*y_1)/(m + n))",
            "Midpoint Formula:    M(x, y) = ((x_1 + x_2)/2,  (y_1 + y_2)/2)",
            "Centroid of Triangle: G(x, y) = ((x_1 + x_2 + x_3)/3,  (y_1 + y_2 + y_3)/3)"
        ],
        "steps": [
            "Step 1: Label points (x_1, y_1) and (x_2, y_2) with signs clearly before substituting.",
            "Step 2: For ratio questions: always assume the dividing ratio to be k : 1 instead of m : n.",
            "Step 3: If point lies on x-axis, its coordinates are (x, 0); if on y-axis, its coordinates are (0, y).",
            "Step 4: Collinear Points check: Distance AB + BC == AC, or area of triangle formed is 0."
        ],
        "traps": [
            "- Trap 1: Sign error when subtracting negative coordinates! E.g. (x_2 - (-3))² = (x_2 + 3)².",
            "- Trap 2: Reversing m and n in section formula: m multiplies with (x_2, y_2) and n with (x_1, y_1).",
            "- Trap 3: Forgetting to put units ('units') at the end of distance calculations."
        ]
    },
    "statistics": {
        "title": "STATISTICS - MEAN, MEDIAN, MODE (NCERT CH 13)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- Measures of Central Tendency give a single representative value for a grouped dataset.",
            "- Empirical Relationship: 3 * Median = Mode + 2 * Mean."
        ],
        "formulas": [
            "Direct Mean:         Mean (x̄) = Σ(f_i * x_i) / Σ(f_i)      (where x_i = (upper + lower)/2)",
            "Assumed Mean:        Mean (x̄) = a + [Σ(f_i * d_i) / Σ(f_i)]    (where d_i = x_i - a)",
            "Mode Formula:        Mode = L + [(f_1 - f_0) / (2*f_1 - f_0 - f_2)] * h",
            "Median Formula:      Median = L + [((N/2 - cf) / f)] * h     (where N = Σf_i)"
        ],
        "steps": [
            "Step 1: For Mode: modal class is the interval with highest frequency f_1. f_0 is previous, f_2 is next.",
            "Step 2: For Median: calculate cumulative frequency (cf), find N/2, and locate median class.",
            "Step 3: Note carefully: cf in median formula is the cumulative frequency of the PRECEDING class.",
            "Step 4: Multiply by class width 'h' and add lower boundary 'L'."
        ],
        "traps": [
            "- Trap 1: Using cf of the median class instead of the PRECEDING class! (Most common CBSE error).",
            "- Trap 2: Discontinuous class intervals (e.g. 1-10, 11-20). Must convert to continuous (0.5-10.5).",
            "- Trap 3: Mixing up 2*Mean and 3*Median in empirical formula. Mnemonic: 3M = Mode + 2Mean."
        ]
    },
    "light": {
        "title": "LIGHT - REFLECTION & REFRACTION (CLASS 10 SCIENCE)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- Light travels in straight lines in a homogeneous medium.",
            "- Reflection: Angle of incidence = Angle of reflection (∠i = ∠r).",
            "- Refraction: Bending of light when traveling between media of different optical densities."
        ],
        "formulas": [
            "Mirror Formula:      1/f = 1/v + 1/u      (Sign convention: u is ALWAYS negative)",
            "Lens Formula:        1/f = 1/v - 1/u",
            "Magnification:       m = -v/u = h_i / h_o (Mirrors)  |  m = +v/u = h_i / h_o (Lenses)",
            "Snell's Law:         n = sin(i) / sin(r) = c / v",
            "Power of Lens:       P = 1 / f (in metres)   [Unit: Dioptre (D)]"
        ],
        "steps": [
            "Step 1: Draw principal axis, pole/optical center, focus F, and center of curvature C.",
            "Step 2: Apply Cartesian sign convention: object on left (u < 0), real image inverted (m < 0).",
            "Step 3: Concave mirror has real focus (f < 0); Convex mirror has virtual focus (f > 0).",
            "Step 4: Convex lens is converging (f > 0); Concave lens is diverging (f < 0)."
        ],
        "traps": [
            "- Trap 1: Forgetting minus sign in mirror magnification formula (m = -v/u).",
            "- Trap 2: Calculating Power of lens with focal length in centimetres instead of METRES.",
            "- Trap 3: Forgetting that u is ALWAYS negative according to standard Cartesian sign convention."
        ]
    },
    "electricity": {
        "title": "ELECTRICITY & OHM'S LAW (CLASS 10 SCIENCE)",
        "badge": "CLASSROOM SMART BOARD  |  NOTE 3",
        "intuition": [
            "- Electric current (I) is the rate of flow of electric charges: I = Q / t.",
            "- Potential difference (V) is the work done per unit charge: V = W / Q."
        ],
        "formulas": [
            "Ohm's Law:           V = I * R            (At constant temperature, V ∝ I)",
            "Resistivity Formula: R = ρ * (L / A)       (ρ = Resistivity in Ohm-metre)",
            "Resistors in Series: R_eq = R_1 + R_2 + R_3",
            "Resistors in Parallel: 1/R_eq = 1/R_1 + 1/R_2 + 1/R_3",
            "Joule's Heating Law: H = I² * R * t = V * I * t = (V² / R) * t",
            "Electric Power:      P = V * I = I² * R = V² / R   [Unit: Watt (W)]"
        ],
        "steps": [
            "Step 1: In series circuit: CURRENT remains constant across all resistors; potential divides.",
            "Step 2: In parallel circuit: POTENTIAL remains constant across branches; current divides.",
            "Step 3: When wire is stretched to double length: Area halves, so resistance becomes 4 times!",
            "Step 4: Domestic wiring is strictly in parallel so each appliance gets full 220V voltage."
        ],
        "traps": [
            "- Trap 1: Saying resistivity ρ changes when wire length changes. Resistivity is MATERIAL-SPECIFIC!",
            "- Trap 2: Adding parallel resistances directly instead of inverting reciprocals (1/R_eq).",
            "- Trap 3: Confusing Power (Watts) with Commercial Energy (Kilowatt-hour / kWh = 3.6 x 10^6 J)."
        ]
    }
}

def _match_curriculum_topic(query: str) -> Optional[Dict[str, Any]]:
    """Match student query to rich offline curriculum bank."""
    q = query.lower().strip()
    # Check direct keys
    for k, data in OFFLINE_NOTE_BANK.items():
        if k in q:
            return data
    # Check chapter numbers and synonyms
    if any(k in q for k in (
        "quadratic", "dwighat", "dighat", "roots", "discriminant",
        "sridharacharya", "sridhar", "shridharacharya", "shreedharacharya",
        "ch 4", "chapter 4",
    )):
        return OFFLINE_NOTE_BANK["quadratic"]
    if any(k in q for k in ("ap", "arithmetic progression", "samantar", "shreni", "ch 5", "chapter 5")):
        return OFFLINE_NOTE_BANK["ap"]
    if any(k in q for k in ("triangle", "triangles", "bpt", "thales", "similarity", "ch 6", "chapter 6")):
        return OFFLINE_NOTE_BANK["triangle"]
    if any(k in q for k in ("trigo", "trigonometry", "sin", "cos", "tan", "identities", "ch 8", "chapter 8")):
        return OFFLINE_NOTE_BANK["trigonometry"]
    if any(k in q for k in ("circle", "circles", "tangent", "tangents", "sparsh", "ch 10", "chapter 10")):
        return OFFLINE_NOTE_BANK["circle"]
    if any(k in q for k in ("real number", "real numbers", "hcf", "lcm", "euclid", "ch 1", "chapter 1")):
        return OFFLINE_NOTE_BANK["real_numbers"]
    if any(k in q for k in ("coordinate", "distance formula", "section formula", "ch 7", "chapter 7")):
        return OFFLINE_NOTE_BANK["coordinate_geometry"]
    if any(k in q for k in ("stat", "statistics", "mean", "median", "mode", "ch 13", "chapter 13")):
        return OFFLINE_NOTE_BANK["statistics"]
    if any(k in q for k in ("light", "reflection", "refraction", "mirror", "lens", "optics")):
        return OFFLINE_NOTE_BANK["light"]
    if any(k in q for k in ("electricity", "electric", "ohm", "ohms", "resistance", "current")):
        return OFFLINE_NOTE_BANK["electricity"]
    return None

def _get_font(name: str, size: int, bold: bool = False) -> ImageFont.ImageFont:
    """Load native Windows handwriting or system font with clean fallbacks."""
    candidates = [
        rf"C:\Windows\Fonts\{name}",
        r"C:\Windows\Fonts\Inkfree.ttf",
        r"C:\Windows\Fonts\segoeprb.ttf" if bold else r"C:\Windows\Fonts\segoepr.ttf",
        r"C:\Windows\Fonts\comicbd.ttf" if bold else r"C:\Windows\Fonts\comic.ttf",
        r"C:\Windows\Fonts\arialbd.ttf" if bold else r"C:\Windows\Fonts\arial.ttf",
    ]
    for c in candidates:
        if os.path.exists(c):
            try:
                return ImageFont.truetype(c, size)
            except Exception:
                pass
    return ImageFont.load_default()

def _wrap_text_lines(text: str, font: ImageFont.ImageFont, max_width: int, draw: ImageDraw.ImageDraw) -> List[str]:
    """Wrap long text lines cleanly within a maximum pixel width."""
    words = text.split()
    if not words:
        return []
    lines = []
    curr: List[str] = []
    for w in words:
        test = " ".join(curr + [w])
        bbox = draw.textbbox((0, 0), test, font=font)
        if (bbox[2] - bbox[0]) <= max_width:
            curr.append(w)
        else:
            if curr:
                lines.append(" ".join(curr))
                curr = [w]
            else:
                lines.append(w)
                curr = []
    if curr:
        lines.append(" ".join(curr))
    return lines

def _render_handwritten_chalkboard(topic_title: str, note_data: Dict[str, Any]) -> Image.Image:
    """Render a realistic, ultra-high-resolution chalkboard note card for Note 3."""
    width, height = 1600, 1000
    img = Image.new("RGB", (width, height), color=(18, 32, 24))
    draw = ImageDraw.Draw(img)
    # Chalkboard double border
    draw.rectangle([20, 20, width - 20, height - 20], outline=(60, 90, 70), width=3)
    draw.rectangle([28, 28, width - 28, height - 28], outline=(40, 62, 48), width=1)
    font_badge = _get_font("segoeprb.ttf", 16, bold=True)
    font_title = _get_font("segoeprb.ttf", 40, bold=True)
    font_sec = _get_font("segoeprb.ttf", 22, bold=True)
    font_body = _get_font("Inkfree.ttf", 25)
    font_formula = _get_font("segoeprb.ttf", 27, bold=True)
    font_small = _get_font("Inkfree.ttf", 19)
    # Top Bar Header Badge
    badge_text = note_data.get("badge", "CLASSROOM SMART BOARD  |  NOTE 3")
    draw.rounded_rectangle([50, 40, 420, 68], radius=6, fill=(30, 52, 40), outline=(75, 115, 90), width=1)
    draw.text((65, 44), badge_text, font=font_badge, fill=(160, 200, 180))
    # Topic Title
    clean_title = f"TOPIC: {topic_title.upper()}"
    draw.text((50, 80), clean_title, font=font_title, fill=(255, 224, 102))
    draw.line([(50, 138), (width - 50, 138)], fill=(65, 100, 78), width=2)
    cursor_y = 155
    # Section 1: Core Intuition
    draw.rounded_rectangle([50, cursor_y, 240, cursor_y + 28], radius=4, fill=(35, 60, 80))
    draw.text((60, cursor_y + 3), "1. CORE INTUITION", font=font_badge, fill=(147, 197, 253))
    cursor_y += 38
    for line in note_data.get("intuition", []):
        wrapped = _wrap_text_lines(line, font_body, width - 120, draw)
        for w_line in wrapped:
            draw.text((70, cursor_y), w_line, font=font_body, fill=(241, 245, 249))
            cursor_y += 32
    cursor_y += 12
    # Section 2: Master Formulas & Standard Forms Box
    box_start_y = cursor_y
    raw_formulas = note_data.get("formulas", [])
    wrapped_formulas: List[Tuple[int, str]] = []
    for idx, f in enumerate(raw_formulas):
        for w_line in _wrap_text_lines(str(f), font_formula, width - 170, draw):
            wrapped_formulas.append((idx, w_line))
    box_height = 48 + (max(1, len(wrapped_formulas)) * 38) + 16
    draw.rectangle([50, box_start_y, width - 50, box_start_y + box_height], fill=(24, 42, 32), outline=(253, 224, 71), width=2)
    draw.rounded_rectangle([65, box_start_y + 10, 360, box_start_y + 34], radius=4, fill=(70, 60, 20))
    draw.text((75, box_start_y + 12), "2. MASTER FORMULAS & FORMS", font=font_badge, fill=(253, 224, 71))
    f_y = box_start_y + 44
    for idx, f in wrapped_formulas:
        color = (255, 224, 102) if idx == 0 else ((125, 211, 252) if idx == 1 else (255, 255, 255))
        draw.text((80, f_y), f, font=font_formula, fill=color)
        f_y += 38
    cursor_y = box_start_y + box_height + 18
    # Section 3: Step-by-Step Solving Algorithm
    draw.rounded_rectangle([50, cursor_y, 340, cursor_y + 28], radius=4, fill=(25, 60, 40))
    draw.text((60, cursor_y + 3), "3. STEP-BY-STEP ALGORITHM", font=font_badge, fill=(134, 239, 172))
    cursor_y += 38
    for line in note_data.get("steps", []):
        wrapped = _wrap_text_lines(line, font_body, width - 120, draw)
        for w_line in wrapped:
            draw.text((70, cursor_y), w_line, font=font_body, fill=(241, 245, 249))
            cursor_y += 30
    cursor_y += 12
    # Section 4: CBSE Board Traps & Tips
    draw.rounded_rectangle([50, cursor_y, 320, cursor_y + 28], radius=4, fill=(70, 30, 30))
    draw.text((60, cursor_y + 3), "4. CBSE BOARD EXAM TRAPS", font=font_badge, fill=(252, 165, 165))
    cursor_y += 36
    for line in note_data.get("traps", []):
        wrapped = _wrap_text_lines(line, font_body, width - 120, draw)
        for w_line in wrapped:
            draw.text((70, cursor_y), w_line, font=font_body, fill=(254, 202, 202))
            cursor_y += 29
    # Watermark Footer
    draw.text((50, height - 55), "Handwritten Notes generated by Veridic 1.0  |  Note 3 Smart Board  |  Clipboard: Ready to Paste (Ctrl+V)", font=font_small, fill=(110, 140, 120))
    return img

def _synthesize_custom_notes(topic: str, content: str = "") -> Dict[str, Any]:
    """Generates accurate structured note data via Gemini REST or returns an honest offline notice."""
    raw_lines = [ln.strip() for ln in (content or "").split("\n") if ln.strip()]
    try:
        from core import gemini
        prompt = (
            f"Generate accurate, concise, high-yield classroom chalkboard notes for the topic: '{topic}'.\n"
            f"Optional teacher/user notes to include accurately: {content}\n"
            "Do NOT use emojis or unsupported symbols. Use plain math notation like ax^2 + bx + c = 0, sqrt(b^2 - 4ac), +/-.\n"
            "Return STRICT JSON with keys:\n"
            "  title: string\n"
            "  intuition: list of 2-3 accurate concept strings\n"
            "  formulas: list of 2-4 exact, verified formulas or definitions\n"
            "  steps: list of 3-4 accurate step-by-step points or a worked example\n"
            "  traps: list of 2-3 common exam mistakes"
        )
        resp = gemini.as_json(prompt, tier=gemini.FAST, timeout_ms=15000)
        if isinstance(resp, dict) and (resp.get("formulas") or resp.get("intuition")):
            def _as_list(val: Any) -> List[str]:
                if isinstance(val, list):
                    return [str(x).strip() for x in val if str(x).strip()]
                if isinstance(val, str) and val.strip():
                    return [val.strip()]
                return []
            return {
                "title": str(resp.get("title") or topic.upper()).strip().upper(),
                "badge": "VERIDIC SMART BOARD  |  CLASSROOM NOTES",
                "intuition": _as_list(resp.get("intuition")),
                "formulas": _as_list(resp.get("formulas")),
                "steps": _as_list(resp.get("steps")),
                "traps": _as_list(resp.get("traps")),
            }
    except Exception as e:
        print(f"[smart_board] Gemini custom notes unavailable: {e}")
    # Never fabricate placeholder formulas like "Parameter A" or "SI units"
    if raw_lines:
        return {
            "title": topic.upper(),
            "badge": "VERIDIC SMART BOARD  |  TEACHER NOTES",
            "intuition": raw_lines[:3],
            "formulas": [],
            "steps": raw_lines[3:8],
            "traps": [],
        }
    return {
        "title": topic.upper(),
        "badge": "VERIDIC SMART BOARD  |  OFFLINE",
        "offline": True,
        "intuition": [
            f"- Live AI note generation is currently unavailable for '{topic}'.",
            "- No verified offline curriculum note was found for this topic."
        ],
        "formulas": [],
        "steps": [
            "Try again once Gemini connectivity is restored, or dictate the points you want written on the board."
        ],
        "traps": [],
    }

def _format_notes_for_board(note_data: Dict[str, Any]) -> str:
    """Flatten structured chalkboard note JSON into clean handwritten lines for SmartBlackboard."""
    blocks: List[str] = []
    if note_data.get("intuition"):
        blocks.append("Key Concepts:")
        blocks.extend(str(ln).strip() for ln in note_data["intuition"] if str(ln).strip())
    if note_data.get("formulas"):
        blocks.append("")
        blocks.append("Formulas:")
        blocks.extend(str(ln).strip() for ln in note_data["formulas"] if str(ln).strip())
    if note_data.get("steps"):
        blocks.append("")
        blocks.append("Steps / Example:")
        blocks.extend(str(ln).strip() for ln in note_data["steps"] if str(ln).strip())
    if note_data.get("traps"):
        blocks.append("")
        blocks.append("Common Mistakes:")
        blocks.extend(str(ln).strip() for ln in note_data["traps"] if str(ln).strip())
    return "\n".join(blocks).strip()
_H_EX = re.compile(r"^y\s*=\s*(.+)$", re.I)

def _parse_equation(expr: str) -> dict[str, Any] | None:
    """Turn 'y = x^2 - 4x + 3' into a callable f(x) over a small numeric grid.
    Returns ``{"expr": cleaned_lhs, "f": callable, "raw": original_string}`` or ``None``.
    """
    s = str(expr or "").strip()
    if not s:
        return None
    m = _H_EX.match(s) or re.match(r"^f\s*\(\s*x\s*\)\s*=\s*(.+)$", s, re.I)
    if not m:
        return None
    body = m.group(1).strip()
    try:
        src = body
        src = src.replace("^", "**")
        src = re.sub(r"(?<!\w)E([+-]?\d+)", r"*10**\1", src)
        code = compile(src, "<eq>", "eval")
        def _f(x: float) -> float:
            try:
                return float(eval(code, {"__builtins__": {}}, {"x": x, "math": math}))
            except Exception:
                return float("nan")
        return {"expr": body, "f": _f, "raw": s}
    except Exception:
        return None

def _plot_equation(spec: dict[str, Any]) -> dict[str, Any] | None:
    """Build a chalk vector diagram spec for one equation like y = x^2 - 4x + 3.
    Computes numeric roots, vertex, and, when a second curve is present, its intersection.
    The result is a diagram a teacher would draw by hand over a 1600x900 chalkboard.
    """
    expr = _parse_equation(spec.get("equation") or "")
    if not expr:
        return None
    second = _parse_equation(spec.get("second_equation") or "")
    W, H = 1600.0, 900.0
    # Reasonable viewport: x in [-12, 12] scaled to most of the board width,
    # y auto-scaled so the curve is visible and not clipped at the edges.
    x_lo, x_hi = -12.0, 12.0
    xs = [x_lo + (x_hi - x_lo) * i / 400.0 for i in range(401)]
    ys = [expr["f"](x) for x in xs]
    finite = [y for y in ys if math.isfinite(y)]
    if not finite:
        return None
    y_lo = min(finite)
    y_hi = max(finite)
    y_pad = max(2.0, (y_hi - y_lo) * 0.18)
    y_lo -= y_pad
    y_hi += y_pad
    if y_hi - y_lo < 1e-6:
        y_lo -= 3.0
        y_hi += 3.0
    # World -> board coordinate transform
    pad_x = 150.0
    pad_y = 120.0
    plot_w = W - 2 * pad_x
    plot_h = H - 2 * pad_y
    def _to_board(x: float, y: float) -> tuple[float, float]:
        bx = pad_x + (x - x_lo) / (x_hi - x_lo) * plot_w
        # board y grows downward; flip so y_hi sits near the top of the plot
        by = pad_y + (y_hi - y) / (y_hi - y_lo) * plot_h
        return bx, by
    shapes: list[dict[str, Any]] = []
    strokes: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    # Axes through the origin in world space, drawn in board space
    ox, oy = _to_board(0.0, 0.0)
    # x-axis (only within plot bounds so crossing is visible)
    xa0, xa1 = _to_board(x_lo, 0.0), _to_board(x_hi, 0.0)
    if xa0[1] <= H + 50 and xa1[1] <= H + 50 and xa0[1] >= -50 and xa1[1] >= -50:
        shapes.append({
            "kind": "line", "x1": xa0[0], "y1": xa0[1], "x2": xa1[0], "y2": xa1[1],
            "color": "chalk", "width": 3.0,
        })
    ya0, ya1 = _to_board(0.0, y_lo), _to_board(0.0, y_hi)
    if ya0[0] <= W + 50 and ya1[0] <= W + 50 and ya0[0] >= -50 and ya1[0] >= -50:
        shapes.append({
            "kind": "line", "x1": ya0[0], "y1": ya0[1], "x2": ya1[0], "y2": ya1[1],
            "color": "chalk", "width": 3.0,
        })
    # Axis tick labels (a few nice round numbers) so the scale reads like a real graph
    tick_xs: list[float] = []
    step = 1.0
    if x_hi - x_lo > 10:
        step = 2.0
    t = math.ceil(x_lo / step) * step
    while t <= x_hi + 1e-9:
        tick_xs.append(t)
        t += step
    tick_ys: list[float] = []
    y_step = 1.0
    y_range = y_hi - y_lo
    if y_range > 6:
        y_step = 2.0
    if y_range > 20:
        y_step = 5.0
    if y_range > 60:
        y_step = 10.0
    yt = math.ceil(y_lo / y_step) * y_step
    while yt <= y_hi + 1e-9:
        tick_ys.append(yt)
        yt += y_step
    for tx in tick_xs:
        if abs(tx) < 1e-6:
            continue
        bx, by = _to_board(tx, 0.0)
        if 0 <= by <= H:
            texts.append(_lbl((f"{tx:g}" if tx == int(tx) else f"{tx}"), bx, by + 14.0, 17, "chalk", 70.0))
    for ty in tick_ys:
        if abs(ty) < 1e-6:
            continue
        bx, by = _to_board(0.0, ty)
        if 0 <= bx <= W:
            texts.append(_lbl((f"{ty:g}" if ty == int(ty) else f"{ty}"), bx - 22.0, by, 17, "chalk", 70.0))
    texts.append(_lbl("x", _to_board(x_hi - 8.0, 0.0)[0], _to_board(x_hi - 8.0, 0.0)[1] + 22.0, 20, "chalk", 80.0))
    texts.append(_lbl("y", _to_board(0.0, y_hi - 6.0)[0] - 30.0, _to_board(0.0, y_hi - 6.0)[1], 20, "chalk", 80.0))
    def _curve_points(f: dict[str, Any]) -> list[list[float]]:
        pts: list[list[float]] = []
        for x in xs:
            y = f["f"](x)
            if not math.isfinite(y):
                pts.clear()
                continue
            if y < y_lo - 1 or y > y_hi + 1:
                pts.clear()
                continue
            bx, by = _to_board(x, y)
            if not pts:
                pts.append([bx, by])
            else:
                # break long visual jumps so the curve does not ink a diagonal across the board
                if abs(bx - pts[-1][0]) > 22.0 or abs(by - pts[-1][1]) > 22.0:
                    pts.append([bx, by])
                else:
                    pts[-1] = [bx, by]
        return pts
    curve = _curve_points(expr)
    if curve:
        strokes.append(_curve("", curve, "blue", 4.0))
    roots: list[float] = []
    vertex: dict[str, float] | None = None
    ax2, ax1, ax0 = 0.0, 0.0, 0.0
    m = re.match(r"^\s*([+-]?\d+(?:\.\d+)?)\s*\*?\s*x\^?2\s*([+-]\s*\d+(?:\.\d+)?)\s*\*?\s*x\s*([+-]\s*\d+(?:\.\d+)?)\s*$", expr["expr"], re.I)
    if m:
        def _num(t: str) -> float:
            return float(t.replace(" ", ""))
        ax2 = _num(m.group(1))
        ax1 = _num(m.group(2))
        ax0 = _num(m.group(3))
    else:
        # Fallback numeric quadratic read from the sampled curve itself
        try:
            y0, y1, y2 = expr["f"](-1.0), expr["f"](0.0), expr["f"](1.0)
            if all(math.isfinite(v) for v in (y0, y1, y2)):
                ax0 = y1
                ax1 = (y2 - y0) / 2.0
                ax2 = (y0 + y2 - 2.0 * y1) / 2.0
        except Exception:
            pass
    def _roots_of(a: float, b: float, c: float) -> list[float]:
        out: list[float] = []
        if abs(a) < 1e-9:
            if abs(b) > 1e-9:
                r = -c / b
                if x_lo - 1.0 <= r <= x_hi + 1.0:
                    out.append(r)
            return out
        d = b * b - 4.0 * a * c
        if d < -1e-6:
            return out
        sd = math.sqrt(max(0.0, d))
        r1 = (-b - sd) / (2.0 * a)
        r2 = (-b + sd) / (2.0 * a)
        for r in (r1, r2):
            if x_lo - 1.0 <= r <= x_hi + 1.0:
                out.append(r)
        return out
    if abs(ax2) > 1e-9:
        roots = _roots_of(ax2, ax1, ax0)
        xv = -ax1 / (2.0 * ax2)
        if x_lo - 1.0 <= xv <= x_hi + 1.0:
            vertex = {"x": xv, "y": expr["f"](xv)}
    else:
        roots = _roots_of(ax2, ax1, ax0)
    # Root markers (x-intercepts) drawn on the x-axis like a teacher stamping them
    for r in sorted(set(round(rr, 6) for rr in roots)):
        bx, by = _to_board(r, 0.0)
        shapes.append({"kind": "circle", "x": bx - 6.0, "y": by - 6.0, "w": 12.0, "h": 12.0, "color": "red", "width": 2.4})
        texts.append(_lbl(f"({r:g}, 0)", bx + 16.0, by - 10.0, 18, "red", 120.0))
    # Vertex marker + label
    if vertex and math.isfinite(vertex["y"]):
        bx, by = _to_board(vertex["x"], vertex["y"])
        shapes.append({"kind": "circle", "x": bx - 7.0, "y": by - 7.0, "w": 14.0, "h": 14.0, "color": "amber", "width": 2.6})
        lbl = f"V({vertex['x']:g}, {vertex['y']:g})"
        texts.append(_lbl(lbl, bx + 18.0, by - 12.0, 19, "amber", 130.0))
    # Second curve + intersection dots (plot_graph with two equations)
    if second:
        scurve = _curve_points(second)
        if scurve:
            strokes.append(_curve("", scurve, "green", 4.0))
        xs2 = [x_lo + (x_hi - x_lo) * i / 400.0 for i in range(401)]
        ys2 = [second["f"](x) for x in xs2]
        finite2 = [y for y in ys2 if math.isfinite(y)]
        if finite2:
            y2_lo = min(finite2)
            y2_hi = max(finite2)
            y2_pad = max(2.0, (y2_hi - y2_lo) * 0.18)
            # Reuse the same y window so both curves share one visible scale
        # Numeric intersection search on the shared grid
        inter: list[float] = []
        for i in range(len(xs2) - 1):
            d0 = expr["f"](xs2[i]) - second["f"](xs2[i])
            d1 = expr["f"](xs2[i + 1]) - second["f"](xs2[i + 1])
            if (d0 < 0) != (d1 < 0) and math.isfinite(d0) and math.isfinite(d1):
                # linear probe within the cell
                t = -d0 / (d1 - d0)
                xc = xs2[i] + (xs2[i + 1] - xs2[i]) * t
                yc = expr["f"](xc)
                if x_lo - 1.0 <= xc <= x_hi + 1.0 and math.isfinite(yc):
                    inter.append(xc)
        inter = sorted(set(round(xx, 6) for xx in inter))
        for ix in inter:
            bx, by = _to_board(ix, expr["f"](ix))
            shapes.append({"kind": "circle", "x": bx - 8.0, "y": by - 8.0, "w": 16.0, "h": 16.0, "color": "red", "width": 2.6})
            texts.append(_lbl(f"({ix:g}, {expr['f'](ix):g})", bx + 20.0, by - 14.0, 18, "red", 140.0))
    title = f"Graph of y = {expr['expr']}"
    if second:
        title = f"y = {expr['expr']}  and  y = {second['expr']}"
    return {
        "title": title,
        "shapes": shapes,
        "strokes": strokes,
        "texts": texts,
    }

def _build_side_by_side_spec(spec: dict[str, Any], animation_state: dict[str, Any] | None) -> dict[str, Any] | None:
    """When a voice command wants a diagram on the left and notes/derivation on the right,
    queue the diagram first, then write the right-column text card at x=824.0 so the canvas
    can animate it as a second handwriting pass.
    """
    diagram_key = (spec.get("diagram_key") or "").strip()
    notes = (spec.get("notes") or "").strip()
    if not diagram_key and not notes:
        return None
    def _pending() -> dict[str, Any]:
        return {
            "_board_teaching_queue": [
                {"kind": "diagram", "diagram_key": diagram_key, "diagram": spec.get("diagram")},
                {"kind": "text", "text": notes, "x": 824.0, "size": spec.get("notes_size", 24)},
            ],
            "_board_teaching_source": spec.get("source", "side_by_side"),
        }
    if animation_state is None:
        return _pending()
    # If animation is already mid-flight on the board, stage the rest for after it settles.
    return _pending()

def _flush_teaching_queue(player: Any, animation_state: dict[str, Any] | None) -> str | None:
    """Try to flush a pending board_teaching queue through the board.
    Returns a spoken status string, or ``None`` when nothing was queued.
    """
    q = animation_state.get("_board_teaching_queue") if animation_state else None
    if not q:
        return None
    handled: list[str] = []
    for item in q:
        kind = (item.get("kind") or "").strip()
        if kind == "diagram":
            dk = (item.get("diagram_key") or "").strip()
            ds = item.get("diagram")
            if not ds and dk:
                try:
                    from core.board_diagrams import get_diagram
                    ds = get_diagram(dk)
                except Exception:
                    ds = None
            if ds:
                try:
                    if hasattr(player, "board_command"):
                        player.board_command("draw", {
                            "title": ds.get("title") or dk,
                            "diagram": ds,
                            "animate": True,
                            "auto_save": False,
                        })
                    handled.append("diagram")
                    continue
                except Exception:
                    pass
        elif kind == "text":
            txt = (item.get("text") or "").strip()
            if txt and hasattr(player, "board_command"):
                try:
                    player.board_command("write", {
                        "content": txt,
                        "x": item.get("x", 824.0),
                        "size": item.get("size", 24),
                        "animate": True,
                        "auto_save": False,
                        "show_title": False,
                        "new_page": False,
                        "clear": False,
                    })
                    handled.append("text")
                    continue
                except Exception:
                    pass
    return None if not handled else f"Queued {len(handled)} board teaching element(s)."

def _next_step_state(current_state: dict[str, Any] | None) -> dict[str, Any] | None:
    """Advance a step-by-step reveal by one queued item.
    Step reveal is modelled as a small queue of text lines that the board animates one at a time.
    """
    q = current_state.get("_step_queue") if current_state else None
    if not q:
        return None
    next_item = q[0]
    rest = q[1:]
    out = dict(current_state or {})
    out["_step_queue"] = rest
    out["_last_step"] = next_item
    return out

def _start_step_queue(text: str, animate: bool = True) -> dict[str, Any]:
    """Split a derivation or multi-line explanation into a per-line reveal queue."""
    lines = [ln.strip() for ln in str(text or "").splitlines() if ln.strip()]
    if not lines:
        return {"_step_queue": []}
    return {
        "_step_queue": [{"kind": "text", "text": ln, "animate": animate} for ln in lines],
        "_step_index": 0,
    }

def _send_board_pdf_to_class(pdf_path: str, caption: str, target_override: str = "",
                              timeout: float = 30.0) -> tuple[bool, str]:
    """Reuse the existing Telegram/n8n document send path so the voice-to-PDF snapshot
    can be shared with the class in one step.
    """
    try:
        from core.telegram_n8n import send_document
        ok, msg = send_document(pdf_path, caption=caption, chat_id=target_override, timeout=timeout)
        return ok, msg
    except Exception as exc:
        return False, f"Telegram/n8n send failed: {exc}"

def create_handwritten_whiteboard_notes(topic: str = "Quadratic Equations", content: str = "") -> Tuple[bool, str, Path]:
    """Complete workflow: generates chalkboard notes, puts them in clipboard, and pastes into Note 3."""
    clean_topic = topic.strip() or "Class 10 Revision"
    # 1. Retrieve or synthesize note content
    matched = _match_curriculum_topic(clean_topic)
    if matched:
        note_data = dict(matched)
        display_title = matched["title"]
    else:
        note_data = _synthesize_custom_notes(clean_topic, content)
        display_title = note_data.get("title", clean_topic.upper())
    # 2. Render high-res chalkboard note card
    img = _render_handwritten_chalkboard(display_title, note_data)
    # 3. Save to disk (resilient to Windows file locks from photo viewers)
    slug = re.sub(r"[^\w\-_]+", "_", clean_topic.lower()).strip("_")
    out_path = WHITEBOARD_NOTES_DIR / f"{slug}_notes.png"
    try:
        img.save(out_path)
    except Exception:
        # If the file is locked by a background viewer, save with timestamp
        out_path = WHITEBOARD_NOTES_DIR / f"{slug}_notes_{int(time.time())}.png"
        try:
            img.save(out_path)
        except Exception as e:
            print(f"[smart_board] Note save to disk skipped: {e}")
    # 4. Copy to Windows Clipboard
    clip_ok = _copy_image_to_clipboard(img)
    # 5. Bring Note 3 to foreground (or launch if not running)
    window_found = _focus_presentation_window()
    if not window_found:
        launched, _ = _launch_whiteboard()
        if launched:
            time.sleep(2.0)
            _focus_presentation_window()
    # 6. Add new page in Note 3 and Paste
    time.sleep(0.15)
    _hotkey(VK_CONTROL, VK_M)   # New slide in Note 3
    time.sleep(0.25)
    _hotkey(VK_CONTROL, VK_V)   # Paste image from clipboard
    return True, display_title, out_path
# ═══════════════════════════════════════════════════════════════════════════════
# PLUGIN DISPATCH RUNNER
# ═══════════════════════════════════════════════════════════════════════════════

def run(parameters: dict, player=None, session_memory=None) -> str:
    """Execute smart board voice command."""
    raw_action = str(parameters.get("action", "next")).strip().lower()
    topic = str(parameters.get("topic", "") or "").strip()
    content = str(parameters.get("content", "") or "").strip()
    file_path = str(parameters.get("file_path", "")).strip()
    second_equation = str(parameters.get("second_equation", "") or "").strip()
    chat_target = str(parameters.get("chat_target", "") or "").strip()
    reveal_all = str(parameters.get("reveal_all", "") or "").strip().lower() in ("1", "true", "yes", "on")
    try:
        count = int(parameters.get("count", 1))
        if count < 1:
            count = 1
    except Exception:
        count = 1
    # Normalize action aliases
    if raw_action in ("handwritten_notes", "notes", "write_notes", "make_notes", "create_notes", "handwritten", "chalkboard_notes", "banao_notes"):
        action = "handwritten_notes"
    elif raw_action in ("next", "forward", "next_slide", "next_page", "ahead", "agla", "agla_page"):
        action = "next"
    elif raw_action in ("previous", "prev", "back", "backward", "previous_slide", "previous_page", "pichhla", "pichhla_page"):
        action = "previous"
    elif raw_action in ("new_page", "add_page", "naya_page", "new_slide", "blank_page"):
        action = "new_page"
    elif raw_action in ("start", "present", "fullscreen", "slideshow", "play", "chalu"):
        action = "start"
    elif raw_action in ("exit", "stop", "close_presentation", "quit", "escape", "desktop_mode"):
        action = "exit"
    elif raw_action in ("black_screen", "blackboard", "blank", "black", "kala"):
        action = "black_screen"
    elif raw_action in ("white_screen", "white", "safed"):
        action = "white_screen"
    elif raw_action in ("laser", "laser_pointer", "pointer"):
        action = "laser_pointer"
    elif raw_action in ("pen", "draw", "marker", "kalam", "writing"):
        action = "pen"
    elif raw_action in ("eraser", "erase", "rubber", "mitana"):
        action = "eraser"
    elif raw_action in ("clear", "clear_screen", "clean_board", "saaf", "saaf_karo"):
        action = "clear_screen"
    elif raw_action in ("save", "save_notes", "save_board", "export"):
        action = "save"
    elif raw_action in ("close_whiteboard", "close_note", "close_note3", "band", "band_karo"):
        action = "close_whiteboard"
    elif raw_action in ("arrow", "cursor", "mouse", "select", "pointer_tool"):
        action = "arrow"
    elif raw_action in ("first", "home", "start_slide", "beginning", "pehla"):
        action = "first"
    elif raw_action in ("last", "end", "end_slide", "aakhri"):
        action = "last"
    elif raw_action in ("open_whiteboard", "whiteboard", "note", "note3", "note_3", "easinote", "paint", "board", "canvas"):
        action = "open_whiteboard"
    elif raw_action in ("open_presentation", "open", "load", "kholo"):
        action = "open_presentation"
    elif raw_action in ("side_by_side", "side by side", "together", "both", "diagram_and_notes"):
        action = "side_by_side"
    elif raw_action in ("plot_graph", "plot", "graph", "graph of", "draw graph", "sketch graph", "plot the graph", "graph of y", "parabola", "plotting"):
        action = "plot_graph"
    elif raw_action in ("next_step", "next step", "next line", "reveal next", "show next", "continue derivation", "aage", "agale_step"):
        action = "next_step"
    elif raw_action in ("send_board_pdf", "send board pdf", "share board", "share pdf", "send pdf", "class share", "share to class", "send to class", "pdf share", "snapshot share"):
        action = "send_board_pdf"
    else:
        action = raw_action
    result_text = ""
    try:
        if action == "handwritten_notes":
            target_topic = (topic or "").strip() or "Quadratic Equations"
            # Hard guard: if a diagram request hits smart_board, actually DRAW the chalk diagram!
            if player and hasattr(player, "board_command"):
                try:
                    from core.board_diagrams import get_diagram, is_diagram_request
                    if is_diagram_request(target_topic, content):
                        spec = get_diagram(target_topic, context=content)
                        if spec:
                            player.board_command("draw", {
                                "title": spec.get("title") or target_topic.title(),
                                "diagram": spec,
                                "animate": True,
                                "auto_save": True,
                            })
                            result_text = (
                                f"Opened the Smart Blackboard and started drawing '{spec.get('title') or target_topic}' live in chalk, Sir."
                            )
                            if player:
                                try:
                                    player.write_log(f"Veridic: {result_text}")
                                except Exception:
                                    pass
                            return result_text
                except Exception as exc:
                    print(f"[smart_board] diagram auto-route skipped: {exc}")
            matched = _match_curriculum_topic(target_topic)
            if content and content.strip():
                note_data = dict(matched) if matched else {"title": target_topic.upper(), "intuition": [ln.strip() for ln in content.splitlines() if ln.strip()]}
                if matched and content.strip():
                    board_text = content.strip()
                else:
                    board_text = content.strip()
                display_title = note_data.get("title", target_topic.upper())
            elif matched:
                note_data = dict(matched)
                display_title = matched["title"]
                board_text = _format_notes_for_board(note_data)
            else:
                note_data = _synthesize_custom_notes(target_topic, content)
                display_title = note_data.get("title", target_topic.upper())
                board_text = _format_notes_for_board(note_data)
            # Preferred path: write live in Veridic's own animated handwriting on the built-in Smart Blackboard
            if player and hasattr(player, "board_command"):
                if note_data.get("offline") and not (content and content.strip()):
                    result_text = (
                        f"I could not verify accurate notes for '{target_topic}' right now because AI note "
                        "generation is offline and it is not in the built-in curriculum bank. Please check your "
                        "connection or tell me the points you want written on the board."
                    )
                else:
                    player.board_command("write", {
                        "title": display_title,
                        "content": board_text,
                        "animate": True,
                        "auto_save": True,
                        "show_title": True,
                    })
                    result_text = (
                        f"Opened the Smart Blackboard and started writing accurate handwritten notes for "
                        f"'{display_title}', Sir."
                    )
            else:
                # Legacy Note 3 fallback when no built-in Smart Blackboard UI is attached
                if note_data.get("offline") and not (content and content.strip()):
                    result_text = (
                        f"Unable to generate accurate notes for '{target_topic}' while offline. "
                        "No placeholder file was created."
                    )
                else:
                    _, display_title, saved_path = create_handwritten_whiteboard_notes(topic=target_topic, content=content)
                    result_text = (
                        f"Handwritten chalkboard notes for '{display_title}' saved to '{saved_path.name}'."
                    )
                    if player and hasattr(player, "show_content"):
                        try:
                            player.show_content(f"Smart Board: {display_title}", f"## {display_title}\n\n{board_text}")
                        except Exception:
                            pass
        elif action == "next":
            _focus_presentation_window()
            _press_key(VK_RIGHT, repeat=count)
            if count > 1:
                result_text = f"Sir, advanced {count} slides forward on the Smart Board."
            else:
                result_text = "Advancing to the next slide, Sir."
        elif action == "previous":
            _focus_presentation_window()
            _press_key(VK_LEFT, repeat=count)
            if count > 1:
                result_text = f"Sir, moved back {count} slides on the Smart Board."
            else:
                result_text = "Going back to the previous slide, Sir."
        elif action == "start":
            _focus_presentation_window()
            _hotkey(VK_SHIFT, VK_F5)
            result_text = "Fullscreen presentation slideshow initiated on the Smart Board, Sir."
        elif action == "exit":
            _focus_presentation_window()
            _press_key(VK_ESCAPE)
            result_text = "Exited slideshow presentation mode, Sir."
        elif action == "first":
            _focus_presentation_window()
            _press_key(VK_HOME)
            result_text = "Navigated to the first slide of the presentation, Sir."
        elif action == "last":
            _focus_presentation_window()
            _press_key(VK_END)
            result_text = "Navigated to the concluding slide of the presentation, Sir."
        elif action == "black_screen":
            _focus_presentation_window()
            _press_key(VK_B)
            result_text = "Blackboard blackout screen toggled for teacher explanation, Sir."
        elif action == "white_screen":
            _focus_presentation_window()
            _press_key(VK_W)
            result_text = "White screen mode toggled on the Smart Board, Sir."
        elif action == "laser_pointer":
            if player and hasattr(player, "board_command"):
                player.board_command("laser_tool", {})
                result_text = "Virtual laser pointer activated on the Smart Blackboard, Sir."
            else:
                _focus_presentation_window()
                _hotkey(VK_CONTROL, VK_L)
                result_text = "Virtual laser pointer activated for high-precision teaching, Sir."
        elif action == "pen":
            _focus_presentation_window()
            _hotkey(VK_CONTROL, VK_P)
            result_text = "Interactive annotation pen mode activated, Sir."
        elif action == "eraser":
            _focus_presentation_window()
            _press_key(VK_E)
            result_text = "Annotations cleared and eraser mode toggled, Sir."
        elif action == "new_page":
            if player and hasattr(player, "board_command"):
                player.board_command("new_page")
                result_text = "Added a new blank page to the Smart Blackboard, Sir."
            else:
                _focus_presentation_window()
                _hotkey(VK_CONTROL, VK_M)
                time.sleep(0.05)
                _hotkey(VK_CONTROL, VK_N)
                result_text = "Sir, Note 3 Smart Board par new blank page add kar diya hai."
        elif action == "clear_screen":
            if player and hasattr(player, "board_command"):
                player.board_command("clear")
                result_text = "Cleared the current Smart Blackboard page, Sir."
            else:
                _focus_presentation_window()
                _press_key(VK_DELETE)
                time.sleep(0.05)
                _hotkey(VK_CONTROL, VK_DELETE)
                result_text = "Sir, Smart Board canvas clear kar diya hai."
        elif action == "save":
            if player and hasattr(player, "board_command"):
                player.board_command("save", {"run_ai": True})
                result_text = "Saved the current Smart Blackboard lesson, Sir."
            else:
                _focus_presentation_window()
                _hotkey(VK_CONTROL, VK_S)
                result_text = "Sir, Note 3 whiteboard session save kar diya hai."
        elif action == "close_whiteboard":
            _focus_presentation_window()
            _hotkey(VK_MENU, VK_F4)
            result_text = "Sir, Note 3 Smart Board window close kar di hai."
        elif action == "arrow":
            _focus_presentation_window()
            _hotkey(VK_CONTROL, VK_A)
            result_text = "Standard pointer cursor restored, Sir."
        elif action == "open_whiteboard":
            if player and hasattr(player, "board_command"):
                player.board_command("open")
                result_text = "Opened the built-in Smart Blackboard, Sir."
            else:
                success, app_name = _launch_whiteboard()
                if success:
                    result_text = f"{app_name} classroom display par launch kar diya hai, Sir."
                else:
                    result_text = "Sir, unable to launch digital whiteboard canvas automatically."
        elif action == "open_presentation":
            target_path = file_path
            if not target_path and topic:
                slug = re.sub(r"[^\w\-_]+", "_", topic.lower()).strip("_")
                candidate = WHITEBOARD_NOTES_DIR / f"{slug}_notes.png"
                if candidate.exists():
                    target_path = str(candidate)
            if not target_path:
                result_text = "Sir, please specify the presentation or notes file path to open."
            else:
                p = Path(target_path).expanduser().resolve()
                if p.exists():
                    _safe_open_file(p)
                    time.sleep(0.8)
                    _focus_presentation_window()
                    result_text = f"Opened presentation '{p.name}' on the Smart Board, Sir."
                else:
                    result_text = f"Sir, presentation file not found at: {target_path}"
        elif action == "side_by_side":
            target_topic = (topic or "").strip() or "Linear Equations"
            if player and hasattr(player, "board_command"):
                try:
                    from core.board_diagrams import get_diagram, is_diagram_request
                    diagram_req = is_diagram_request(target_topic, content)
                    notes_body = content.strip() if content.strip() else ""
                    if not notes_body and (matched := _match_curriculum_topic(target_topic)):
                        notes_body = _format_notes_for_board(dict(matched))
                    diagram_spec = get_diagram(target_topic, context=content)
                    board_payload = {
                        "title": (diagram_spec.get("title") if diagram_spec else target_topic.title()) or target_topic.title(),
                        "diagram": diagram_spec,
                        "content": notes_body,
                        "animate": True,
                        "auto_save": True,
                        "new_page": True,
                    }
                    player.board_command("side_by_side", board_payload)
                    result_text = (
                        f"Opened the Smart Blackboard and placed the diagram on the left and the notes on the right for '{target_topic}', Sir."
                    )
                except Exception as exc:
                    print(f"[smart_board] side_by_side setup failed: {exc}")
                    result_text = f"I could not set up the side-by-side board for '{target_topic}' right now, Sir."
            else:
                matched = _match_curriculum_topic(target_topic)
                if content and content.strip():
                    note_data = dict(matched) if matched else {"title": target_topic.upper(), "intuition": [ln.strip() for ln in content.splitlines() if ln.strip()]}
                    display_title = note_data.get("title", target_topic.upper())
                elif matched:
                    note_data = dict(matched)
                    display_title = matched["title"]
                else:
                    note_data = _synthesize_custom_notes(target_topic, content)
                    display_title = note_data.get("title", target_topic.upper())
                _, _, saved_path = create_handwritten_whiteboard_notes(topic=target_topic, content=content)
                result_text = f"Handwritten chalkboard notes for '{display_title}' saved to '{saved_path.name}'."
        elif action == "plot_graph":
            eq_raw = (content or "").strip()
            eq_raw = eq_raw.replace("graph of ", "").replace("plot ", "").replace("plot the graph of ", "").strip()
            if not eq_raw:
                result_text = "Sir, please tell me the equation to plot, for example 'y = x squared minus 4x plus 3'."
            else:
                if player and hasattr(player, "board_command"):
                    try:
                        spec = _plot_equation({
                            "equation": eq_raw,
                            "second_equation": second_equation,
                        })
                        if not spec:
                            result_text = f"I could not read the equation '{eq_raw}' as a graphable f(x), Sir."
                        else:
                            player.board_command("draw", {
                                "title": spec.get("title") or eq_raw,
                                "diagram": spec,
                                "animate": True,
                                "auto_save": True,
                                "new_page": True,
                                "clear": True,
                            })
                            second_txt = f" and y = {second_equation}" if second_equation else ""
                            result_text = (
                                f"Opened the Smart Blackboard and plotted y = {eq_raw}{second_txt} with the roots, vertex, and intersections marked, Sir."
                            )
                    except Exception as exc:
                        print(f"[smart_board] plot_graph failed: {exc}")
                        result_text = f"I could not plot '{eq_raw}' on the board right now, Sir."
                else:
                    result_text = f"I have plotted y = {eq_raw} on the board concept, but the built-in Smart Blackboard is not attached, Sir."
        elif action == "next_step":
            if not player or not hasattr(player, "board_command"):
                result_text = "The Smart Blackboard is not attached right now, Sir, so I cannot reveal the next step."
            else:
                try:
                    state = _get_session_step_state(session_memory)
                    if reveal_all:
                        q = state.get("_step_queue") if state else None
                        if q:
                            for row in list(q):
                                _push_step_row(player, row)
                                state["_step_queue"] = []
                            _save_session_step_state(session_memory, state)
                            result_text = "I revealed the rest of the derivation on the board, Sir."
                        else:
                            result_text = "There is no step queue on the board to reveal, Sir."
                    else:
                        if not state or not state.get("_step_queue"):
                            result_text = "I am not in the middle of a step-by-step reveal on the board, Sir."
                        else:
                            row = state["_step_queue"][0]
                            state["_step_queue"] = state["_step_queue"][1:]
                            _push_step_row(player, row)
                            _save_session_step_state(session_memory, state)
                            result_text = "I revealed the next step on the board, Sir."
                except Exception as exc:
                    print(f"[smart_board] next_step failed: {exc}")
                    result_text = "I could not advance the step-by-step reveal on the board right now, Sir."
        elif action == "send_board_pdf":
            target_topic = (topic or "").strip() or "the current Smart Blackboard"
            caption = (content or "").strip()
            if not caption:
                caption = f"Classroom Smart Blackboard snapshot for {target_topic} - Veridic 1.0"
            if player and (hasattr(player, "board_command_sync") or hasattr(player, "board_command")):
                try:
                    tmp = Path(tempfile.gettempdir()) / f"veridic_board_{int(time.time() * 1000)}.pdf"
                    board_payload = {
                        "title": target_topic,
                        "run_ai": False,
                        "_board_pdf_export": str(tmp),
                    }
                    export_path = ""
                    if hasattr(player, "board_command_sync"):
                        res = player.board_command_sync("save", board_payload, timeout=15.0)
                        export_path = str((res or {}).get("pdf_path") or "")
                    else:
                        player.board_command("save", board_payload)
                        if tmp.is_file():
                            export_path = str(tmp)
                    if not export_path or not Path(export_path).is_file():
                        result_text = "I could not export the Smart Blackboard PDF right now, Sir."
                    else:
                        ok, msg = _send_board_pdf_to_class(export_path, caption, chat_target)
                        if ok:
                            result_text = f"Sent the exact Smart Blackboard PDF ({Path(export_path).name}) to Telegram, Sir."
                        else:
                            result_text = f"Saved the Smart Blackboard PDF locally at {export_path}, but Telegram send failed: {msg}"
                except Exception as exc:
                    print(f"[smart_board] send_board_pdf failed: {exc}")
                    result_text = "I could not export and send the Smart Blackboard PDF right now, Sir."
            else:
                result_text = "The Smart Blackboard is not attached, so I cannot export and send the PDF, Sir."
        else:
            result_text = f"Sir, unrecognized Smart Board command: {action}."
    except Exception as e:
        result_text = f"Sir, Smart Board control encountered an issue: {e}"
    if player:
        try:
            player.write_log(f"Veridic: {result_text}")
        except Exception:
            pass
    return result_text

def _get_session_step_state(session_memory: Any) -> dict[str, Any]:
    """Read the current step-reveal state from session_memory if present."""
    if session_memory is None:
        return {}
    return dict(session_memory.get("_smart_board_steps") or {})

def _save_session_step_state(session_memory: Any, state: dict[str, Any]) -> None:
    """Persist the step-reveal state back into session_memory so it survives across turns."""
    if session_memory is None:
        return
    session_memory["_smart_board_steps"] = dict(state)

def _push_step_row(player: Any, row: dict[str, Any]) -> None:
    """Ask the board to animate one step of a queued derivation."""
    txt = str(row.get("text") or "").strip()
    if not txt or not hasattr(player, "board_command"):
        return
    try:
        player.board_command("write", {
            "content": txt,
            "title": "",
            "animate": bool(row.get("animate", True)),
            "auto_save": False,
            "show_title": False,
            "new_page": False,
            "clear": False,
        })
    except Exception as exc:
        print(f"[smart_board] _push_step_row failed: {exc}")
