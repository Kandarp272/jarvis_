"""core/board_diagrams.py — Curated & Gemini-generated vector diagrams for Smart Blackboard.

Pure Python (zero Qt, zero hardcoded #RRGGBB literals). Every diagram returns:
    {
        "title": str,
        "shapes": [{"kind": "line"|"rect"|"circle"|"ellipse"|"triangle", ...}],
        "strokes": [{"pts": [[x, y], ...], "color": ..., "width": ..., "alpha": 1.0, "brush": "pen"}],
        "texts": [{"text": str, "x": float, "y": float, "w": float, "size": int, "color": str, "handwritten": True}],
    }
in logical 1600x900 board coordinates so Veridic draws every stroke live in chalk
and teachers can erase, undo, zoom, save, and export them just like hand-drawn art.
"""
from __future__ import annotations

import hashlib
import io
import math
import re
import tempfile
from pathlib import Path
from typing import Any

_VALID_COLORS = {"chalk", "blue", "green", "amber", "red"}
_W, _H = 1600.0, 900.0


def _clamp(v: Any, lo: float, hi: float, default: float) -> float:
    try:
        x = float(v)
        if not math.isfinite(x):
            return default
        return max(lo, min(hi, x))
    except Exception:
        return default


def _col(name: Any, default: str = "chalk") -> str:
    s = str(name or "").strip().lower()
    if s in _VALID_COLORS:
        return s
    aliases = {
        "white": "chalk", "gray": "chalk", "grey": "chalk", "black": "chalk",
        "yellow": "amber", "orange": "amber", "gold": "amber",
        "cyan": "blue", "purple": "blue", "violet": "blue", "magenta": "red",
        "pink": "red", "lime": "green", "teal": "green",
    }
    return aliases.get(s, default)


def _seg(x1: float, y1: float, x2: float, y2: float, color: str = "chalk", width: float = 3.6) -> dict[str, Any]:
    return {"kind": "line", "x1": round(x1, 1), "y1": round(y1, 1), "x2": round(x2, 1), "y2": round(y2, 1), "color": color, "width": width}


def _arrow(x1: float, y1: float, x2: float, y2: float, color: str = "blue", width: float = 3.8) -> list[dict[str, Any]]:
    ang = math.atan2(y2 - y1, x2 - x1)
    head = 16.0
    a1 = ang + math.radians(150)
    a2 = ang - math.radians(150)
    return [
        _seg(x1, y1, x2, y2, color, width),
        _seg(x2, y2, x2 + math.cos(a1) * head, y2 + math.sin(a1) * head, color, width),
        _seg(x2, y2, x2 + math.cos(a2) * head, y2 + math.sin(a2) * head, color, width),
    ]


def _dashed(x1: float, y1: float, x2: float, y2: float, color: str = "chalk", width: float = 2.6, dash: float = 16.0) -> list[dict[str, Any]]:
    dx, dy = x2 - x1, y2 - y1
    dist = math.hypot(dx, dy)
    if dist < 1.0:
        return []
    steps = max(1, int(dist / (dash * 1.7)))
    out: list[dict[str, Any]] = []
    for i in range(steps):
        t0 = i / steps
        t1 = min(1.0, t0 + (dash / dist))
        out.append(_seg(x1 + dx * t0, y1 + dy * t0, x1 + dx * t1, y1 + dy * t1, color, width))
    return out


def _lbl(text: str, x: float, y: float, size: int = 22, color: str = "chalk", w: float = 380.0) -> dict[str, Any]:
    return {
        "text": str(text),
        "x": round(x, 1),
        "y": round(y, 1),
        "w": round(w, 1),
        "size": int(size),
        "color": _col(color),
        "handwritten": True,
        "is_ai": False,
    }


def _curve(pts: list[tuple[float, float]], color: str = "blue", width: float = 4.0) -> dict[str, Any]:
    return {
        "pts": [[round(x, 1), round(y, 1)] for x, y in pts],
        "color": _col(color),
        "width": float(width),
        "alpha": 1.0,
        "brush": "pen",
    }


# ── Curated Accurate School Diagram Bank (works instantaneously & offline) ────

def _match_template_key(query: str) -> tuple[str, str] | None:
    """Return (kind, key) if `query` matches a curated diagram."""
    q = (query or "").lower().strip()
    rules: list[tuple[tuple[str, ...], str, str]] = [
        (("concave mirror", "mirror ray", "spherical mirror"), "extra", "concave_mirror"),
        (("convex lens", "lens ray", "refraction lens"), "tpl", "phys_lens"),
        (("prism", "dispersion", "vibgyor", "spectrum"), "extra", "prism_dispersion"),
        (("parallel circuit", "resistors in parallel"), "extra", "parallel_circuit"),
        (("series circuit", "circuit diagram", "ohm", "electric circuit", "resistors in series"), "tpl", "phys_circuit"),
        (("inclined plane", "incline", "friction force", "free body"), "tpl", "phys_incline"),
        (("transverse wave", "sine wave", "wavelength", "amplitude", "sound wave"), "tpl", "phys_wave"),
        (("parabola", "quadratic graph", "quadratic curve"), "extra", "parabola"),
        (("pythagor", "right triangle", "right angled triangle", "hypotenuse", "trigonometry triangle"), "tpl", "math_triangle"),
        (("circle anatomy", "tangent to circle", "circle diagram", "radius and diameter", "chord"), "tpl", "math_circle"),
        (("coordinate axes", "cartesian plane", "graph axes", "number plane"), "tpl", "math_axes"),
        (("benzene", "c6h6", "aromatic ring"), "tpl", "chem_benzene"),
        (("bohr", "atom shell", "atomic structure", "electron shell"), "tpl", "chem_atom"),
        (("ph scale", "acid base scale"), "tpl", "chem_ph"),
        (("plant cell", "eukaryotic cell", "cell diagram"), "extra", "plant_cell"),
        (("plot arc", "story arc", "freytag"), "tpl", "eng_plot"),
    ]
    for keywords, kind, key in rules:
        if any(kw in q for kw in keywords):
            return kind, key
    return None


def _build_extra_diagram(key: str) -> dict[str, Any]:
    shapes: list[dict[str, Any]] = []
    strokes: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []
    title = ""

    if key == "concave_mirror":
        title = "Concave Mirror Ray Diagram (Object Beyond C)"
        # Principal axis
        shapes.append(_seg(180, 480, 1340, 480, "chalk", 2.8))
        # Curved concave mirror arc centered at C=(740, 480), radius=360, pole P=(1100, 480)
        cx, cy, r = 740.0, 480.0, 360.0
        arc_pts = [
            (cx + r * math.cos(math.radians(a)), cy + r * math.sin(math.radians(a)))
            for a in range(-44, 45, 3)
        ]
        strokes.append(_curve(arc_pts, "blue", 5.2))
        # Hatching on the non-reflecting back surface
        for i in range(1, len(arc_pts) - 1, 3):
            px, py = arc_pts[i]
            shapes.append(_seg(px, py, px + 18, py - 10, "chalk", 1.8))
        # Points P, F, C
        for px, dx_l, name in ((1100, 14, "P"), (920, -10, "F"), (740, -10, "C")):
            shapes.append({"kind": "circle", "x": px - 5, "y": 475, "w": 10, "h": 10, "color": "amber", "width": 3.5})
            texts.append(_lbl(name, px + dx_l, 496, 24, "amber", 60))
        # Object AB beyond C at x=460, height=190
        shapes.extend(_arrow(460, 480, 460, 290, "green", 4.6))
        texts.append(_lbl("Object (AB)", 392, 498, 22, "green", 180))
        # Ray 1: parallel to principal axis -> hits mirror -> reflects through F(920, 480), clipped inside board
        hit_x = cx + math.sqrt(max(0.0, r * r - (290.0 - cy) ** 2))
        shapes.extend(_arrow(460, 290, hit_x - 24, 290, "amber", 3.2))
        shapes.append(_seg(hit_x - 24, 290, hit_x, 290, "amber", 3.2))
        m1 = (480.0 - 290.0) / (920.0 - hit_x)
        iy_end = 735.0
        ix_end = hit_x + (iy_end - 290.0) / m1
        shapes.append(_seg(hit_x, 290, ix_end, iy_end, "amber", 3.2))
        # Ray 2: through C(740, 480) -> hits mirror and retraces
        m2 = (480.0 - 290.0) / (740.0 - 460.0)
        for x_try in range(960, 1120):
            y_try = 290.0 + m2 * (x_try - 460.0)
            if math.hypot(x_try - cx, y_try - cy) >= r:
                hit2_x, hit2_y = float(x_try), y_try
                break
        else:
            hit2_x, hit2_y = 1040.0, 680.0
        shapes.append(_seg(460, 290, hit2_x, hit2_y, "red", 3.0))
        # Intersection (real inverted image between F and C)
        img_x = (290.0 - 290.0 + m2 * 460.0 - m1 * hit_x) / (m2 - m1)
        img_y = 290.0 + m2 * (img_x - 460.0)
        shapes.extend(_arrow(img_x, 480, img_x, img_y, "green", 4.6))
        texts.append(_lbl("Image (A'B')", img_x - 62, min(img_y + 26, 720), 22, "green", 200))
        texts.append(_lbl("Real, Inverted & Diminished\n(formed between F and C)", 200, 160, 24, "chalk", 460))
        texts.append(_lbl("Mirror Formula: 1/f = 1/v + 1/u", 860, 160, 26, "blue", 480))

    elif key == "parabola":
        title = "Quadratic Graph: Parabola (y = x^2 - 5x + 6)"
        # Axes centered so roots x=2, x=3 and vertex (2.5, -0.25) shine clearly
        ox, oy, sx, sy = 560.0, 560.0, 110.0, 55.0
        shapes.extend(_arrow(260, oy, 1340, oy, "chalk", 3.4))
        shapes.extend(_arrow(ox, 790, ox, 130, "chalk", 3.4))
        texts.append(_lbl("x", 1350, oy - 16, 24, "blue", 40))
        texts.append(_lbl("y", ox + 14, 115, 24, "blue", 40))
        pts = []
        for k in range(-20, 72):
            xv = k / 10.0
            yv = xv * xv - 5.0 * xv + 6.0
            px, py = ox + xv * sx, oy - yv * sy
            if 130 <= py <= 780 and 260 <= px <= 1320:
                pts.append((px, py))
        strokes.append(_curve(pts, "blue", 4.8))
        # Mark roots (2, 0) and (3, 0)
        for rx, tag in ((2.0, "x = 2"), (3.0, "x = 3")):
            px = ox + rx * sx
            shapes.append({"kind": "circle", "x": px - 7, "y": oy - 7, "w": 14, "h": 14, "color": "amber", "width": 4.0})
            texts.append(_lbl(tag, px - 26, oy + 16, 22, "amber", 110))
        # Mark y-intercept (0, 6)
        py_int = oy - 6.0 * sy
        shapes.append({"kind": "circle", "x": ox - 7, "y": py_int - 7, "w": 14, "h": 14, "color": "green", "width": 4.0})
        texts.append(_lbl("(0, 6)", ox - 92, py_int - 14, 22, "green", 90))
        texts.append(_lbl("a > 0  ->  Opens Upward\nRoots = x-intercepts", 980, 180, 26, "chalk", 440))

    elif key == "parallel_circuit":
        title = "Parallel Resistors Circuit"
        # Outer loop
        shapes.extend([
            _seg(340, 280, 1180, 280, "chalk", 4.0),
            _seg(340, 620, 1180, 620, "chalk", 4.0),
            _seg(340, 280, 340, 415, "chalk", 4.0),
            _seg(340, 485, 340, 620, "chalk", 4.0),
            # Battery
            _seg(300, 415, 380, 415, "amber", 5.0),
            _seg(318, 445, 362, 445, "amber", 7.5),
            _seg(300, 485, 380, 485, "amber", 5.0),
            # Right branch vertical connectors
            _seg(760, 280, 760, 360, "chalk", 3.6),
            _seg(760, 540, 760, 620, "chalk", 3.6),
            _seg(1180, 280, 1180, 360, "chalk", 3.6),
            _seg(1180, 540, 1180, 620, "chalk", 3.6),
        ])
        for bx, name in ((760, "R1"), (1180, "R2")):
            rz = [(bx, 360)]
            for i in range(6):
                rz.append((bx - 26 if i % 2 == 0 else bx + 26, 385 + i * 26))
            rz.append((bx, 540))
            strokes.append(_curve(rz, "blue", 4.2))
            texts.append(_lbl(name, bx + 40, 434, 26, "blue", 100))
        shapes.extend(_arrow(480, 248, 600, 248, "green", 3.6))
        texts.extend([
            _lbl("Battery (V)", 150, 432, 24, "amber", 150),
            _lbl("Current I = I1 + I2", 455, 206, 24, "green", 280),
            _lbl("1/Req = 1/R1 + 1/R2\nVoltage V stays same!", 840, 160, 26, "chalk", 460),
        ])

    elif key == "prism_dispersion":
        title = "Dispersion of White Light Through a Prism"
        shapes.append({"kind": "triangle", "x": 580, "y": 230, "w": 360, "h": 420, "color": "chalk", "width": 4.6})
        # Incident white ray angled gently upward into the left face
        shapes.extend(_arrow(200, 520, 645, 445, "chalk", 4.6))
        texts.append(_lbl("White Light", 215, 438, 24, "chalk", 200))
        # Dispersed rays ALL bend downward toward the prism base (Red least, Violet most)
        cols = [
            ("red", 472, "R (Red)"),
            ("amber", 518, "O / Y"),
            ("green", 568, "G"),
            ("blue", 632, "B / I / V (Violet)"),
        ]
        for col, end_y, lab in cols:
            mid_y = 445 + (end_y - 445) * 0.34
            mid_x = 842.0 + (mid_y - 445.0) * 0.42
            shapes.append(_seg(645, 445, mid_x, mid_y, col, 3.2))
            shapes.extend(_arrow(mid_x, mid_y, 1260, end_y, col, 3.4))
            texts.append(_lbl(lab, 1278, end_y - 16, 22, col, 240))
        texts.append(_lbl("Glass Prism", 690, 668, 24, "chalk", 220))
        texts.append(_lbl("Violet bends MOST (shortest wavelength)\nRed bends LEAST (longest wavelength)", 470, 126, 24, "amber", 660))

    elif key == "plant_cell":
        title = "Plant Cell (Schematic)"
        # Outer cell wall + inner plasma membrane
        shapes.append({"kind": "rect", "x": 360, "y": 190, "w": 840, "h": 540, "color": "green", "width": 5.5})
        shapes.append({"kind": "rect", "x": 388, "y": 218, "w": 784, "h": 484, "color": "chalk", "width": 2.6})
        # Large central vacuole
        shapes.append({"kind": "ellipse", "x": 580, "y": 310, "w": 430, "h": 290, "color": "blue", "width": 3.8})
        # Nucleus
        shapes.append({"kind": "circle", "x": 420, "y": 265, "w": 135, "h": 135, "color": "amber", "width": 4.2})
        shapes.append({"kind": "circle", "x": 462, "y": 307, "w": 50, "h": 50, "color": "red", "width": 3.6})
        # Chloroplasts
        for cx, cy in ((1035, 290), (1070, 440), (1020, 585), (465, 560)):
            shapes.append({"kind": "ellipse", "x": cx - 44, "y": cy - 22, "w": 88, "h": 44, "color": "green", "width": 3.8})
        # Mitochondria
        shapes.append({"kind": "ellipse", "x": 740, "y": 625, "w": 110, "h": 48, "color": "red", "width": 3.6})
        texts.extend([
            _lbl("Cell Wall", 130, 210, 24, "green", 180),
            _lbl("Nucleus", 130, 320, 24, "amber", 180),
            _lbl("Central Vacuole", 660, 438, 24, "blue", 260),
            _lbl("Chloroplast", 1225, 428, 24, "green", 220),
            _lbl("Mitochondria", 1225, 628, 24, "red", 240),
        ])
        shapes.extend([
            _seg(295, 224, 360, 224, "green", 2.2),
            _seg(285, 334, 420, 334, "amber", 2.2),
            _seg(1114, 442, 1218, 442, "green", 2.2),
            _seg(852, 646, 1218, 646, "red", 2.2),
        ])

    return {"title": title, "shapes": shapes, "strokes": strokes, "texts": texts}


def _sanitize_diagram(raw: dict[str, Any], fallback_title: str) -> dict[str, Any]:
    """Validate and clamp Gemini vector diagram JSON strictly into 1600x900 board space."""
    title = str(raw.get("title") or fallback_title).strip()
    shapes: list[dict[str, Any]] = []
    strokes: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []

    for sh in (raw.get("shapes") or [])[:60]:
        if not isinstance(sh, dict):
            continue
        kind = str(sh.get("kind") or "").strip().lower()
        col = _col(sh.get("color"), "chalk")
        width = _clamp(sh.get("width"), 1.5, 9.0, 3.6)
        if kind == "line":
            shapes.append(_seg(
                _clamp(sh.get("x1"), 40, _W - 40, 200),
                _clamp(sh.get("y1"), 70, _H - 40, 200),
                _clamp(sh.get("x2"), 40, _W - 40, 600),
                _clamp(sh.get("y2"), 70, _H - 40, 200),
                col, width,
            ))
        elif kind == "arrow":
            shapes.extend(_arrow(
                _clamp(sh.get("x1"), 40, _W - 40, 200),
                _clamp(sh.get("y1"), 70, _H - 40, 200),
                _clamp(sh.get("x2"), 40, _W - 40, 500),
                _clamp(sh.get("y2"), 70, _H - 40, 200),
                col, width,
            ))
        elif kind == "dashed":
            shapes.extend(_dashed(
                _clamp(sh.get("x1"), 40, _W - 40, 200),
                _clamp(sh.get("y1"), 70, _H - 40, 200),
                _clamp(sh.get("x2"), 40, _W - 40, 500),
                _clamp(sh.get("y2"), 70, _H - 40, 200),
                col, min(width, 3.0),
            ))
        elif kind in ("rect", "circle", "ellipse", "triangle"):
            w = _clamp(sh.get("w"), 8, _W - 120, 120)
            h = _clamp(sh.get("h"), 8, _H - 140, w if kind == "circle" else 80)
            if kind == "circle":
                h = w
            x = _clamp(sh.get("x"), 40, _W - 40 - w, 400)
            y = _clamp(sh.get("y"), 70, _H - 40 - h, 260)
            shapes.append({"kind": kind, "x": round(x, 1), "y": round(y, 1), "w": round(w, 1), "h": round(h, 1), "color": col, "width": width})

    for cv in (raw.get("curves") or raw.get("strokes") or [])[:24]:
        if not isinstance(cv, dict):
            continue
        pts_raw = cv.get("pts") or []
        pts: list[tuple[float, float]] = []
        for pt in pts_raw[:120]:
            if isinstance(pt, (list, tuple)) and len(pt) >= 2:
                pts.append((_clamp(pt[0], 40, _W - 40, 800), _clamp(pt[1], 70, _H - 40, 450)))
        if len(pts) >= 2:
            strokes.append(_curve(pts, _col(cv.get("color"), "blue"), _clamp(cv.get("width"), 1.8, 8.0, 4.0)))

    for lb in (raw.get("labels") or raw.get("texts") or [])[:32]:
        if not isinstance(lb, dict):
            continue
        t = re.sub(r"[*#`]+", "", str(lb.get("text") or "")).strip()
        if not t:
            continue
        texts.append(_lbl(
            t,
            _clamp(lb.get("x"), 40, _W - 140, 200),
            _clamp(lb.get("y"), 70, _H - 60, 200),
            int(_clamp(lb.get("size"), 16, 36, 22)),
            _col(lb.get("color"), "chalk"),
            _clamp(lb.get("w"), 80, 760, 320),
        ))

    return {"title": title, "shapes": shapes, "strokes": strokes, "texts": texts}


_DIAGRAM_VERBS = (
    "diagram", "draw", "sketch", "ray diagram", "circuit diagram",
    "labeled diagram", "labelled diagram", "visual representation",
    "schematic", "graph of", "plot the graph", "figure of", "flow chart", "flowchart",
)


def is_diagram_request(topic: str, content: str = "") -> bool:
    """True when the user/LLM clearly wants a drawn chalkboard diagram, not text notes."""
    blob = f"{topic or ''} {content or ''}".lower()
    if any(k in blob for k in _DIAGRAM_VERBS):
        return True
    return _match_template_key(topic or "") is not None


_REAL_IMAGE_KEYWORDS = (
    "brain", "heart", "human eye", "eye diagram", "ear ", "human ear",
    "kidney", "nephron", "lung", "respiratory", "digestive", "stomach",
    "liver", "intestine", "circulatory", "excretory", "nervous system",
    "neuron", "reflex arc", "skeleton", "skull", "muscle", "tooth",
    "flower", "leaf", "stomata", "amoeba", "hydra", "dna", "chromosome",
    "animal cell", "mitochondria", "chloroplast", "anatomy", "organ",
    "map of", "india map", "world map", "solar system", "volcano",
    "water cycle", "carbon cycle", "nitrogen cycle", "rock cycle",
    "food web", "food chain", "reproductive", "human body",
)


def _prefers_real_image(query: str) -> bool:
    """True for complex organic/anatomy/map diagrams where vector LLM coords look poor."""
    q = f" {(query or '').lower()} "
    return any(k in q for k in _REAL_IMAGE_KEYWORDS)


def fetch_diagram_image(topic: str, timeout: float = 7.0) -> str | None:
    """Search & cache a clean labeled textbook diagram image via installed ddgs + requests."""
    clean = re.sub(r"\b(draw|sketch|diagram|make|show|on|the|board|labeled|labelled|a|an|of)\b", " ", (topic or ""), flags=re.I)
    clean = re.sub(r"\s+", " ", clean).strip() or (topic or "").strip()
    if not clean:
        return None
    query = f"{clean} labeled diagram textbook"

    try:
        from core.paths import data as _data_path
        cache_dir = Path(_data_path("board_lessons")) / "_images"
    except Exception:
        cache_dir = Path(tempfile.gettempdir()) / "jarvis_board_images"
    cache_dir.mkdir(parents=True, exist_ok=True)
    digest = hashlib.sha1(query.lower().encode("utf-8")).hexdigest()[:14]
    cached = cache_dir / f"diag_{digest}.png"
    if cached.is_file() and cached.stat().st_size > 4096:
        return str(cached)

    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS
        import requests
        from PIL import Image

        with DDGS() as ddgs:
            results = list(ddgs.images(query, max_results=10))
        _WATERMARKED = ("dreamstime", "shutterstock", "istockphoto", "gettyimages", "alamy", "123rf", "depositphotos", "vecteezy", "freepik")
        # Prefer clean educational / non-watermarked sources first
        ordered = sorted(
            results,
            key=lambda it: (1 if any(w in str(it.get("image") or "").lower() for w in _WATERMARKED) else 0),
        )
        headers = {"User-Agent": "Mozilla/5.0"}
        for item in ordered:
            url = str(item.get("image") or "").strip()
            if not url or url.lower().endswith(".svg"):
                continue
            try:
                resp = requests.get(url, headers=headers, timeout=timeout)
                if resp.status_code != 200 or len(resp.content) > 6_000_000 or len(resp.content) < 4096:
                    continue
                ct = str(resp.headers.get("Content-Type") or "").lower()
                if "svg" in ct or "html" in ct:
                    continue
                with Image.open(io.BytesIO(resp.content)) as im:
                    w, h = im.size
                    if w < 320 or h < 220 or w / max(1, h) > 3.2 or h / max(1, w) > 2.4:
                        continue
                    im.convert("RGBA").save(cached, format="PNG")
                return str(cached)
            except Exception:
                continue
    except Exception as exc:
        print(f"[board_diagrams] diagram image search failed: {exc}")
    return None


def get_diagram(topic: str, context: str = "", prefer_ai: bool = False) -> dict[str, Any] | None:
    """Return a verified diagram dict (curated chalk vector, real textbook image, or Gemini vector)."""
    clean_topic = (topic or "").strip()
    if not clean_topic:
        return None

    # 1) Curated instant classroom vector bank (100% accurate, drawn live in chalk, works offline)
    if not prefer_ai:
        hit = _match_template_key(clean_topic)
        if hit is not None:
            kind, key = hit
            if kind == "extra":
                return _build_extra_diagram(key)
            from gui.board_templates import build_template
            tpl = build_template(key)
            return {
                "title": clean_topic.title(),
                "shapes": list(tpl.get("shapes") or []),
                "strokes": list(tpl.get("strokes") or []),
                "texts": list(tpl.get("texts") or []),
            }

    # 2) Real textbook diagram image for complex anatomy/biology/geography (NO potato drawings!)
    if not prefer_ai and _prefers_real_image(clean_topic):
        img_path = fetch_diagram_image(clean_topic)
        if img_path:
            title = re.sub(r"^(draw|sketch|show)\s+(a|an|the)?\s*", "", clean_topic, flags=re.I).strip().title()
            return {
                "title": title or clean_topic.title(),
                "image_path": img_path,
                "shapes": [],
                "strokes": [],
                "texts": [],
            }

    # 3) Dynamic Gemini vector diagram generator for geometric/schematic/flowchart diagrams
    try:
        from core import gemini
        prompt = (
            f"Design a clear, scientifically & mathematically accurate chalkboard vector diagram for: '{clean_topic}'.\n"
            f"Extra teacher context: {context}\n"
            "Canvas coordinates: x from 120 to 1480, y from 130 to 820 (1600x900 landscape chalkboard).\n"
            "Keep shapes spacious, centered, clean, and NEVER overlap labels with lines or other labels.\n"
            "Allowed colors ONLY: 'chalk' (white), 'blue', 'green', 'amber', 'red'.\n"
            "Return STRICT JSON with:\n"
            "{\n"
            '  "title": "Short Diagram Title",\n'
            '  "shapes": [\n'
            '    {"kind": "line"|"arrow"|"dashed", "x1": num, "y1": num, "x2": num, "y2": num, "color": str, "width": 3.5},\n'
            '    {"kind": "rect"|"circle"|"ellipse"|"triangle", "x": num, "y": num, "w": num, "h": num, "color": str, "width": 4.0}\n'
            "  ],\n"
            '  "curves": [{"pts": [[x, y], ...], "color": str, "width": 4.0}],\n'
            '  "labels": [{"text": "clean label (no markdown/emojis)", "x": num, "y": num, "size": 22, "color": str}]\n'
            "}\n"
            "Aim for 8-28 crisp primitives + 4-10 clear labels so it looks like a master teacher drew it."
        )
        resp = gemini.as_json(prompt, tier=gemini.FAST, timeout_ms=25000)
        if isinstance(resp, dict):
            spec = _sanitize_diagram(resp, clean_topic.title())
            if spec["shapes"] or spec["strokes"]:
                return spec
    except Exception as exc:
        print(f"[board_diagrams] Gemini diagram generation failed: {exc}")

    # 4) Final fallback: try fetching a real labeled textbook diagram image
    img_path = fetch_diagram_image(clean_topic)
    if img_path:
        return {
            "title": clean_topic.title(),
            "image_path": img_path,
            "shapes": [],
            "strokes": [],
            "texts": [],
        }

    return None
