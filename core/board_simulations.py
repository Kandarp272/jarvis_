"""core/board_simulations.py — Live interactive math & optics simulation models.

Pure Python (zero Qt, zero hardcoded hex literals). Produces crisp vector
geometry in logical 1600x900 Smart Blackboard coordinates plus live readouts so
teachers and students can drag sliders (a, b, c on a parabola; u, f on a concave
mirror) and watch equations, roots, vertices, rays, and images morph at 60 fps.
"""
from __future__ import annotations

import math
from typing import Any

_W, _H = 1600.0, 900.0


def _fmt_num(val: float, digits: int = 2) -> str:
    if not math.isfinite(val):
        return "∞"
    if abs(val) < 1e-9:
        val = 0.0
    s = f"{val:.{digits}f}".rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def format_quadratic(a: float, b: float, c: float) -> str:
    """Format y = ax^2 + bx + c cleanly with natural signs."""
    terms: list[str] = []
    if abs(a) >= 1e-6:
        if abs(a - 1.0) < 1e-6:
            terms.append("x^2")
        elif abs(a + 1.0) < 1e-6:
            terms.append("-x^2")
        else:
            terms.append(f"{_fmt_num(a, 1)}x^2")
    if abs(b) >= 1e-6:
        mag = "" if abs(abs(b) - 1.0) < 1e-6 else _fmt_num(abs(b), 1)
        if not terms:
            terms.append(f"{'-' if b < 0 else ''}{mag}x")
        else:
            terms.append(f"{'- ' if b < 0 else '+ '}{mag}x")
    if abs(c) >= 1e-6 or not terms:
        if not terms:
            terms.append(_fmt_num(c, 1))
        else:
            terms.append(f"{'- ' if c < 0 else '+ '}{_fmt_num(abs(c), 1)}")
    return "y = " + " ".join(terms)


def parabola_state(a: float = 1.0, b: float = -5.0, c: float = 6.0) -> dict[str, Any]:
    """Compute live parabola geometry, roots, vertex, and discriminant readouts."""
    a = max(-4.0, min(4.0, float(a)))
    b = max(-10.0, min(10.0, float(b)))
    c = max(-10.0, min(10.0, float(c)))

    ox, oy = 800.0, 500.0
    sx, sy = 76.0, 42.0  # 1 unit x = 76px, 1 unit y = 42px

    shapes: list[dict[str, Any]] = []
    strokes: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []

    # Axes + subtle integer ticks
    shapes.extend([
        {"kind": "line", "x1": 160.0, "y1": oy, "x2": 1440.0, "y2": oy, "color": "chalk", "width": 3.0},
        {"kind": "line", "x1": 1424.0, "y1": oy - 9.0, "x2": 1440.0, "y2": oy, "color": "chalk", "width": 3.0},
        {"kind": "line", "x1": 1424.0, "y1": oy + 9.0, "x2": 1440.0, "y2": oy, "color": "chalk", "width": 3.0},
        {"kind": "line", "x1": ox, "y1": 810.0, "x2": ox, "y2": 115.0, "color": "chalk", "width": 3.0},
        {"kind": "line", "x1": ox - 9.0, "y1": 131.0, "x2": ox, "y2": 115.0, "color": "chalk", "width": 3.0},
        {"kind": "line", "x1": ox + 9.0, "y1": 131.0, "x2": ox, "y2": 115.0, "color": "chalk", "width": 3.0},
    ])
    for k in range(-8, 9):
        if k == 0:
            continue
        tx = ox + k * sx
        if 190.0 <= tx <= 1410.0:
            shapes.append({"kind": "line", "x1": tx, "y1": oy - 6.0, "x2": tx, "y2": oy + 6.0, "color": "chalk", "width": 1.6})
            if k % 2 == 0:
                texts.append({"text": str(k), "x": tx - 10.0, "y": oy + 10.0, "w": 42.0, "size": 16, "color": "chalk", "handwritten": False, "is_ai": False})
    for k in range(-6, 9):
        if k == 0:
            continue
        ty = oy - k * sy
        if 135.0 <= ty <= 795.0:
            shapes.append({"kind": "line", "x1": ox - 6.0, "y1": ty, "x2": ox + 6.0, "y2": ty, "color": "chalk", "width": 1.6})
    texts.extend([
        {"text": "x", "x": 1448.0, "y": oy - 16.0, "w": 40.0, "size": 22, "color": "blue", "handwritten": True, "is_ai": False},
        {"text": "y", "x": ox + 14.0, "y": 100.0, "w": 40.0, "size": 22, "color": "blue", "handwritten": True, "is_ai": False},
    ])

    # Curve points split cleanly when leaving canvas viewport
    cur_pts: list[list[float]] = []
    for step in range(-180, 181):
        xv = step * 0.05
        yv = a * xv * xv + b * xv + c
        px, py = ox + xv * sx, oy - yv * sy
        if 160.0 <= px <= 1440.0 and 115.0 <= py <= 810.0:
            cur_pts.append([round(px, 1), round(py, 1)])
        else:
            if len(cur_pts) >= 2:
                strokes.append({"pts": cur_pts, "color": "blue", "width": 5.0, "alpha": 1.0, "brush": "pen"})
            cur_pts = []
    if len(cur_pts) >= 2:
        strokes.append({"pts": cur_pts, "color": "blue", "width": 5.0, "alpha": 1.0, "brush": "pen"})

    # y-intercept (0, c)
    py_int = oy - c * sy
    if 115.0 <= py_int <= 810.0:
        shapes.append({"kind": "circle", "x": ox - 7.0, "y": py_int - 7.0, "w": 14.0, "h": 14.0, "color": "green", "width": 4.0})
        texts.append({"text": f"(0, {_fmt_num(c, 1)})", "x": ox + 14.0, "y": py_int - 18.0, "w": 120.0, "size": 18, "color": "green", "handwritten": True, "is_ai": False})

    # Discriminant, roots & vertex
    roots: list[float] = []
    vertex: tuple[float, float] | None = None
    disc: float | None = None
    nature = "Linear (a = 0 — not quadratic!)"

    if abs(a) < 1e-6:
        if abs(b) >= 1e-6:
            r = -c / b
            roots = [r]
            nature = f"Linear line · x-intercept at {_fmt_num(r)}"
        else:
            nature = "Constant horizontal line"
    else:
        disc = b * b - 4.0 * a * c
        vx = -b / (2.0 * a)
        vy = a * vx * vx + b * vx + c
        vertex = (vx, vy)
        # Dashed axis of symmetry through vertex
        vpx = ox + vx * sx
        if 170.0 <= vpx <= 1430.0:
            for yy in range(130, 790, 34):
                shapes.append({"kind": "line", "x1": vpx, "y1": float(yy), "x2": vpx, "y2": float(yy + 18), "color": "amber", "width": 2.0})
        vpy = oy - vy * sy
        if 160.0 <= vpx <= 1440.0 and 115.0 <= vpy <= 810.0:
            shapes.append({"kind": "circle", "x": vpx - 8.0, "y": vpy - 8.0, "w": 16.0, "h": 16.0, "color": "red", "width": 4.0})
            # Keep Vertex label clear of x-intercept labels (x=2, x=3) when vertex sits close to the x-axis.
            v_dy = 56.0 if (a > 0 and abs(vy) < 1.4) else (22.0 if a > 0 else -42.0)
            texts.append({
                "text": f"Vertex ({_fmt_num(vx)}, {_fmt_num(vy)})",
                "x": min(1240.0, max(160.0, vpx - 58.0)),
                "y": min(770.0, max(125.0, vpy + v_dy)),
                "w": 260.0, "size": 19, "color": "red", "handwritten": True, "is_ai": False,
            })

        if disc > 1e-6:
            sd = math.sqrt(disc)
            roots = sorted([(-b - sd) / (2.0 * a), (-b + sd) / (2.0 * a)])
            nature = "D > 0 : 2 distinct real roots"
        elif abs(disc) <= 1e-6:
            roots = [vx]
            nature = "D = 0 : 2 equal real roots (tangent!)"
        else:
            nature = "D < 0 : No real roots (misses x-axis)"

    for rx in roots:
        rpx = ox + rx * sx
        if 160.0 <= rpx <= 1440.0:
            shapes.append({"kind": "circle", "x": rpx - 8.0, "y": oy - 8.0, "w": 16.0, "h": 16.0, "color": "amber", "width": 4.2})
            texts.append({
                "text": f"x={_fmt_num(rx)}",
                "x": max(150.0, min(1330.0, rpx - 32.0)),
                "y": oy + 26.0,
                "w": 120.0, "size": 18, "color": "amber", "handwritten": True, "is_ai": False,
            })

    eq = format_quadratic(a, b, c)
    readout = (
        f"{eq}\n"
        f"D = b^2 - 4ac = {_fmt_num(disc) if disc is not None else 'n/a'}\n"
        f"{nature}"
    )
    if roots:
        readout += "\nRoots: " + ", ".join(_fmt_num(r) for r in roots)
    if vertex is not None:
        opening = "Opens UP (a > 0)" if a > 0 else "Opens DOWN (a < 0)"
        readout += f"\n{opening} · Vertex ({_fmt_num(vertex[0])}, {_fmt_num(vertex[1])})"

    texts.append({
        "text": readout, "x": 68.0, "y": 54.0, "w": 560.0,
        "size": 21, "color": "chalk", "handwritten": True, "is_ai": True,
    })

    return {
        "kind": "parabola",
        "title": f"Interactive Parabola: {eq}",
        "params": {"a": round(a, 2), "b": round(b, 2), "c": round(c, 2)},
        "equation": eq,
        "discriminant": None if disc is None else round(disc, 3),
        "roots": [round(r, 3) for r in roots],
        "vertex": None if vertex is None else [round(vertex[0], 3), round(vertex[1], 3)],
        "nature": nature,
        "readout": readout,
        "shapes": shapes,
        "strokes": strokes,
        "texts": texts,
    }


def concave_mirror_state(u_cm: float = 36.0, f_cm: float = 15.0) -> dict[str, Any]:
    """Live concave mirror ray diagram using the exact spherical mirror formula.

    Inputs are positive magnitudes in cm (Grade 10 friendly); internally uses
    New Cartesian signs (f < 0, u < 0).
    """
    f_mag = max(8.0, min(28.0, float(f_cm)))
    u_mag = max(4.0, min(65.0, float(u_cm)))
    f_signed = -f_mag
    u_signed = -u_mag

    px_per_cm = 14.0
    pole_x, axis_y = 1040.0, 480.0
    mirror_r_px = 2.0 * f_mag * px_per_cm
    cx = pole_x - mirror_r_px

    shapes: list[dict[str, Any]] = []
    strokes: list[dict[str, Any]] = []
    texts: list[dict[str, Any]] = []

    # Principal axis
    shapes.append({"kind": "line", "x1": 90.0, "y1": axis_y, "x2": 1520.0, "y2": axis_y, "color": "chalk", "width": 2.6})

    # Concave mirror arc (paraxial visual arc centered at C)
    half_ang = 30.0
    arc_pts = [
        [round(cx + mirror_r_px * math.cos(math.radians(deg)), 1), round(axis_y + mirror_r_px * math.sin(math.radians(deg)), 1)]
        for deg in range(-int(half_ang), int(half_ang) + 1, 2)
    ]
    strokes.append({"pts": arc_pts, "color": "blue", "width": 5.5, "alpha": 1.0, "brush": "pen"})
    for i in range(0, len(arc_pts), 4):
        mx, my = arc_pts[i]
        shapes.append({"kind": "line", "x1": mx, "y1": my, "x2": mx + 14.0, "y2": my - 8.0, "color": "chalk", "width": 1.6})

    # Pole P, Focus F, Center C
    fx = pole_x - f_mag * px_per_cm
    for xpt, label in ((pole_x, "P"), (fx, "F"), (cx, "C")):
        if 95.0 <= xpt <= 1500.0:
            shapes.append({"kind": "circle", "x": xpt - 5.0, "y": axis_y - 5.0, "w": 10.0, "h": 10.0, "color": "amber", "width": 3.5})
            texts.append({"text": label, "x": xpt - 8.0, "y": axis_y + 18.0, "w": 44.0, "size": 21, "color": "amber", "handwritten": True, "is_ai": False})

    # Object arrow AB
    obj_h = 118.0
    obj_x = max(110.0, pole_x - u_mag * px_per_cm)
    obj_tip_y = axis_y - obj_h
    shapes.extend([
        {"kind": "line", "x1": obj_x, "y1": axis_y, "x2": obj_x, "y2": obj_tip_y, "color": "green", "width": 4.8},
        {"kind": "line", "x1": obj_x - 10.0, "y1": obj_tip_y + 16.0, "x2": obj_x, "y2": obj_tip_y, "color": "green", "width": 4.0},
        {"kind": "line", "x1": obj_x + 10.0, "y1": obj_tip_y + 16.0, "x2": obj_x, "y2": obj_tip_y, "color": "green", "width": 4.0},
    ])
    texts.append({"text": "Object", "x": obj_x - 30.0, "y": obj_tip_y - 32.0, "w": 90.0, "size": 19, "color": "green", "handwritten": True, "is_ai": False})

    # Ray 1: parallel to axis -> strikes mirror at (pole_x, obj_tip_y) -> reflects through F
    shapes.append({"kind": "line", "x1": obj_x, "y1": obj_tip_y, "x2": pole_x, "y2": obj_tip_y, "color": "amber", "width": 3.0})
    # Ray 2: toward pole P -> reflects symmetrically at same angle below axis
    shapes.append({"kind": "line", "x1": obj_x, "y1": obj_tip_y, "x2": pole_x, "y2": axis_y, "color": "red", "width": 2.8})

    denom = (1.0 / f_signed) - (1.0 / u_signed)
    if abs(denom) < 1e-4:
        v_signed = math.inf
        mag = math.inf
        nature = "At infinity (parallel reflected rays!)"
        img_summary = "v = infinity · Real & highly magnified"
        # Draw parallel reflected rays
        slope1 = (axis_y - obj_tip_y) / max(1.0, fx - pole_x)
        shapes.append({"kind": "line", "x1": pole_x, "y1": obj_tip_y, "x2": 180.0, "y2": obj_tip_y + slope1 * (180.0 - pole_x), "color": "amber", "width": 2.8})
        slope2 = (axis_y - obj_tip_y) / max(1.0, pole_x - obj_x)
        shapes.append({"kind": "line", "x1": pole_x, "y1": axis_y, "x2": 180.0, "y2": axis_y + slope2 * (pole_x - 180.0), "color": "red", "width": 2.8})
    else:
        v_signed = 1.0 / denom
        mag = -v_signed / u_signed
        img_x = pole_x + v_signed * px_per_cm
        img_tip_y = axis_y - obj_h * mag  # negative mag -> below axis (inverted)
        draw_ix = max(110.0, min(1490.0, img_x))
        draw_iy = max(105.0, min(795.0, img_tip_y))
        shapes.append({"kind": "line", "x1": pole_x, "y1": obj_tip_y, "x2": draw_ix, "y2": draw_iy, "color": "amber", "width": 2.8})
        shapes.append({"kind": "line", "x1": pole_x, "y1": axis_y, "x2": draw_ix, "y2": draw_iy, "color": "red", "width": 2.6})
        if v_signed < 0:
            # Real inverted image in front of mirror
            size_lbl = "Diminished" if abs(mag) < 0.94 else ("Same size" if abs(mag) <= 1.06 else "Magnified")
            nature = f"Real, Inverted & {size_lbl}"
            arrow_dir = -16.0 if draw_iy > axis_y else 16.0
            shapes.extend([
                {"kind": "line", "x1": draw_ix, "y1": axis_y, "x2": draw_ix, "y2": draw_iy, "color": "green", "width": 4.4},
                {"kind": "line", "x1": draw_ix - 9.0, "y1": draw_iy + arrow_dir, "x2": draw_ix, "y2": draw_iy, "color": "green", "width": 3.8},
                {"kind": "line", "x1": draw_ix + 9.0, "y1": draw_iy + arrow_dir, "x2": draw_ix, "y2": draw_iy, "color": "green", "width": 3.8},
            ])
            texts.append({"text": "Image (Real)", "x": draw_ix - 56.0, "y": min(780.0, draw_iy + 12.0), "w": 150.0, "size": 19, "color": "green", "handwritten": True, "is_ai": False})
        else:
            # Virtual erect magnified image behind mirror
            nature = "Virtual, Erect & Magnified (behind mirror!)"
            for yy in range(int(draw_iy), int(axis_y), 22):
                shapes.append({"kind": "line", "x1": draw_ix, "y1": float(yy), "x2": draw_ix, "y2": float(min(axis_y, yy + 12)), "color": "green", "width": 4.2})
            shapes.extend([
                {"kind": "line", "x1": draw_ix - 9.0, "y1": draw_iy + 15.0, "x2": draw_ix, "y2": draw_iy, "color": "green", "width": 3.8},
                {"kind": "line", "x1": draw_ix + 9.0, "y1": draw_iy + 15.0, "x2": draw_ix, "y2": draw_iy, "color": "green", "width": 3.8},
            ])
            texts.append({"text": "Image (Virtual)", "x": draw_ix - 58.0, "y": max(92.0, draw_iy - 34.0), "w": 170.0, "size": 19, "color": "green", "handwritten": True, "is_ai": False})
        img_summary = f"v = {_fmt_num(v_signed, 1)} cm  ·  m = {_fmt_num(mag, 2)}"

    readout = (
        f"Concave Mirror Lab:  1/f = 1/v + 1/u\n"
        f"f = -{_fmt_num(f_mag, 1)} cm  ·  u = -{_fmt_num(u_mag, 1)} cm\n"
        f"{img_summary}\n"
        f"{nature}"
    )
    texts.append({
        "text": readout, "x": 68.0, "y": 54.0, "w": 680.0,
        "size": 21, "color": "chalk", "handwritten": True, "is_ai": True,
    })

    return {
        "kind": "concave_mirror",
        "title": "Interactive Concave Mirror Lab",
        "params": {"u": round(u_mag, 1), "f": round(f_mag, 1)},
        "v_cm": None if not math.isfinite(v_signed) else round(v_signed, 2),
        "magnification": None if not math.isfinite(mag) else round(mag, 2),
        "nature": nature,
        "readout": readout,
        "shapes": shapes,
        "strokes": strokes,
        "texts": texts,
    }
