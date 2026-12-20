"""gui/board_templates.py — Note 3–inspired background presets & subject teaching toolkits.

Pure Python data & vector diagram generators (zero hardcoded #RRGGBB literals).
Every template returns editable board items (``strokes``, ``shapes``, ``texts``)
in logical 1600×900 canvas coordinates so teachers can write over, move, or erase them.
"""
from __future__ import annotations

import math
from typing import Any

# Background presets: (key, label, category)
BOARD_BACKGROUNDS: list[tuple[str, str]] = [
    ("chalk_green", "Chalkboard green"),
    ("dark", "Obsidian dark"),
    ("slate", "Deep slate"),
    ("white", "Pure white"),
    ("ivory", "Warm ivory"),
    ("ruled", "Ruled notebook"),
    ("english_4line", "English 4-line"),
    ("grid", "Square grid"),
    ("graph", "Graph axes"),
    ("dots", "Dot matrix"),
    ("music", "Music staves"),
]


def _seg(x1: float, y1: float, x2: float, y2: float, color: str = "chalk", width: float = 3.5) -> dict[str, Any]:
    return {"kind": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2, "color": color, "width": width}


def _arrow(x1: float, y1: float, x2: float, y2: float, color: str = "blue", width: float = 3.8) -> list[dict[str, Any]]:
    ang = math.atan2(y2 - y1, x2 - x1)
    head = 18.0
    a1 = ang + math.radians(152)
    a2 = ang - math.radians(152)
    return [
        _seg(x1, y1, x2, y2, color, width),
        _seg(x2, y2, x2 + math.cos(a1) * head, y2 + math.sin(a1) * head, color, width),
        _seg(x2, y2, x2 + math.cos(a2) * head, y2 + math.sin(a2) * head, color, width),
    ]


def _txt(text: str, x: float, y: float, size: int = 24, color: str = "chalk", w: float = 520.0,
         handwritten: bool = True, is_ai: bool = False) -> dict[str, Any]:
    return {
        "text": text,
        "x": float(x),
        "y": float(y),
        "w": float(w),
        "size": int(size),
        "color": color,
        "handwritten": bool(handwritten),
        "is_ai": bool(is_ai),
    }


def _curve(pts: list[tuple[float, float]], color: str = "red", width: float = 4.0) -> dict[str, Any]:
    return {"pts": [[round(x, 1), round(y, 1)] for x, y in pts], "color": color, "width": width, "alpha": 1.0, "brush": "pen"}


def subject_kits() -> dict[str, list[tuple[str, str]]]:
    """Return {subject_label: [(template_key, template_label), ...]}."""
    return {
        "Math": [
            ("math_axes", "Coordinate axes"),
            ("math_triangle", "Right triangle (a, b, c)"),
            ("math_circle", "Circle anatomy"),
            ("math_quadratic", "Quadratic formula card"),
            ("math_trig", "Trigonometry identities"),
        ],
        "Physics": [
            ("phys_circuit", "Series circuit diagram"),
            ("phys_incline", "Inclined plane forces"),
            ("phys_lens", "Convex lens ray diagram"),
            ("phys_wave", "Transverse wave (λ, A)"),
        ],
        "Chemistry": [
            ("chem_benzene", "Benzene ring (C₆H₆)"),
            ("chem_atom", "Bohr atom shells"),
            ("chem_reaction", "Reaction equation template"),
            ("chem_ph", "pH scale (0–14)"),
        ],
        "English": [
            ("eng_svo", "Sentence structure (S+V+O)"),
            ("eng_plot", "Story plot arc"),
            ("eng_grammar", "Parts of speech key"),
            ("eng_edit", "Live editing checklist"),
        ],
    }


def build_template(key: str) -> dict[str, list[dict[str, Any]]]:
    """Generate editable vector strokes, shapes, and handwritten texts for `key`."""
    shapes: list[dict[str, Any]] = []
    strokes: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []

    if key == "math_axes":
        shapes.extend(_arrow(260, 460, 1340, 460, "chalk", 3.6))
        shapes.extend(_arrow(800, 810, 800, 110, "chalk", 3.6))
        for i in range(-5, 6):
            if i == 0:
                continue
            tx = 800 + i * 90
            shapes.append(_seg(tx, 452, tx, 468, "chalk", 2.5))
            texts.append(_txt(str(i), tx - 10, 474, 18, "chalk", 48))
        for j in range(-3, 4):
            if j == 0:
                continue
            ty = 460 - j * 90
            shapes.append(_seg(792, ty, 808, ty, "chalk", 2.5))
            texts.append(_txt(str(j), 754, ty - 14, 18, "chalk", 40))
        texts.append(_txt("x", 1348, 444, 24, "blue", 40))
        texts.append(_txt("y", 812, 92, 24, "blue", 40))
        texts.append(_txt("O(0,0)", 720, 474, 18, "amber", 80))

    elif key == "math_triangle":
        shapes.extend([
            _seg(360, 650, 1020, 650, "chalk", 4.5),
            _seg(360, 650, 360, 230, "chalk", 4.5),
            _seg(360, 230, 1020, 650, "blue", 4.5),
            _seg(360, 610, 400, 610, "amber", 3.0),
            _seg(400, 610, 400, 650, "amber", 3.0),
        ])
        texts.extend([
            _txt("a (height)", 190, 420, 26, "chalk", 180),
            _txt("b (base)", 620, 668, 26, "chalk", 180),
            _txt("c (hypotenuse)", 690, 390, 26, "blue", 260),
            _txt("θ", 930, 598, 28, "amber", 48),
            _txt("Pythagoras:  a² + b² = c²", 960, 180, 30, "green", 520, is_ai=True),
        ])

    elif key == "math_circle":
        cx, cy, rr = 640.0, 470.0, 230.0
        shapes.extend([
            {"kind": "circle", "x": cx - rr, "y": cy - rr, "w": rr * 2, "h": rr * 2, "color": "blue", "width": 4.5},
            _seg(cx, cy, cx + rr, cy, "green", 3.8),
            _seg(cx - rr * 0.8, cy + rr * 0.6, cx + rr * 0.8, cy - rr * 0.6, "amber", 3.6),
        ])
        shapes.append({"kind": "circle", "x": cx - 6, "y": cy - 6, "w": 12, "h": 12, "color": "red", "width": 4.0})
        texts.extend([
            _txt("O (center)", cx - 72, cy - 42, 22, "red", 160),
            _txt("radius (r)", cx + 66, cy + 10, 24, "green", 180),
            _txt("diameter (d = 2r)", cx - 220, cy - 110, 22, "amber", 280),
            _txt("Area = πr²\nCircumference = 2πr", 990, 340, 30, "blue", 460, is_ai=True),
        ])

    elif key == "math_quadratic":
        texts.append(_txt(
            "Quadratic Equation\nax² + bx + c = 0   (a ≠ 0)\n\n"
            "Discriminant:  D = b² − 4ac\n"
            "Roots:  x = (−b ± √D) / 2a\n\n"
            "• D > 0 → 2 real distinct roots\n• D = 0 → 1 repeated root\n• D < 0 → complex roots",
            180, 160, 30, "blue", 780, is_ai=True,
        ))

    elif key == "math_trig":
        texts.append(_txt(
            "Trigonometry Identities\n"
            "sin θ = opposite / hypotenuse\n"
            "cos θ = adjacent / hypotenuse\n"
            "tan θ = sin θ / cos θ\n\n"
            "sin²θ + cos²θ = 1\n"
            "1 + tan²θ = sec²θ\n"
            "1 + cot²θ = cosec²θ",
            180, 160, 30, "green", 760, is_ai=True,
        ))

    elif key == "phys_circuit":
        # Rectangle loop with battery (left), resistor (top), bulb (right), switch (bottom)
        shapes.extend([
            _seg(360, 260, 620, 260, "chalk", 4.0),
            _seg(820, 260, 1140, 260, "chalk", 4.0),
            _seg(360, 620, 650, 620, "chalk", 4.0),
            _seg(800, 620, 1140, 620, "chalk", 4.0),
            _seg(360, 260, 360, 410, "chalk", 4.0),
            _seg(360, 470, 360, 620, "chalk", 4.0),
            # Battery plates
            _seg(322, 410, 398, 410, "amber", 5.0),
            _seg(340, 440, 380, 440, "amber", 7.0),
            _seg(322, 470, 398, 470, "amber", 5.0),
            # Bulb right
            _seg(1140, 260, 1140, 395, "chalk", 4.0),
            _seg(1140, 485, 1140, 620, "chalk", 4.0),
            {"kind": "circle", "x": 1095, "y": 395, "w": 90, "h": 90, "color": "amber", "width": 4.0},
            _seg(1110, 410, 1170, 470, "amber", 3.2),
            _seg(1170, 410, 1110, 470, "amber", 3.2),
            # Switch bottom
            _seg(650, 620, 790, 565, "green", 4.2),
        ])
        # Resistor zig-zag top
        rz = [(620, 260)]
        for i in range(6):
            rz.append((640 + i * 30, 232 if i % 2 == 0 else 288))
        rz.append((820, 260))
        strokes.append(_curve(rz, "blue", 4.2))
        texts.extend([
            _txt("Battery (V)", 170, 418, 24, "amber", 160),
            _txt("Resistor (R)", 650, 180, 24, "blue", 220),
            _txt("Bulb", 1200, 422, 24, "amber", 120),
            _txt("Switch (K)", 660, 646, 24, "green", 180),
            _txt("Ohm's Law:  V = I · R", 590, 405, 32, "chalk", 420, is_ai=True),
        ])

    elif key == "phys_incline":
        shapes.extend([
            _seg(300, 680, 1220, 680, "chalk", 4.5),
            _seg(300, 680, 1080, 280, "chalk", 4.5),
            _seg(1080, 280, 1080, 680, "chalk", 3.5),
            {"kind": "rect", "x": 650, "y": 402, "w": 110, "h": 76, "color": "blue", "width": 4.2},
        ])
        shapes.extend(_arrow(705, 440, 705, 650, "red", 4.2))
        shapes.extend(_arrow(705, 440, 620, 280, "green", 4.2))
        shapes.extend(_arrow(705, 440, 860, 360, "amber", 4.0))
        texts.extend([
            _txt("mg (weight)", 720, 600, 24, "red", 200),
            _txt("N (normal)", 505, 246, 24, "green", 200),
            _txt("f (friction)", 868, 336, 24, "amber", 200),
            _txt("θ", 420, 625, 28, "chalk", 48),
        ])

    elif key == "phys_lens":
        shapes.extend([
            _seg(180, 460, 1420, 460, "chalk", 2.8),
            # Convex lens
            {"kind": "ellipse", "x": 760, "y": 210, "w": 80, "h": 500, "color": "blue", "width": 4.2},
            # Object arrow
        ])
        shapes.extend(_arrow(400, 460, 400, 290, "green", 4.5))
        # Parallel ray → through F → image
        shapes.extend([
            _seg(400, 290, 800, 290, "amber", 3.2),
            _seg(800, 290, 1200, 630, "amber", 3.2),
            _seg(400, 290, 1200, 630, "red", 3.2),
        ])
        shapes.extend(_arrow(1200, 460, 1200, 630, "green", 4.5))
        texts.extend([
            _txt("Object", 355, 476, 22, "green", 120),
            _txt("F", 590, 472, 22, "amber", 40),
            _txt("F'", 980, 472, 22, "amber", 40),
            _txt("Real inverted image", 1090, 646, 22, "green", 260),
            _txt("1/f = 1/v − 1/u", 670, 125, 28, "blue", 300, is_ai=True),
        ])

    elif key == "phys_wave":
        shapes.extend(_arrow(160, 470, 1440, 470, "chalk", 3.0))
        shapes.extend(_arrow(220, 720, 220, 210, "chalk", 3.0))
        pts = [(220 + i * 16, 470 - 150 * math.sin(i * 0.21)) for i in range(74)]
        strokes.append(_curve(pts, "blue", 5.0))
        shapes.extend(_arrow(460, 280, 938, 280, "amber", 3.2))
        shapes.extend(_arrow(938, 280, 460, 280, "amber", 3.2))
        shapes.extend(_arrow(340, 470, 340, 322, "green", 3.5))
        texts.extend([
            _txt("Wavelength (λ)", 610, 232, 26, "amber", 240),
            _txt("Amplitude (A)", 354, 376, 24, "green", 220),
            _txt("v = f · λ", 1080, 200, 32, "chalk", 240, is_ai=True),
        ])

    elif key == "chem_benzene":
        cx, cy, rr = 620.0, 460.0, 190.0
        verts = [(cx + rr * math.cos(math.radians(60 * i - 30)),
                  cy + rr * math.sin(math.radians(60 * i - 30))) for i in range(6)]
        for i in range(6):
            x1, y1 = verts[i]
            x2, y2 = verts[(i + 1) % 6]
            shapes.append(_seg(x1, y1, x2, y2, "chalk", 4.5))
        shapes.append({"kind": "circle", "x": cx - 115, "y": cy - 115, "w": 230, "h": 230, "color": "blue", "width": 3.8})
        texts.extend([
            _txt("Benzene (C₆H₆)", 930, 340, 32, "blue", 380, is_ai=True),
            _txt("• Aromatic ring (6 π electrons)\n• All C–C bonds equal length\n• Planar hexagonal structure", 930, 420, 24, "chalk", 480),
        ])

    elif key == "chem_atom":
        cx, cy = 620.0, 470.0
        for rr, col in ((40, "red"), (120, "blue"), (210, "green"), (300, "amber")):
            shapes.append({"kind": "circle", "x": cx - rr, "y": cy - rr, "w": rr * 2, "h": rr * 2, "color": col, "width": 3.5})
        for ang, rr in ((0, 120), (180, 120), (45, 210), (135, 210), (225, 210), (315, 210)):
            ex = cx + rr * math.cos(math.radians(ang))
            ey = cy + rr * math.sin(math.radians(ang))
            shapes.append({"kind": "circle", "x": ex - 10, "y": ey - 10, "w": 20, "h": 20, "color": "chalk", "width": 4.0})
        texts.extend([
            _txt("p⁺ n⁰", cx - 32, cy - 16, 20, "red", 90),
            _txt("K (2)  •  L (8)  •  M (18)\nShell rule: 2n² electrons", 1000, 360, 28, "blue", 460, is_ai=True),
        ])

    elif key == "chem_reaction":
        shapes.extend(_arrow(590, 420, 820, 420, "amber", 4.5))
        texts.extend([
            _txt("Reactants\nA + B", 240, 360, 34, "blue", 300),
            _txt("catalyst / Δ", 615, 365, 22, "amber", 220),
            _txt("Products\nC + D", 880, 360, 34, "green", 300),
            _txt("Balance atoms on both sides (Law of Conservation of Mass).", 240, 560, 24, "chalk", 1040),
        ])

    elif key == "chem_ph":
        for i in range(15):
            x = 180 + i * 88
            col = "red" if i < 5 else ("amber" if i < 7 else ("green" if i == 7 else "blue"))
            shapes.append({"kind": "rect", "x": x, "y": 390, "w": 78, "h": 92, "color": col, "width": 3.5})
            texts.append(_txt(str(i), x + 22, 418, 26, col, 64))
        texts.extend([
            _txt("← Strongly Acidic", 190, 520, 26, "red", 320),
            _txt("Neutral", 755, 520, 26, "green", 180),
            _txt("Strongly Basic (Alkaline) →", 1020, 520, 26, "blue", 440),
            _txt("pH Scale (0 to 14)", 620, 260, 34, "chalk", 440, is_ai=True),
        ])

    elif key == "eng_svo":
        for x, title, ex, col in (
            (180, "SUBJECT", "Who / what?\ne.g. The teacher", "blue"),
            (610, "VERB", "Action / state\ne.g. explained", "green"),
            (1040, "OBJECT", "Receives action\ne.g. the lesson.", "amber"),
        ):
            shapes.append({"kind": "rect", "x": x, "y": 310, "w": 360, "h": 220, "color": col, "width": 4.2})
            texts.append(_txt(f"{title}\n\n{ex}", x + 28, 348, 26, col, 310))
        texts.append(_txt("Complete Sentence:  The teacher explained the lesson clearly.", 180, 620, 30, "chalk", 1220, is_ai=True))

    elif key == "eng_plot":
        pts = [(180, 640), (360, 620), (580, 440), (790, 210), (1020, 440), (1240, 590), (1400, 620)]
        strokes.append(_curve(pts, "blue", 5.0))
        texts.extend([
            _txt("Exposition", 140, 665, 22, "chalk", 180),
            _txt("Rising Action", 410, 410, 22, "green", 220),
            _txt("Climax", 740, 140, 28, "red", 160),
            _txt("Falling Action", 1040, 410, 22, "amber", 240),
            _txt("Resolution", 1230, 650, 22, "chalk", 200),
        ])

    elif key == "eng_grammar":
        texts.append(_txt(
            "Parts of Speech Colour Key\n"
            "• Blue  →  Noun / Pronoun\n"
            "• Green →  Verb (tense & voice)\n"
            "• Amber →  Adjective / Adverb\n"
            "• Red   →  Error / Correction needed",
            220, 200, 32, "chalk", 820, is_ai=True,
        ))

    elif key == "eng_edit":
        texts.append(_txt(
            "Live Writing Checklist\n"
            "[ ] Clear topic sentence\n"
            "[ ] Subject–verb agreement\n"
            "[ ] Consistent verb tense\n"
            "[ ] Punctuation & spelling\n"
            "[ ] Strong concluding line",
            220, 180, 30, "green", 760, is_ai=True,
        ))

    return {"shapes": shapes, "strokes": strokes, "texts": texts}
