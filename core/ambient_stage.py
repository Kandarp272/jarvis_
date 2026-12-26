"""core/ambient_stage.py — Intent-Gated Visual Stage Partner listener & error hold.

Processes live teacher speech utterances (when Ambient Mode is enabled) using
strict asymmetric safety rules:
  1. Chatter & classroom-discipline filter: ignores off-topic remarks
     ("put your phone away", "sit down", "quiet please", etc.).
  2. Intentional Error Hold: safely checks arithmetic & quadratic factorisation
     identities via pure Python AST / exact coefficient expansion (NO eval!) and
     catches pedagogical trap phrasing ("suppose I write", "is this right?",
     "what if"). Suspicious/incorrect claims are NEVER auto-corrected or written
     publicly — they queue privately for Backstage Glass teacher review!
  3. High-confidence auto-commit: explicit board cues ("write this down:",
     "note:", verified equations) emit clean ready-to-write board items.
"""
from __future__ import annotations

import ast
import operator
import re
import threading
import time
import uuid
from typing import Any

_DISCIPLINE_PATTERNS = (
    r"\bput (?:the |your )?phone away\b",
    r"\bsit down\b",
    r"\bstop talking\b",
    r"\bkeep quiet\b",
    r"\bsilence please\b",
    r"\bpay attention\b",
    r"\bclose your bag\b",
    r"\bstand up\b",
    r"\beyes on me\b",
    r"\bdon'?t sleep\b",
    r"\bwho is talking\b",
)

_TRAP_PATTERNS = (
    r"\bsuppose i (?:accidentally )?write\b",
    r"\bwhat if i (?:write|put|say)\b",
    r"\bis (?:this|that) right\b",
    r"\bdoes (?:this|that) look right\b",
    r"\bdon'?t shout\b",
    r"\bspot the (?:mistake|error|bug|trap)\b",
    r"\baccidentally\b",
    r"\bwrong(?:ly)?\b",
    r"\bcommon mistake\b",
)

_EXPLICIT_WRITE_RE = re.compile(
    r"^(?:write(?: this(?: down)?| down| it down)?|put (?:this )?up|note(?: down)?|board)\s*[:,-]\s*(.+)$",
    re.I,
)

_MATH_TOKEN_RE = re.compile(r"[a-zA-Z]\^2|[a-zA-Z0-9\)\]]\s*=\s*[\-\(\[\d a-zA-Z]")

_SAFE_OPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
    ast.USub: operator.neg,
    ast.UAdd: operator.pos,
}


def _safe_eval_expr(expr: str) -> float | None:
    """Safely evaluate simple numeric arithmetic expressions via AST (no eval!)."""
    s = str(expr or "").strip().replace("^", "**").replace("×", "*").replace("÷", "/")
    if not s or len(s) > 80 or not re.fullmatch(r"[\d\s\+\-\*/\(\)\.\*]+", s):
        return None
    try:
        tree = ast.parse(s, mode="eval")
    except SyntaxError:
        return None

    def _walk(node: ast.AST) -> float:
        if isinstance(node, ast.Expression):
            return _walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return float(node.value)
        if isinstance(node, ast.BinOp) and type(node.op) in _SAFE_OPS:
            if isinstance(node.op, ast.Pow):
                right = _walk(node.right)
                if abs(right) > 8:
                    raise ValueError("exponent too large")
                return _SAFE_OPS[ast.Pow](_walk(node.left), right)
            return _SAFE_OPS[type(node.op)](_walk(node.left), _walk(node.right))
        if isinstance(node, ast.UnaryOp) and type(node.op) in _SAFE_OPS:
            return _SAFE_OPS[type(node.op)](_walk(node.operand))
        raise ValueError("unsupported syntax")

    try:
        val = _walk(tree)
        return val if abs(val) < 1e12 else None
    except Exception:
        return None


def _expand_binomial_product(text: str) -> tuple[float, float, float] | None:
    """Parse (x +/- p)(x +/- q) -> (1, b, c) for exact quadratic trap checking."""
    m = re.fullmatch(
        r"\(\s*x\s*([+\-])\s*(\d+(?:\.\d+)?)\s*\)\s*\*?\s*\(\s*x\s*([+\-])\s*(\d+(?:\.\d+)?)\s*\)",
        text.strip(),
        re.I,
    )
    if not m:
        return None
    p = float(m.group(2)) * (1.0 if m.group(1) == "+" else -1.0)
    q = float(m.group(4)) * (1.0 if m.group(3) == "+" else -1.0)
    return (1.0, p + q, p * q)


def _parse_monic_quadratic(text: str) -> tuple[float, float, float] | None:
    """Parse x^2 + bx + c (or with = 0) -> (1, b, c)."""
    s = re.sub(r"\s+", "", text.lower().replace("²", "^2").replace("−", "-"))
    s = re.sub(r"=0$", "", s)
    m = re.fullmatch(r"x\^2(?:([+\-]\d*(?:\.\d+)?)x)?([+\-]\d+(?:\.\d+)?)?", s)
    if not m:
        return None
    b_raw = m.group(1) or "0"
    if b_raw in ("+", "-"):
        b = 1.0 if b_raw == "+" else -1.0
    else:
        b = float(b_raw)
    c = float(m.group(2) or "0")
    return (1.0, b, c)


def check_math_claim(text: str) -> tuple[bool, str]:
    """Detect provably false arithmetic or monic quadratic factorisation claims.

    Returns ``(is_suspicious, reason)`` — NEVER auto-corrects the teacher!
    """
    m_eq = re.search(r"([xX\d\s\+\-\*/\^\(\)\.²×÷]+?)\s*=\s*([xX\d\s\+\-\*/\^\(\)\.²×÷]+)", text)
    if not m_eq:
        return False, ""
    lhs, rhs = m_eq.group(1).strip(), m_eq.group(2).strip()
    # Case 1: pure numeric claim e.g. "2 + 2 = 5"
    lv = _safe_eval_expr(lhs)
    rv = _safe_eval_expr(rhs)
    if lv is not None and rv is not None:
        if abs(lv - rv) > 1e-6:
            return True, f"Mismatch held back ({lhs} = {rhs})"
        return False, ""
    # Case 2: monic quadratic factorisation claim e.g. "x^2 + 5x + 6 = (x+2)(x+4)"
    q_l = _parse_monic_quadratic(lhs)
    p_r = _expand_binomial_product(rhs)
    if q_l and p_r:
        if any(abs(a - b) > 1e-6 for a, b in zip(q_l, p_r)):
            return True, f"Possible deliberate mistake ({lhs} = {rhs})"
        return False, ""
    q_r = _parse_monic_quadratic(rhs)
    p_l = _expand_binomial_product(lhs)
    if q_r and p_l:
        if any(abs(a - b) > 1e-6 for a, b in zip(q_r, p_l)):
            return True, f"Possible deliberate mistake ({lhs} = {rhs})"
    return False, ""


class AmbientStageEngine:
    """Thread-safe intent gate between teacher mic transcripts and the Smart Blackboard."""

    def __init__(self, max_pending: int = 12) -> None:
        self._lock = threading.RLock()
        self._enabled = False
        self._max_pending = max_pending
        self._pending: list[dict[str, Any]] = []
        self._last_auto: str = ""

    def is_enabled(self) -> bool:
        with self._lock:
            return self._enabled

    def set_enabled(self, enabled: bool) -> bool:
        with self._lock:
            self._enabled = bool(enabled)
            return self._enabled

    def _enqueue(self, text: str, reason: str, kind: str = "hold") -> dict[str, Any]:
        item = {
            "id": uuid.uuid4().hex[:8],
            "text": text.strip()[:220],
            "reason": reason,
            "kind": kind,
            "ts": time.time(),
        }
        with self._lock:
            # Avoid duplicate back-to-back holds
            if self._pending and self._pending[-1]["text"].lower() == item["text"].lower():
                return dict(self._pending[-1])
            self._pending.append(item)
            if len(self._pending) > self._max_pending:
                del self._pending[0]
        return dict(item)

    def process_utterance(self, raw_text: str) -> dict[str, Any]:
        """Classify one teacher utterance into ignore / hold / auto_write."""
        text = re.sub(r"\s+", " ", str(raw_text or "").strip())
        if not text:
            return {"decision": "ignore", "reason": "empty"}
        with self._lock:
            if not self._enabled:
                return {"decision": "ignore", "reason": "ambient_off"}

        low = text.lower()

        # 1) Discipline / classroom management -> strictly keep off board
        for pat in _DISCIPLINE_PATTERNS:
            if re.search(pat, low):
                return {"decision": "ignore", "reason": "discipline_aside"}

        # 2) Pedagogical trap phrasing -> hold privately for Backstage Glass
        for pat in _TRAP_PATTERNS:
            if re.search(pat, low):
                item = self._enqueue(text, "Deliberate-mistake / trap cue — held privately", "trap")
                return {"decision": "hold", "item": item}

        # 3) Provably false math claim -> NEVER auto-write or auto-spoil!
        suspicious, reason = check_math_claim(text)
        if suspicious:
            item = self._enqueue(text, reason, "math_hold")
            return {"decision": "hold", "item": item}

        # 4) Explicit teacher board dictation -> high-confidence auto-commit
        m_exp = _EXPLICIT_WRITE_RE.match(text)
        if m_exp:
            body = m_exp.group(1).strip()
            with self._lock:
                if body.lower() == self._last_auto:
                    return {"decision": "ignore", "reason": "duplicate"}
                self._last_auto = body.lower()
            return {"decision": "auto_write", "text": body, "reason": "explicit_cue"}

        # 5) Clean verified formula snippet -> stage privately for 1-tap approval
        if _MATH_TOKEN_RE.search(text) and len(text) <= 100:
            item = self._enqueue(text, "Equation heard — tap to pin on board", "equation")
            return {"decision": "hold", "item": item}

        return {"decision": "ignore", "reason": "conversational"}

    def list_pending(self) -> list[dict[str, Any]]:
        with self._lock:
            return [dict(x) for x in self._pending]

    def approve(self, item_id: str) -> dict[str, Any] | None:
        with self._lock:
            for i, it in enumerate(self._pending):
                if it["id"] == item_id:
                    return self._pending.pop(i)
            return None

    def dismiss(self, item_id: str) -> bool:
        with self._lock:
            for i, it in enumerate(self._pending):
                if it["id"] == item_id:
                    self._pending.pop(i)
                    return True
            return False

    def clear_pending(self) -> None:
        with self._lock:
            self._pending.clear()

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            return {
                "enabled": self._enabled,
                "pending_count": len(self._pending),
                "pending": [dict(x) for x in self._pending],
            }


_AMBIENT = AmbientStageEngine()


def get_ambient() -> AmbientStageEngine:
    return _AMBIENT
