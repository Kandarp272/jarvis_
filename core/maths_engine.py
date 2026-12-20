"""Offline NCERT Class 10 Mathematics reference engine.

Serves the chapter metadata, formula/theorem cards and a light keyword search
over the 14 official chapters. It performs no network calls: callers fall back
to the Gemini ladder for the actual teaching text.
"""
from __future__ import annotations

import re
from typing import Optional

CHAPTER_METADATA: dict[int, dict] = {
    1: {
        "title": "Real Numbers",
        "concepts": [
            "Euclid's division lemma", "Fundamental Theorem of Arithmetic",
            "Irrational numbers", "Decimal expansions of rational numbers",
        ],
        "formulas": [
            "a = bq + r, 0 <= r < b (Euclid's lemma)",
            "HCF(a, b) * LCM(a, b) = a * b",
        ],
        "theorems": [
            "Every composite number can be factored uniquely into primes",
            "sqrt(p) is irrational for every prime p",
        ],
    },
    2: {
        "title": "Polynomials",
        "concepts": ["Zeroes of a polynomial", "Relationship between zeroes and coefficients"],
        "formulas": [
            "For ax^2 + bx + c: sum of zeroes = -b/a, product of zeroes = c/a",
        ],
        "theorems": [
            "Division algorithm for polynomials: p(x) = g(x)q(x) + r(x), deg r < deg g",
        ],
    },
    3: {
        "title": "Pair of Linear Equations in Two Variables",
        "concepts": ["Graphical method", "Substitution and elimination", "Consistency of a pair"],
        "formulas": [
            "a1/a2 = b1/b2 = c1/c2 -> coincident (infinite solutions)",
            "a1/a2 = b1/b2 != c1/c2 -> parallel (no solution)",
            "a1/a2 != b1/b2 -> unique solution",
        ],
        "theorems": [],
    },
    4: {
        "title": "Quadratic Equations",
        "concepts": ["Roots of a quadratic", "Discriminant", "Quadratic formula"],
        "formulas": [
            "x = (-b +- sqrt(b*b - 4ac)) / (2a)",
            "Discriminant D = b*b - 4ac",
            "D > 0: two distinct real roots; D = 0: equal roots; D < 0: no real roots",
        ],
        "theorems": [],
    },
    5: {
        "title": "Arithmetic Progressions",
        "concepts": ["Common difference", "nth term", "Sum of first n terms"],
        "formulas": [
            "a_n = a + (n - 1)d",
            "S_n = n/2 * (2a + (n - 1)d) = n/2 * (a + l)",
        ],
        "theorems": [],
    },
    6: {
        "title": "Triangles",
        "concepts": ["Similar triangles", "Basic Proportionality Theorem", "Criteria for similarity"],
        "formulas": [
            "BPT: if DE || BC in triangle ABC, then AD/DB = AE/EC",
            "Area ratio of similar triangles = square of side ratio",
        ],
        "theorems": [
            "Thales / Basic Proportionality Theorem",
            "AAA, SSS and SAS similarity criteria",
            "Pythagoras theorem",
        ],
    },
    7: {
        "title": "Coordinate Geometry",
        "concepts": ["Distance formula", "Section formula", "Midpoint formula"],
        "formulas": [
            "Distance = sqrt((x2 - x1)^2 + (y2 - y1)^2)",
            "Section: ((m*x2 + n*x1)/(m + n), (m*y2 + n*y1)/(m + n))",
            "Midpoint = ((x1 + x2)/2, (y1 + y2)/2)",
        ],
        "theorems": [],
    },
    8: {
        "title": "Introduction to Trigonometry",
        "concepts": ["Trigonometric ratios", "Trigonometric identities"],
        "formulas": [
            "sin^2 A + cos^2 A = 1",
            "1 + tan^2 A = sec^2 A",
            "1 + cot^2 A = cosec^2 A",
            "sin A = opposite/hypotenuse, cos A = adjacent/hypotenuse, tan A = sin A/cos A",
        ],
        "theorems": [],
    },
    9: {
        "title": "Some Applications of Trigonometry",
        "concepts": ["Angle of elevation", "Angle of depression"],
        "formulas": [
            "tan(angle) = height / horizontal distance",
        ],
        "theorems": [],
    },
    10: {
        "title": "Circles",
        "concepts": ["Tangent to a circle", "Length of tangent", "Properties of tangents"],
        "formulas": [
            "Length of tangent from external point P: sqrt(OP^2 - r^2)",
        ],
        "theorems": [
            "Tangent at any point of a circle is perpendicular to the radius at that point",
            "Lengths of tangents drawn from an external point are equal",
        ],
    },
    11: {
        "title": "Areas Related to Circles",
        "concepts": ["Circumference and area", "Sector and segment", "Arc length"],
        "formulas": [
            "Area of circle = pi * r^2, Circumference = 2 * pi * r",
            "Area of sector = (theta/360) * pi * r^2",
            "Length of arc = (theta/360) * 2 * pi * r",
        ],
        "theorems": [],
    },
    12: {
        "title": "Surface Areas and Volumes",
        "concepts": ["Combined solids", "Frustum of a cone"],
        "formulas": [
            "Sphere: V = (4/3) * pi * r^3, S = 4 * pi * r^2",
            "Cylinder: V = pi * r^2 * h, curved S = 2 * pi * r * h",
            "Cone: V = (1/3) * pi * r^2 * h, curved S = pi * r * l",
            "Cuboid: V = l * b * h, S = 2(lb + bh + hl)",
        ],
        "theorems": [],
    },
    13: {
        "title": "Statistics",
        "concepts": ["Mean of grouped data", "Median", "Mode"],
        "formulas": [
            "Mean = sum(f_i * x_i) / sum(f_i)",
            "Median = L + ((N/2 - cf)/f) * h",
            "Mode = L + ((f1 - f0)/(2*f1 - f0 - f2)) * h",
        ],
        "theorems": [],
    },
    14: {
        "title": "Probability",
        "concepts": ["Theoretical probability", "Complementary events"],
        "formulas": [
            "P(E) = number of favourable outcomes / total outcomes",
            "P(E) + P(not E) = 1",
        ],
        "theorems": [],
    },
}

_CHAPTER_ALIASES = {
    "real numbers": 1, "real number": 1, "vassav sankhya": 1,
    "polynomials": 2, "polynomial": 2, "bahupad": 2,
    "linear equations": 3, "pair of linear equations": 3, "linear equation": 3,
    "quadratic equations": 4, "quadratic equation": 4, "quadratic": 4, "dwighat": 4,
    "arithmetic progressions": 5, "arithmetic progression": 5, "ap": 5, "samantar shreni": 5,
    "triangles": 6, "triangle": 6, "similar triangles": 6, "tribhuj": 6,
    "coordinate geometry": 7, "nirdeshank jyamiti": 7,
    "trigonometry": 8, "introduction to trigonometry": 8, "trikonamiti": 8,
    "some applications of trigonometry": 9, "applications of trigonometry": 9,
    "heights and distances": 9, "heights & distances": 9,
    "circles": 10, "circle": 10, "vritt": 10,
    "areas related to circles": 11, "areas related to circle": 11,
    "surface areas and volumes": 12, "surface area and volume": 12,
    "surface areas & volumes": 12, "surface areas": 12, "volumes": 12,
    "statistics": 13, "statistic": 13, "sankhyiki": 13,
    "probability": 14, "prabhavikta": 14, "prayikta": 14,
}


class MathsEngine:
    def resolve_chapter_number(self, raw) -> Optional[int]:
        if raw is None:
            return None
        text = str(raw).strip().lower()
        if not text:
            return None
        for token in re.findall(r"\d+", text):
            num = int(token)
            if 1 <= num <= 14:
                return num
        if text in _CHAPTER_ALIASES:
            return _CHAPTER_ALIASES[text]
        for alias, num in _CHAPTER_ALIASES.items():
            if alias in text or text in alias:
                return num
        for num, meta in CHAPTER_METADATA.items():
            title = meta["title"].lower()
            if title in text or text in title:
                return num
        return None

    def get_chapter_summary(self, chapter_num: int) -> dict:
        try:
            cnum = int(chapter_num)
        except (TypeError, ValueError):
            cnum = 1
        meta = CHAPTER_METADATA.get(cnum, CHAPTER_METADATA[1])
        return {
            "chapter": cnum,
            "title": meta["title"],
            "concepts": list(meta.get("concepts", [])),
            "formulas": list(meta.get("formulas", [])),
            "theorems": list(meta.get("theorems", [])),
        }

    def search_curriculum(self, query: str, chapter_num: Optional[int] = None,
                          top_k: int = 4) -> list[dict]:
        words = [w for w in re.split(r"[^\w]+", (query or "").lower()) if len(w) > 1]
        rows: list[dict] = []
        for num, meta in CHAPTER_METADATA.items():
            if chapter_num is not None and num != chapter_num:
                continue
            title_l = meta["title"].lower()
            blocks = []
            for c in meta.get("concepts", []):
                blocks.append(("concept", c))
            for f in meta.get("formulas", []):
                blocks.append(("formula", f))
            for t in meta.get("theorems", []):
                blocks.append(("theorem", t))

            chapter_bonus = 0
            if words:
                for w in words:
                    if w in title_l:
                        chapter_bonus += 3
                    if w == str(num):
                        chapter_bonus += 5

            meta_hay = " ".join(
                [title_l] + [str(x).lower() for _, x in blocks]
            )
            if words:
                score = chapter_bonus + sum(2 for w in words if w in meta_hay)
            else:
                score = 1
            if score <= 0:
                continue

            base_score = max(1, chapter_bonus)
            for kind, text in blocks:
                block_score = base_score
                hay = text.lower()
                if words:
                    block_score += sum(2 for w in words if w in hay)
                if block_score <= 0:
                    continue
                rows.append({
                    "chapter": num,
                    "chapter_title": meta["title"],
                    "type": kind,
                    "content": text,
                    "score": block_score,
                })

            # Also expose the chapter title itself so a title-only match is found.
            if chapter_bonus and not blocks:
                rows.append({
                    "chapter": num,
                    "chapter_title": meta["title"],
                    "type": "chapter",
                    "content": meta["title"],
                    "score": chapter_bonus,
                })

        rows.sort(key=lambda r: (-r["score"], r["chapter"]))
        return rows[:max(1, top_k)]


_ENGINE: Optional[MathsEngine] = None


def get_maths_engine() -> MathsEngine:
    global _ENGINE
    if _ENGINE is None:
        _ENGINE = MathsEngine()
    return _ENGINE
