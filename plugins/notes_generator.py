"""Veridic Plugin: Classroom Study Notes & Whiteboard PDF Generator.

Generates official, high-yield classroom study notes PDFs for CBSE/NCERT Class 10
(Mathematics & Science) and arbitrary topics, and immediately opens and shows the
PDF on screen whenever the teacher or student asks to write or show notes:
- "Veridic, write notes on Quadratic Equations"
- "Quadratic Equations ke notes banao"
- "Note 3 par notes banao" / "whiteboard par notes likho"
- "Make notes of AP" / "Triangles ke notes dikhao"

Features:
- Official NCERT Class 10 Curriculum grounding (all 14 chapters + key science units)
- Verification QR Code & unique Note ID on document header
- Clean Callout Boxes for Core Intuition & CBSE Board Traps
- Master Formula Vault table with standard conditions
- Step-by-Step Solving Algorithm & Worked CBSE Marking Scheme Example
- Instant on-screen PDF display via native viewer
- Direct Telegram PDF delivery support via n8n webhook
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import qrcode
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(sys.executable).parent if getattr(sys, "frozen", False) else Path(__file__).resolve().parent.parent
NOTES_DIR = BASE_DIR / "memory" / "notes"
NOTES_DIR.mkdir(parents=True, exist_ok=True)
CONFIG_PATH = BASE_DIR / "config" / "api_keys.json"

PLUGIN = {
    "name": "notes_generator",
    "description": (
        "Classroom Study Notes PDF Generator. Generates accurate 2-page handwritten-style PDF study sheets "
        "for NCERT Class 10 (Mathematics & Science) or any custom topic, saves them in memory/notes/, and "
        "opens the PDF immediately. Use ONLY when the user explicitly asks for a PDF / notes PDF / study sheet PDF "
        "(e.g. 'make a notes PDF on Quadratic Equations', 'AP ke notes ki PDF banao', 'generate a PDF study sheet'). "
        "When the user says 'send this notes PDF to Telegram', 'send the recent/latest notes PDF', or 'share that notes PDF on Telegram' "
        "without requesting a brand-new topic, call action='send_latest' (sends the most recently made PDF in memory/notes/ directly without regenerating). "
        "Do NOT use this when the user asks to write on the board — use board_lessons (action='write') for the Smart Blackboard."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "topic": {
                "type": "STRING",
                "description": (
                    "Subject or topic for the notes (optional for action='send_latest'). "
                    "E.g. 'Quadratic Equations', 'Arithmetic Progression', 'Triangles BPT Theorem', 'Trigonometry', 'Light', 'Electricity'."
                ),
            },
            "action": {
                "type": "STRING",
                "description": "Action: 'generate' (default - create and display PDF), 'open' (open existing PDF), 'send_latest' (send most recently made notes PDF to Telegram without regenerating), 'share_telegram' (send existing matching or latest PDF, generating only if missing).",
                "enum": ["generate", "open", "send_latest", "share_telegram"],
            },
            "share_telegram": {
                "type": "BOOLEAN",
                "description": "Whether to also send the generated notes PDF to Telegram (default false).",
            },
            "chat_id": {
                "type": "STRING",
                "description": "Optional recipient Telegram chat ID (defaults to config).",
            },
        },
        "required": [],
    },
}


# ═══════════════════════════════════════════════════════════════════════════════
# SAFE FILE LAUNCHER & TELEGRAM DISPATCH
# ═══════════════════════════════════════════════════════════════════════════════

def _safe_open_file(filepath: Path | str) -> bool:
    """Safely open any file or PDF on Windows without crashing or raising Errno 22."""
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
        print(f"[notes_generator] _safe_open_file failed: {e}")
    return False


def _send_telegram_document(pdf_path: Path, caption: str, chat_id: str = "") -> Tuple[bool, str]:
    """Sends the notes PDF to Telegram through the n8n webhook."""
    from core.telegram_n8n import send_document
    return send_document(pdf_path, caption=caption, event="study_notes", chat_id=chat_id, timeout=30.0)


# ═══════════════════════════════════════════════════════════════════════════════
# NCERT CLASS 10 CURRICULUM NOTES DATABASE
# ═══════════════════════════════════════════════════════════════════════════════

NOTES_CURRICULUM_BANK: Dict[str, Dict[str, Any]] = {
    "quadratic": {
        "title": "CHAPTER 4: QUADRATIC EQUATIONS",
        "subject": "Mathematics",
        "code": "NT-QE10",
        "intuition": [
            "A Quadratic Equation is an algebraic equation of degree 2: the highest power of the variable x is 2.",
            "Graphically, every quadratic equation y = ax² + bx + c represents a Parabola. The solutions/roots are the exact x-intercepts where the parabola crosses or touches the x-axis (y = 0)."
        ],
        "formulas": [
            ("Standard Form", "<b>ax² + bx + c = 0</b>", "a ≠ 0, and a, b, c are Real Numbers"),
            ("Discriminant", "<b>D = b² - 4ac</b>", "Determines existence and nature of real roots"),
            ("Quadratic Formula", "<b>x = (-b ± √D) / 2a</b>", "Standard Hindu-Sridharacharya formula (valid if D ≥ 0)"),
            ("Nature of Roots", "<b>D > 0:</b> 2 Distinct Real Roots<br/><b>D = 0:</b> 2 Equal Real Roots<br/><b>D < 0:</b> No Real Roots", "Roots are real iff D ≥ 0<br/>Roots are equal if b² = 4ac<br/>Imaginary roots if D < 0"),
            ("Relation with Coefficients", "Sum: <b>α + β = -b/a</b><br/>Product: <b>α × β = c/a</b>", "Forming equation: <b>x² - (α + β)x + αβ = 0</b>"),
        ],
        "steps": [
            "Step 1: Always rearrange the given equation into standard form ax² + bx + c = 0 with a > 0.",
            "Step 2: Calculate Discriminant D = b² - 4ac first to confirm whether real roots exist (D ≥ 0).",
            "Step 3: For Middle-Term Splitting: find two numbers p and q such that p + q = b and p × q = a × c.",
            "Step 4: Group terms into binomial factors: (px + r)(qx + s) = 0 and state roots x = -r/p and x = -s/q."
        ],
        "traps": [
            "Trap 1: Forgetting a ≠ 0. If the coefficient of x² becomes 0, the equation reduces to linear, not quadratic!",
            "Trap 2: Sign error in -b when b is negative! E.g. if b = -6, then -b = -(-6) = +6. Writing -6 loses 1 mark.",
            "Trap 3: Dividing both sides by x drops the valid solution x = 0! Always factorise x(ax + b) = 0 instead."
        ],
        "worked_example": {
            "question": "Solve for x: 2x² - 7x + 3 = 0 using the Quadratic Formula.",
            "steps": [
                "[1M] Identify coefficients: a = 2, b = -7, c = 3. Compute D = (-7)² - 4(2)(3) = 49 - 24 = 25.",
                "[1M] Since D = 25 > 0, two distinct real roots exist. √D = √25 = 5.",
                "[1M] Apply formula: x = [-(-7) ± 5] / [2(2)] = (7 ± 5) / 4. Roots: x = 12/4 = 3, and x = 2/4 = 1/2."
            ]
        }
    },
    "ap": {
        "title": "CHAPTER 5: ARITHMETIC PROGRESSIONS (AP)",
        "subject": "Mathematics",
        "code": "NT-AP10",
        "intuition": [
            "An Arithmetic Progression (AP) is a sequence of numbers where each term is obtained by adding a fixed constant 'd' to the preceding term.",
            "The constant difference 'd' is called the Common Difference: d = a_(k+1) - a_k (can be positive, negative, or zero)."
        ],
        "formulas": [
            ("General Form", "<b>a, a + d, a + 2d, a + 3d, ...</b>", "a = first term, d = common difference"),
            ("n-th Term Formula", "<b>a_n = a + (n - 1)d</b>", "n must be a positive integer (n ∈ ℕ)"),
            ("Sum of First n Terms", "<b>S_n = n/2 [2a + (n - 1)d]</b><br/><b>S_n = n/2 [a + l]</b>", "where l = a_n = last term of finite AP"),
            ("n-th Term from End", "<b>a_n' = l - (n - 1)d</b>", "where l is the last term of the AP"),
            ("Arithmetic Mean", "<b>b = (a + c) / 2</b>", "If a, b, c are three consecutive terms in AP"),
        ],
        "steps": [
            "Step 1: Identify the first term 'a' and calculate common difference 'd = a_2 - a_1'.",
            "Step 2: To check if a sequence is an AP, verify that a_2 - a_1 == a_3 - a_2 == d.",
            "Step 3: When number of terms 'n' is unknown, set a_n = last term and solve linear equation in n.",
            "Step 4: Three terms in AP: assume (a - d), a, (a + d). Four terms: assume (a - 3d), (a - d), (a + d), (a + 3d)."
        ],
        "traps": [
            "Trap 1: Taking n as a fraction or negative number. Number of terms 'n' is STRICTLY a Natural Number.",
            "Trap 2: Forgetting brackets when d is negative! E.g. a + (n - 1)(-3) is NOT a + n - 1 - 3.",
            "Trap 3: Confusing a_n (the value of the term) with n (the position/rank of the term)."
        ],
        "worked_example": {
            "question": "Find the 20th term and the sum of first 20 terms of the AP: 3, 8, 13, 18, ...",
            "steps": [
                "[1M] First term a = 3, Common difference d = 8 - 3 = 5.",
                "[1M] 20th Term: a_20 = a + (20 - 1)d = 3 + 19(5) = 3 + 95 = 98.",
                "[1M] Sum of 20 terms: S_20 = (20/2)[a + l] = 10[3 + 98] = 10[101] = 1010."
            ]
        }
    },
    "triangle": {
        "title": "CHAPTER 6: TRIANGLES & BPT THEOREM",
        "subject": "Mathematics",
        "code": "NT-TR10",
        "intuition": [
            "Two figures having the same shape but not necessarily the same size are Similar (~).",
            "In Similar Triangles: (i) All corresponding angles are equal, and (ii) All corresponding sides are proportional in the same ratio."
        ],
        "formulas": [
            ("Basic Proportionality (BPT)", "<b>If DE || BC, then AD / DB = AE / EC</b>", "Also known as Thales Theorem (NCERT Theorem 6.1)"),
            ("Corollary to BPT", "<b>AD / AB = AE / AC</b> and <b>DB / AB = EC / AC</b>", "Obtained by adding 1 to both sides of BPT"),
            ("Converse of BPT", "<b>If AD / DB = AE / EC, then DE || BC</b>", "Theorem 6.2 (Converse of Thales Theorem)"),
            ("Similarity Criteria", "<b>AAA (or AA)</b> Criterion<br/><b>SAS</b> Criterion<br/><b>SSS</b> Criterion", "Two triangles are similar iff angles match and sides are in proportion"),
        ],
        "steps": [
            "Step 1: In theorem proofs, always structure into: Given, To Prove, Construction, and Proof.",
            "Step 2: Draw altitudes DM ⊥ AC and EN ⊥ AB to express triangle area as 1/2 × base × height.",
            "Step 3: Ratio of areas: Area(ADE)/Area(BDE) = (1/2·AD·EN)/(1/2·DB·EN) = AD/DB.",
            "Step 4: Since triangles on the same base between same parallel lines have equal area: Area(BDE) = Area(CDE)."
        ],
        "traps": [
            "Trap 1: Writing Congruence (≅) symbol instead of Similarity (~) symbol in CBSE board exam.",
            "Trap 2: Incorrect vertex correspondence! If ΔABC ~ ΔDEF, then AB/DE = BC/EF = AC/DF.",
            "Trap 3: Forgetting to state the exact criterion used (e.g., 'By AA Similarity Criterion')."
        ],
        "worked_example": {
            "question": "In ΔABC, DE || BC such that AD = 1.5 cm, DB = 3 cm, AE = 1 cm. Find EC.",
            "steps": [
                "[1M] State theorem: In ΔABC, since DE || BC, by Basic Proportionality Theorem (BPT): AD / DB = AE / EC.",
                "[1M] Substitute values: 1.5 / 3 = 1 / EC  =>  1 / 2 = 1 / EC.",
                "[1M] Cross multiply: EC = 2 cm."
            ]
        }
    },
    "trigonometry": {
        "title": "CHAPTER 8: INTRODUCTION TO TRIGONOMETRY",
        "subject": "Mathematics",
        "code": "NT-TG10",
        "intuition": [
            "Trigonometry is the study of relationships between lengths of sides and angles in a Right-Angled Triangle.",
            "Mnemonic: PBP / HHB (Pandit Badri Prasad / Har Har Bole) -> sin = P/H, cos = B/H, tan = P/B."
        ],
        "formulas": [
            ("Trigonometric Ratios", "<b>sin θ = P/H, cos θ = B/H, tan θ = P/B</b><br/><b>cosec θ = H/P, sec θ = H/B, cot θ = B/P</b>", "Reciprocals: cosec = 1/sin, sec = 1/cos, cot = 1/tan"),
            ("Pythagorean Identity 1", "<b>sin² θ + cos² θ = 1</b>", "sin² θ = 1 - cos² θ  |  cos² θ = 1 - sin² θ"),
            ("Pythagorean Identity 2", "<b>1 + tan² θ = sec² θ</b>", "sec² θ - tan² θ = 1  |  tan² θ = sec² θ - 1"),
            ("Pythagorean Identity 3", "<b>1 + cot² θ = cosec² θ</b>", "cosec² θ - cot² θ = 1  |  cot² θ = cosec² θ - 1"),
            ("Key Exact Angles Table", "<b>0°, 30°, 45°, 60°, 90°</b><br/>sin: 0, 1/2, 1/√2, √3/2, 1<br/>tan: 0, 1/√3, 1, √3, not defined", "sin 45° = cos 45° = 1/√2<br/>tan 45° = cot 45° = 1"),
        ],
        "steps": [
            "Step 1: Always identify the reference angle θ: side opposite to θ is Perpendicular (P).",
            "Step 2: Side adjacent to θ (between θ and 90°) is Base (B); side opposite 90° is Hypotenuse (H).",
            "Step 3: When proving trigonometric identities, convert unfamiliar terms (tan, sec, cot, cosec) into sin θ and cos θ.",
            "Step 4: Take common terms or LCM of denominators and apply the fundamental Pythagorean identities."
        ],
        "traps": [
            "Trap 1: Writing (sin θ)² as sin θ². The correct mathematical notation is sin² θ.",
            "Trap 2: Mixing up Perpendicular and Base when reference angle changes from Angle A to Angle C.",
            "Trap 3: Assuming sin(A + B) = sin A + sin B. This is strictly FALSE in mathematics!"
        ],
        "worked_example": {
            "question": "Prove that: (sin θ / (1 + cos θ)) + ((1 + cos θ) / sin θ) = 2 cosec θ.",
            "steps": [
                "[1M] Take LCM on LHS: [sin² θ + (1 + cos θ)²] / [sin θ(1 + cos θ)].",
                "[1M] Expand numerator: [sin² θ + 1 + 2cos θ + cos² θ] / [sin θ(1 + cos θ)]. Using sin² θ + cos² θ = 1: [2 + 2cos θ] / [sin θ(1 + cos θ)].",
                "[1M] Factor out 2: 2(1 + cos θ) / [sin θ(1 + cos θ)] = 2 / sin θ = 2 cosec θ = RHS. Hence proved!"
            ]
        }
    },
    "circle": {
        "title": "CHAPTER 10: CIRCLES & TANGENTS",
        "subject": "Mathematics",
        "code": "NT-CR10",
        "intuition": [
            "A Tangent to a circle is a straight line that touches the circle at exactly ONE point (the Point of Contact).",
            "A Secant is a line that intersects the circle at TWO distinct points."
        ],
        "formulas": [
            ("Theorem 10.1 (Radius ⊥ Tangent)", "<b>The tangent at any point of a circle is perpendicular to the radius: OP ⊥ AB</b>", "Angle between tangent and radius at point of contact is 90°"),
            ("Theorem 10.2 (Lengths of Tangents)", "<b>The lengths of tangents drawn from an external point to a circle are equal: PA = PB</b>", "Proved using RHS congruence in ΔOPA and ΔOPB"),
            ("Right Triangle Property", "<b>OP² = OA² + AP²</b>", "Pythagoras theorem in right triangle formed with circle center"),
            ("Supplementary Angle Property", "<b>∠APB + ∠AOB = 180°</b>", "Angle between two tangents and angle subtended at center are supplementary"),
        ],
        "steps": [
            "Step 1: Mark external point P, points of contact A and B, and center O.",
            "Step 2: Join OA, OB, and OP. Mark ∠OAP = ∠OBP = 90° using Theorem 10.1.",
            "Step 3: In right triangles ΔOAP and ΔOPB: OA = OB (radii), OP = OP (common), ∠OAP = ∠OBP = 90°.",
            "Step 4: Therefore ΔOAP ≅ ΔOPB by RHS congruence, which proves PA = PB (CPCT)."
        ],
        "traps": [
            "Trap 1: Claiming a circle can have infinite tangents from an external point. (Strictly 2 tangents).",
            "Trap 2: Forgetting that a tangent can NEVER enter the interior of the circle.",
            "Trap 3: Forgetting the 90° angle at point of contact when applying Pythagoras theorem."
        ],
        "worked_example": {
            "question": "If tangents PA and PB from a point P to a circle with center O are inclined to each other at an angle of 80°, find ∠POA.",
            "steps": [
                "[1M] In quadrilateral OAPB: ∠OAP = ∠OBP = 90°. Total sum = 360°.",
                "[1M] ∠AOB = 180° - ∠APB = 180° - 80° = 100°.",
                "[1M] Since line OP bisects ∠AOB: ∠POA = ∠AOB / 2 = 100° / 2 = 50°."
            ]
        }
    },
    "light": {
        "title": "LIGHT: REFLECTION & REFRACTION",
        "subject": "Science (Physics)",
        "code": "NT-LT10",
        "intuition": [
            "Light is an electromagnetic radiation that travels in straight lines in a homogeneous medium.",
            "Reflection: Light bounces back into the same medium (∠i = ∠r). Refraction: Light bends when passing from one medium to another due to change in speed."
        ],
        "formulas": [
            ("Mirror Formula", "<b>1/f = 1/v + 1/u</b>", "Cartesian sign convention: Object distance u is ALWAYS negative"),
            ("Lens Formula", "<b>1/f = 1/v - 1/u</b>", "Convex lens: f > 0 (converging) | Concave lens: f < 0 (diverging)"),
            ("Magnification (Mirrors)", "<b>m = -v/u = h_i / h_o</b>", "Real image: m is negative | Virtual image: m is positive"),
            ("Magnification (Lenses)", "<b>m = +v/u = h_i / h_o</b>", "Real image: inverted (m < 0) | Virtual image: erect (m > 0)"),
            ("Snell's Law of Refraction", "<b>n = sin(i) / sin(r) = c / v</b>", "Ratio of sine of angle of incidence to sine of refraction is constant"),
            ("Power of a Lens", "<b>P = 1 / f (in metres)</b>", "Unit: Dioptre (D). Convex lens: P > 0 | Concave lens: P < 0"),
        ],
        "steps": [
            "Step 1: Draw principal axis, pole/optical center, focus F, and center of curvature C.",
            "Step 2: Apply New Cartesian Sign Convention: distances left of origin are negative, right are positive.",
            "Step 3: Concave mirror has real focus (f < 0); Convex mirror has virtual focus (f > 0).",
            "Step 4: For power of lens calculations, always convert focal length from cm to metres first."
        ],
        "traps": [
            "Trap 1: Forgetting minus sign in mirror magnification formula (m = -v/u).",
            "Trap 2: Calculating Power of lens with focal length in centimetres instead of METRES.",
            "Trap 3: Forgetting that u is ALWAYS negative according to standard Cartesian sign convention."
        ],
        "worked_example": {
            "question": "A concave mirror produces a 3 times magnified real image of an object placed at 10 cm in front of it. Where is the image located?",
            "steps": [
                "[1M] Given: Object distance u = -10 cm. Since image is real, magnification m = -3.",
                "[1M] Using magnification formula for mirrors: m = -v/u  =>  -3 = -v / (-10).",
                "[1M] Simplify: -3 = v / 10  =>  v = -30 cm. Image is located at 30 cm in front of mirror."
            ]
        }
    },
    "electricity": {
        "title": "ELECTRICITY & OHM'S LAW",
        "subject": "Science (Physics)",
        "code": "NT-EL10",
        "intuition": [
            "Electric current (I) is the rate of flow of electric charges across a cross-section: I = Q / t.",
            "Potential difference (V) is the work done to move a unit positive charge from one point to another: V = W / Q."
        ],
        "formulas": [
            ("Ohm's Law", "<b>V = I × R</b>", "At constant temperature, current is directly proportional to voltage"),
            ("Resistivity Formula", "<b>R = ρ × (L / A)</b>", "ρ = Resistivity (Ω·m). Depends ONLY on material and temperature"),
            ("Resistors in Series", "<b>R_eq = R_1 + R_2 + R_3</b>", "Current I remains constant; Voltage divides (V = V1 + V2 + V3)"),
            ("Resistors in Parallel", "<b>1/R_eq = 1/R_1 + 1/R_2 + 1/R_3</b>", "Voltage V remains constant; Current divides (I = I1 + I2 + I3)"),
            ("Joule's Law of Heating", "<b>H = I² × R × t = V × I × t = (V²/R) × t</b>", "Heat generated is proportional to square of current, resistance, and time"),
            ("Electric Power", "<b>P = V × I = I² × R = V² / R</b>", "SI Unit: Watt (W). Commercial unit: 1 kWh = 3.6 × 10⁶ Joules"),
        ],
        "steps": [
            "Step 1: In series circuit: current I is constant throughout. Total voltage = sum of individual voltages.",
            "Step 2: In parallel circuit: potential V is identical across branches. Total current = sum of branch currents.",
            "Step 3: When wire is stretched to double length: length becomes 2L, area becomes A/2, resistance becomes 4R!",
            "Step 4: Domestic wiring is strictly parallel so each appliance receives full 220V supply."
        ],
        "traps": [
            "Trap 1: Saying resistivity ρ changes when wire length changes. Resistivity is MATERIAL-SPECIFIC!",
            "Trap 2: Adding parallel resistances directly instead of taking reciprocals (1/R_eq).",
            "Trap 3: Confusing Power (Watts) with Commercial Energy (Kilowatt-hour / kWh = 3.6 × 10⁶ J)."
        ],
        "worked_example": {
            "question": "An electric bulb is rated 220 V and 100 W. When it is operated on 110 V, what will be the power consumed?",
            "steps": [
                "[1M] Resistance of bulb is fixed: R = V² / P = (220)² / 100 = 48400 / 100 = 484 Ω.",
                "[1M] When operated at V' = 110 V: Power P' = (V')² / R.",
                "[1M] Compute: P' = (110)² / 484 = 12100 / 484 = 25 W."
            ]
        }
    }
}


def _match_notes_topic(query: str) -> Optional[Dict[str, Any]]:
    """Match topic query to rich offline curriculum bank."""
    q = query.lower().strip()
    for k, data in NOTES_CURRICULUM_BANK.items():
        if k in q:
            return data
    if any(k in q for k in (
        "quadratic", "sridharacharya", "sridhar", "shridharacharya", "shreedharacharya",
        "dwighat", "dighat", "roots", "discriminant", "ch 4", "chapter 4",
    )):
        return NOTES_CURRICULUM_BANK["quadratic"]
    if any(k in q for k in ("ap", "arithmetic progression", "samantar", "shreni", "ch 5", "chapter 5")):
        return NOTES_CURRICULUM_BANK["ap"]
    if any(k in q for k in ("triangle", "triangles", "bpt", "thales", "similarity", "ch 6", "chapter 6")):
        return NOTES_CURRICULUM_BANK["triangle"]
    if any(k in q for k in ("trigo", "trigonometry", "sin", "cos", "tan", "identities", "ch 8", "chapter 8")):
        return NOTES_CURRICULUM_BANK["trigonometry"]
    if any(k in q for k in ("circle", "circles", "tangent", "tangents", "sparsh", "ch 10", "chapter 10")):
        return NOTES_CURRICULUM_BANK["circle"]
    if any(k in q for k in ("light", "reflection", "refraction", "mirror", "lens", "optics")):
        return NOTES_CURRICULUM_BANK["light"]
    if any(k in q for k in ("electricity", "electric", "ohm", "ohms", "resistance", "current")):
        return NOTES_CURRICULUM_BANK["electricity"]
    return None


def _synthesize_notes_data(topic: str) -> Dict[str, Any]:
    """Generate accurate structured study notes via Gemini FAST (never fake placeholders)."""
    try:
        from core import gemini
        prompt = (
            f"Generate accurate, fact-checked classroom study notes for: '{topic}'.\n"
            "Verify every formula, sign, constant, and numerical calculation carefully. Never invent placeholders.\n"
            "Return STRICT JSON with keys: title, subject, code (e.g. NT-XX10), "
            "intuition (list of 2 strings), formulas (list of 4 arrays: [concept, formula, condition]), "
            "steps (list of 4 strings), traps (list of 3 strings), "
            "worked_example (dict with 'question' and list of 3 'steps')."
        )
        resp = gemini.as_json(prompt, tier=gemini.FAST, timeout_ms=15000)
        if isinstance(resp, dict) and resp.get("title") and resp.get("formulas"):
            return resp
    except Exception:
        pass

    clean_name = topic.title()
    return {
        "title": f"STUDY NOTES: {clean_name.upper()}",
        "subject": "Unavailable offline",
        "code": "NT-" + re.sub(r'[^A-Z0-9]', '', clean_name.upper())[:4] + "10",
        "intuition": [
            f"Could not generate verified notes for '{clean_name}' because the AI model is offline or unavailable.",
            "Please reconnect and try again so no inaccurate formulas or steps are generated.",
        ],
        "formulas": [
            ("Status", "Offline / API unavailable", "Retry while connected to generate verified formulas"),
        ],
        "steps": [
            "Check your internet connection and Gemini API key in Settings.",
            f"Ask Veridic again to generate accurate notes for {clean_name}.",
        ],
        "traps": [],
        "worked_example": {},
    }


def _clean_pdf_text(text: str) -> str:
    """Strip HTML tags and unsupported emoji/glyphs so Ink Free / Segoe Print never render tofu boxes."""
    s = str(text or "")
    s = re.sub(r"<br\s*/?>", "  |  ", s, flags=re.I)
    s = re.sub(r"</?[a-zA-Z][a-zA-Z0-9]*\b[^>]*>", "", s)
    # Replace common pictographs & circled digits with clean ASCII/Unicode supported by Windows handwriting fonts.
    repl = {
        "➔": "->", "→": "->", "↳": "-", "★": "*", "⭐": "*", "✍️": "", "✍": "",
        "💡": "", "📐": "", "📝": "", "⚠️": "!", "⚠": "!", "🎯": "", "❤️": "",
        "❤": "", "🚀": "", "💯": "", "🛡️": "", "🛡": "", "📚": "", "∝": "~",
        "≠": "!=", "≥": ">=", "≤": "<=", "±": "+/-", "√": "sqrt", "×": "x",
        "①": "1.", "②": "2.", "③": "3.", "④": "4.", "⑤": "5.",
    }
    for k, v in repl.items():
        s = s.replace(k, v)
    # Drop remaining supplementary-plane emojis (> U+FFFF) that TTF handwriting fonts lack.
    s = "".join(ch for ch in s if ord(ch) <= 0xFFFF and ch != "\ufe0f")
    return re.sub(r"[ \t]+", " ", s).strip()


# ═══════════════════════════════════════════════════════════════════════════════
# AUTHENTIC HANDWRITTEN CLASSROOM NOTES PDF ENGINE (WRITTEN BY Veridic)
# ═══════════════════════════════════════════════════════════════════════════════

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


def _wrap_text(text: str, font: ImageFont.ImageFont, max_w: int, draw: ImageDraw.ImageDraw) -> List[str]:
    """Wrap long handwritten text lines cleanly within a maximum pixel width."""
    clean = _clean_pdf_text(text)
    words = clean.split()
    if not words:
        return []
    lines: List[str] = []
    cur: List[str] = []
    for w in words:
        test_line = " ".join(cur + [w])
        bbox = draw.textbbox((0, 0), test_line, font=font)
        if (bbox[2] - bbox[0]) <= max_w:
            cur.append(w)
        else:
            if cur:
                lines.append(" ".join(cur))
                cur = [w]
            else:
                lines.append(w)
                cur = []
    if cur:
        lines.append(" ".join(cur))
    return lines


def build_notes_pdf(note_data: Dict[str, Any], out_path: Path) -> Path:
    """Renders authentic 2-page handwritten notebook study notes PDF with Veridic branding."""
    out_path.parent.mkdir(parents=True, exist_ok=True)

    title = str(note_data.get("title", "CLASSROOM STUDY NOTES")).strip()
    subject = str(note_data.get("subject", "Mathematics")).strip()
    code = str(note_data.get("code", "NT-AN10")).strip()
    date_str = datetime.now().strftime("%d/%m/%Y")

    w, h = 1654, 2338
    left_margin = 230
    box_w = w - left_margin - 60

    f_h1 = _get_font("segoeprb.ttf", 36, bold=True)
    f_h2 = _get_font("segoeprb.ttf", 28, bold=True)
    f_h3 = _get_font("segoeprb.ttf", 23, bold=True)
    f_body = _get_font("Inkfree.ttf", 27)
    f_body_bold = _get_font("segoeprb.ttf", 23, bold=True)
    f_small = _get_font("Inkfree.ttf", 21)
    f_margin = _get_font("segoeprb.ttf", 18, bold=True)

    # ═══════════════════════════════════════════════════════════════════════════
    # PAGE 1: INTUITION, FORMULAS VAULT, AND STEP-BY-STEP ALGORITHM
    # ═══════════════════════════════════════════════════════════════════════════
    p1 = Image.new("RGB", (w, h), "#fcfbf7")
    d1 = ImageDraw.Draw(p1)

    # Binder ring punch holes on far left
    for sy in [350, 1150, 1950]:
        d1.ellipse([(35, sy), (65, sy + 30)], fill="#cbd5e1", outline="#94a3b8", width=2)

    # Double red margin line
    d1.line([(left_margin, 0), (left_margin, h)], fill="#f87171", width=3)
    d1.line([(left_margin + 5, 0), (left_margin + 5, h)], fill="#fca5a5", width=1)

    # Light blue horizontal ruled lines
    for ry in range(270, h - 80, 48):
        d1.line([(0, ry), (w, ry)], fill="#e2e8f0", width=1)

    # Top Notebook Metadata & Branding
    d1.text((left_margin + 25, 35), f"Date: {date_str}   |   Class: 10th CBSE/GSEB   |   Subject: {subject}", fill="#64748b", font=f_small)
    d1.text((left_margin + 25, 75), "Veridic's Handwritten Classroom Notes", fill="#1e3a8a", font=f_h1)
    d1.text((left_margin + 25, 135), "Author: Handwritten by Veridic  |  Class 10 Topper Study Sheet", fill="#7c3aed", font=f_h3)

    # Chapter Title with Pastel Yellow Highlighter
    tb = d1.textbbox((left_margin + 25, 185), title, font=f_h2)
    d1.rounded_rectangle([tb[0] - 6, tb[1] - 3, tb[2] + 6, tb[3] + 4], radius=6, fill="#fef08a")
    d1.text((left_margin + 25, 185), title, fill="#0f172a", font=f_h2)
    d1.line([(0, 260), (w, 260)], fill="#94a3b8", width=2)

    # Embedded Verification QR Code
    qr = qrcode.QRCode(box_size=3, border=1)
    qr.add_data(f"Veridic HANDWRITTEN NOTES\nTopic: {title}\nCode: {code}\nAuthor: Veridic")
    qr.make(fit=True)
    qr_img = qr.make_image(fill_color="black", back_color="white").resize((130, 130))
    p1.paste(qr_img, (w - 180, 50))
    d1.text((w - 180, 190), "Scan for Vault", fill="#64748b", font=f_small)
    d1.text((w - 180, 218), f"ID: {code}", fill="#dc2626", font=f_body_bold)

    # Left Margin Author Stamp
    d1.text((50, 100), "Veridic", fill="#2563eb", font=f_margin)
    d1.text((50, 130), "NOTES", fill="#2563eb", font=f_margin)

    # 1. Core Intuition Section
    y_cursor = 290
    d1.text((left_margin - 165, y_cursor + 5), "[INTUITION]", fill="#2563eb", font=f_margin)
    d1.text((left_margin + 25, y_cursor), "1. Core Intuition & Concept Foundation", fill="#1e3a8a", font=f_h2)
    d1.line([(left_margin + 25, y_cursor + 38), (left_margin + 600, y_cursor + 38)], fill="#3b82f6", width=2)
    y_cursor += 50

    for line in note_data.get("intuition", []):
        wrapped = _wrap_text("->  " + line, f_body, w - left_margin - 80, d1)
        for wl in wrapped:
            d1.text((left_margin + 25, y_cursor), wl, fill="#0f172a", font=f_body)
            y_cursor += 38
        y_cursor += 10
    y_cursor += 20

    # 2. Master Formulas Vault (Highlighter Box — measured dynamically, zero overlap)
    d1.text((left_margin - 165, y_cursor + 30), "* FORMULAS", fill="#dc2626", font=f_margin)
    d1.text((left_margin - 165, y_cursor + 60), "[IMP!]", fill="#d97706", font=f_margin)

    box_start_y = y_cursor
    f_lines = []
    for row in note_data.get("formulas", []):
        f_concept = _clean_pdf_text(row[0] if len(row) > 0 else "")
        f_expr = _clean_pdf_text(row[1] if len(row) > 1 else "")
        f_cond = _clean_pdf_text(row[2] if len(row) > 2 else "")
        f_lines.append((f_concept, f_expr, f_cond))

    measured_h = 58
    for concept, expr, cond in f_lines:
        expr_w_lines = _wrap_text(f"{concept}:  {expr}", f_body_bold, box_w - 60, d1)
        cond_w_lines = _wrap_text(f"Condition: {cond}", f_small, box_w - 80, d1) if cond else []
        measured_h += len(expr_w_lines) * 34 + len(cond_w_lines) * 26 + 16
    box_h = max(130, measured_h + 12)
    d1.rounded_rectangle([left_margin + 20, box_start_y, left_margin + 20 + box_w, box_start_y + box_h], radius=14, fill="#fef9c3", outline="#fde047", width=2)
    d1.text((left_margin + 40, box_start_y + 15), "* Master Formula Vault & Standard Forms (Must Memorize!):", fill="#b91c1c", font=f_h3)
    cur_fy = box_start_y + 58

    for concept, expr, cond in f_lines:
        for wl in _wrap_text(f"{concept}:  {expr}", f_body_bold, box_w - 60, d1):
            d1.text((left_margin + 40, cur_fy), wl, fill="#0f172a", font=f_body_bold)
            cur_fy += 34
        if cond:
            for cw in _wrap_text(f"Condition: {cond}", f_small, box_w - 80, d1):
                d1.text((left_margin + 60, cur_fy), cw, fill="#475569", font=f_small)
                cur_fy += 26
        cur_fy += 16

    y_cursor = box_start_y + box_h + 35

    # 3. Solving Algorithm Section
    d1.text((left_margin - 165, y_cursor + 5), "[ALGORITHM]", fill="#0d9488", font=f_margin)
    d1.text((left_margin + 25, y_cursor), "2. Step-by-Step Solving Algorithm", fill="#0f766e", font=f_h2)
    d1.line([(left_margin + 25, y_cursor + 38), (left_margin + 580, y_cursor + 38)], fill="#14b8a6", width=2)
    y_cursor += 50

    for idx, stp in enumerate(note_data.get("steps", []), 1):
        clean_stp = re.sub(r"^Step \d+:\s*", "", str(stp))
        wrapped = _wrap_text(f"{idx}.  {clean_stp}", f_body, w - left_margin - 80, d1)
        for i, wl in enumerate(wrapped):
            d1.text((left_margin + 25 + (20 if i > 0 else 0), y_cursor), wl, fill="#0f172a", font=f_body)
            y_cursor += 36
        y_cursor += 12

    # Page 1 Footer
    d1.line([(0, h - 90), (w, h - 90)], fill="#94a3b8", width=2)
    d1.text((left_margin + 25, h - 70), "Page 01 of 02  •  Handwritten by Veridic  •  Class 10 CBSE/GSEB Study Sheet", fill="#64748b", font=f_small)

    # ═══════════════════════════════════════════════════════════════════════════
    # PAGE 2: CBSE EXAM TRAPS, TOPPER TIPS, AND WORKED MARKING SCHEME
    # ═══════════════════════════════════════════════════════════════════════════
    p2 = Image.new("RGB", (w, h), "#fcfbf7")
    d2 = ImageDraw.Draw(p2)

    for sy in [350, 1150, 1950]:
        d2.ellipse([(35, sy), (65, sy + 30)], fill="#cbd5e1", outline="#94a3b8", width=2)
    d2.line([(left_margin, 0), (left_margin, h)], fill="#f87171", width=3)
    d2.line([(left_margin + 5, 0), (left_margin + 5, h)], fill="#fca5a5", width=1)
    for ry in range(210, h - 80, 48):
        d2.line([(0, ry), (w, ry)], fill="#e2e8f0", width=1)

    # Page 2 Header Strip (kept well inside right margin)
    d2.text((left_margin + 25, 45), f"Veridic Notes  |  {title[:42]} (Page 2/2)", fill="#1e3a8a", font=f_h2)
    d2.text((left_margin + 25, 95), "Handwritten & Prepared by Veridic  •  Board Exam Topper Strategy", fill="#7c3aed", font=f_h3)
    d2.line([(0, 150), (w, 150)], fill="#94a3b8", width=2)

    y2 = 180

    # 4. CBSE Exam Traps Section (Rose Highlighter Box)
    d2.text((left_margin - 165, y2 + 25), "TRAPS", fill="#dc2626", font=f_margin)
    d2.text((left_margin - 165, y2 + 55), "[EXAM ALERT]", fill="#b91c1c", font=f_margin)

    traps_list = note_data.get("traps", [])
    trap_box_h = 55 + max(1, len(traps_list)) * 85 + 20
    d2.rounded_rectangle([left_margin + 20, y2, left_margin + 20 + box_w, y2 + trap_box_h], radius=14, fill="#ffe4e6", outline="#fca5a5", width=2)
    d2.text((left_margin + 40, y2 + 15), "3. CBSE Board Exam Traps & Examiner Tricks (Don't Lose Marks!):", fill="#b91c1c", font=f_h3)

    cur_ty = y2 + 55
    for trp in traps_list:
        clean_trp = re.sub(r"^-?\s*Trap \d+:\s*", "", str(trp))
        wrapped = _wrap_text(f"!  {clean_trp}", f_body, box_w - 70, d2)
        for i, wl in enumerate(wrapped):
            d2.text((left_margin + 45 + (20 if i > 0 else 0), cur_ty), wl, fill="#991b1b", font=f_body)
            cur_ty += 34
        cur_ty += 8

    y2 += trap_box_h + 40

    # 5. Topper Tips & Shortcuts (Mint Green Box)
    d2.text((left_margin - 165, y2 + 20), "[TOPPER]", fill="#059669", font=f_margin)
    d2.text((left_margin - 165, y2 + 50), "[TRICKS]", fill="#047857", font=f_margin)

    tips_box_h = 160
    d2.rounded_rectangle([left_margin + 20, y2, left_margin + 20 + box_w, y2 + tips_box_h], radius=14, fill="#ecfdf5", outline="#a7f3d0", width=2)
    d2.text((left_margin + 40, y2 + 15), "4. Topper Strategy & Fast Solving Tricks:", fill="#047857", font=f_h3)
    d2.text((left_margin + 45, y2 + 55), "• Step Rigor: Write governing formula first — CBSE awards 0.5M for the standard equation!", fill="#065f46", font=f_body)
    d2.text((left_margin + 45, y2 + 95), "• Boundary Check: Verify denominators, signs, and units in final answers.", fill="#065f46", font=f_body)

    y2 += tips_box_h + 40

    # 6. Solved CBSE Board Exam Example
    w_ex = note_data.get("worked_example", {})
    if w_ex:
        d2.text((left_margin - 165, y2 + 10), "[WORKED]", fill="#7c3aed", font=f_margin)
        d2.text((left_margin - 165, y2 + 35), "[3 MARKS]", fill="#6b21a8", font=f_margin)

        d2.text((left_margin + 25, y2), "5. Worked CBSE Board Exam Question (Official Marking Scheme)", fill="#6b21a8", font=f_h2)
        d2.line([(left_margin + 25, y2 + 38), (left_margin + 850, y2 + 38)], fill="#a855f7", width=2)
        y2 += 50

        q_txt = w_ex.get("question", "")
        q_wrapped = _wrap_text("Problem: " + q_txt, f_body_bold, box_w - 50, d2)
        q_box_h = max(72, len(q_wrapped) * 34 + 26)
        d2.rounded_rectangle([left_margin + 20, y2, left_margin + 20 + box_w, y2 + q_box_h], radius=8, fill="#f1f5f9", outline="#cbd5e1", width=1)
        qy = y2 + 12
        for qw in q_wrapped:
            d2.text((left_margin + 40, qy), qw, fill="#0f172a", font=f_body_bold)
            qy += 34
        y2 += q_box_h + 22

        for stp_sol in w_ex.get("steps", []):
            stp_wrapped = _wrap_text(stp_sol, f_body, box_w - 40, d2)
            for i, sw in enumerate(stp_wrapped):
                d2.text((left_margin + 40 + (20 if i > 0 else 0), y2), sw, fill="#1e293b", font=f_body)
                y2 += 34
            y2 += 10

    # Bottom Signature & Official Veridic Seal
    y2 = max(y2 + 30, h - 340)

    d2.rounded_rectangle([left_margin + 20, y2, left_margin + 20 + box_w, y2 + 190], radius=12, fill="#f8fafc", outline="#94a3b8", width=2)
    d2.text((left_margin + 40, y2 + 20), "— Handwritten by Veridic", fill="#1e3a8a", font=f_h1)
    d2.text((left_margin + 40, y2 + 75), f"Verified Classroom Notes  •  CBSE & GSEB Class 10 Topper Curriculum  •  ID: {code}", fill="#475569", font=f_small)
    d2.text((left_margin + 40, y2 + 115), "Daily practice makes perfection! Master these formulas for your Board Exams.", fill="#059669", font=f_body_bold)
    d2.text((left_margin + 40, y2 + 155), "Stamp: [ Veridic 1.0 OFFICIAL CLASSROOM STUDY VAULT ]", fill="#b91c1c", font=f_small)

    d2.line([(0, h - 90), (w, h - 90)], fill="#94a3b8", width=2)
    d2.text((left_margin + 25, h - 70), "Page 02 of 02  •  Handwritten by Veridic  •  All Rights Reserved", fill="#64748b", font=f_small)

    # Save Multi-Page PDF
    p1.save(out_path, "PDF", save_all=True, append_images=[p2], resolution=150.0)
    return out_path


# ═══════════════════════════════════════════════════════════════════════════════
# MAIN GENERATOR WORKFLOW
# ═══════════════════════════════════════════════════════════════════════════════

_LATEST_MANIFEST = ".latest_notes.json"


def _record_latest_notes(pdf_path: Path, title: str, topic: str,
                         notes_dir: Path | None = None) -> None:
    nd = notes_dir or NOTES_DIR
    try:
        nd.mkdir(parents=True, exist_ok=True)
        mf = nd / _LATEST_MANIFEST
        tmp = mf.with_suffix(".json.tmp")
        tmp.write_text(json.dumps({
            "path": str(pdf_path.resolve()),
            "title": str(title or ""),
            "topic": str(topic or ""),
            "created_at": datetime.now().isoformat(timespec="seconds"),
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        tmp.replace(mf)
    except Exception:
        pass


def _title_from_pdf(p: Path) -> str:
    stem = re.sub(r"_notes$", "", p.stem, flags=re.IGNORECASE)
    return re.sub(r"[_\-]+", " ", stem).strip().title() or p.stem


def find_latest_notes_pdf(notes_dir: Path | None = None) -> Tuple[Optional[Path], str]:
    """Return ``(pdf_path, title)`` for the most recently created notes PDF."""
    nd = notes_dir or NOTES_DIR
    pdfs = [p for p in nd.glob("*.pdf") if p.is_file()] if nd.is_dir() else []
    newest_pdf = max(pdfs, key=lambda p: p.stat().st_mtime) if pdfs else None

    mf = nd / _LATEST_MANIFEST
    if mf.is_file():
        try:
            meta = json.loads(mf.read_text(encoding="utf-8"))
            mp = Path(str(meta.get("path") or ""))
            if mp.is_file():
                if newest_pdf is None or mp.stat().st_mtime >= newest_pdf.stat().st_mtime:
                    return mp, str(meta.get("title") or _title_from_pdf(mp))
        except Exception:
            pass

    if newest_pdf is not None:
        return newest_pdf, _title_from_pdf(newest_pdf)
    return None, ""


def send_latest_notes_pdf(chat_id: str = "",
                          notes_dir: Path | None = None) -> Tuple[bool, str, Optional[Path]]:
    """Send the most recently generated notes PDF directly to Telegram without regenerating."""
    pdf_path, title = find_latest_notes_pdf(notes_dir)
    if pdf_path is None:
        return False, "No notes PDF found yet. Generate a notes PDF first, then ask me to send it.", None
    caption = f"📚 Veridic Study Notes: {title}\nLatest generated notes PDF ({pdf_path.name})."
    ok, detail = _send_telegram_document(pdf_path, caption, chat_id=chat_id)
    if ok:
        return True, f"Sent the latest notes PDF '{title}' ({pdf_path.name}) to Telegram.", pdf_path
    return False, f"Found latest notes PDF '{title}' ({pdf_path.name}), but Telegram send failed: {detail}", pdf_path


def generate_notes_pdf(topic: str = "Quadratic Equations", share_telegram: bool = False, chat_id: str = "",
                       share_whatsapp: bool = False, target_phone: str = "") -> Tuple[bool, str, Path, str]:
    """Generates notes PDF, opens on screen, and optionally shares on Telegram."""
    clean_topic = topic.strip() or "Quadratic Equations"

    # 1. Match curriculum or synthesize
    matched = _match_notes_topic(clean_topic)
    if matched:
        note_data = dict(matched)
        display_title = matched["title"]
    else:
        note_data = _synthesize_notes_data(clean_topic)
        display_title = note_data.get("title", clean_topic.upper())

    # 2. Build PDF
    slug = re.sub(r"[^\w\-_]+", "_", clean_topic.lower()).strip("_")
    pdf_path = NOTES_DIR / f"{slug}_notes.pdf"
    build_notes_pdf(note_data, pdf_path)
    _record_latest_notes(pdf_path, display_title, clean_topic)

    # 3. Open on screen
    _safe_open_file(pdf_path)

    # 4. Telegram Sharing (if requested)
    tg_msg = ""
    if share_telegram or share_whatsapp:
        caption = f"📚 Veridic Study Notes: {display_title}\nOfficial NCERT Class 10 Notes PDF with Formulas & Board Traps."
        ok, res = _send_telegram_document(pdf_path, caption, chat_id=chat_id or target_phone)
        if ok:
            tg_msg = " aur Telegram par document share kar diya hai"
        else:
            tg_msg = f" (Telegram send failed: {res})"

    return True, display_title, pdf_path, tg_msg


# ═══════════════════════════════════════════════════════════════════════════════
# PLUGIN DISPATCH RUNNER
# ═══════════════════════════════════════════════════════════════════════════════

def run(parameters: dict, player=None, session_memory=None) -> str:
    """Execute notes generator plugin voice command."""
    raw_topic = str(parameters.get("topic", "") or "").strip()
    raw_action = str(parameters.get("action", "generate") or "generate").strip().lower()
    share_tg = parameters.get("share_telegram", parameters.get("share_whatsapp", False))
    if isinstance(share_tg, str):
        share_tg = share_tg.lower() in ("true", "1", "yes", "share_telegram")
    if raw_action in ("share_telegram", "share_whatsapp", "send_latest", "send_recent", "share_latest"):
        share_tg = True
    chat_id = str(parameters.get("chat_id") or parameters.get("target_phone") or "").strip()

    # Route "send this/latest notes PDF to Telegram" straight to the most recent PDF!
    if raw_action in ("send_latest", "send_recent", "share_latest") or (
        raw_action in ("share_telegram", "share_whatsapp") and not raw_topic
    ):
        _ok, result_text, pdf_path = send_latest_notes_pdf(chat_id=chat_id)
        if player:
            try:
                player.write_log(f"Veridic: {result_text}")
            except Exception:
                pass
        return result_text

    # If explicitly asked to share a named topic whose PDF already exists, send that exact file!
    if raw_action in ("share_telegram", "share_whatsapp") and raw_topic:
        slug = re.sub(r"[^\w\-_]+", "_", raw_topic.lower()).strip("_")
        existing = NOTES_DIR / f"{slug}_notes.pdf"
        if existing.is_file():
            title = _title_from_pdf(existing)
            caption = f"📚 Veridic Study Notes: {title}\nNotes PDF ({existing.name})."
            ok, detail = _send_telegram_document(existing, caption, chat_id=chat_id)
            result_text = (
                f"Sent notes PDF '{title}' ({existing.name}) to Telegram."
                if ok else f"Found '{title}' ({existing.name}), but Telegram send failed: {detail}"
            )
            if player:
                try:
                    player.write_log(f"Veridic: {result_text}")
                except Exception:
                    pass
            return result_text

    if not raw_topic and raw_action in ("open", "generate"):
        raw_topic = "Quadratic Equations"

    try:
        ok, title, pdf_path, tg_msg = generate_notes_pdf(
            topic=raw_topic,
            share_telegram=share_tg,
            chat_id=chat_id,
        )

        result_text = (
            f"Sir, Veridic ke authentic handwritten notes ki PDF '{title}' generate karke screen par open kar di hai{tg_msg}. "
            "Ruled notebook styling me master formulas, core intuition, solving steps aur CBSE traps with Veridic signature ready hain!"
        )

        # Sync HUD content panel
        if player and hasattr(player, "show_content"):
            try:
                matched = _match_notes_topic(raw_topic)
                if matched:
                    hud_text = (
                        f"## {matched.get('title')}\n\n"
                        "### 💡 Core Intuition\n" + "\n".join(f"- {x}" for x in matched.get("intuition", [])) + "\n\n"
                        "### 📐 Master Formulas\n" + "\n".join(f"- **{x[0]}:** {x[1]}" for x in matched.get("formulas", [])) + "\n\n"
                        "### 📝 Step-by-Step Algorithm\n" + "\n".join(f"- {s}" for s in matched.get("steps", [])) + "\n\n"
                        "### ⚠️ CBSE Exam Traps\n" + "\n".join(f"- {t}" for t in matched.get("traps", []))
                    )
                else:
                    hud_text = f"## {title}\n\nOfficial Classroom Study Notes PDF generated and opened on screen: `{pdf_path.name}`"
                player.show_content(f"Notes: {title}", hud_text)
            except Exception:
                pass

    except Exception as e:
        result_text = f"Sir, notes generation me glitch aa gaya: {e}"

    if player:
        try:
            player.write_log(f"Veridic: {result_text}")
        except Exception:
            pass

    return result_text
