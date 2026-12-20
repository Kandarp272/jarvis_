"""Offline tests for core.approval (approval tiers).

Run:  python -m unittest tests.test_approval -v
Pure stdlib: no Qt, no network, no config files.
"""
import tempfile
import unittest
from pathlib import Path

from core import approval

ROOT = Path(__file__).resolve().parent.parent


class TestNormalizeTier(unittest.TestCase):
    def test_valid_tiers_normalize(self):
        self.assertEqual(approval.normalize_tier("read"), "read")
        self.assertEqual(approval.normalize_tier(" REVERSIBLE "), "reversible")
        self.assertEqual(approval.normalize_tier("IrReVeRsIbLe"), "irreversible")

    def test_invalid_tiers_become_none(self):
        for value in ("banana", "", None, 123, "core", "extra"):
            self.assertIsNone(approval.normalize_tier(value), repr(value))

    def test_tier_names_are_exactly_the_three(self):
        self.assertEqual(approval.TIERS, ("read", "reversible", "irreversible"))
        self.assertEqual(approval.READ, "read")
        self.assertEqual(approval.REVERSIBLE, "reversible")
        self.assertEqual(approval.IRREVERSIBLE, "irreversible")


class TestTierDefaults(unittest.TestCase):
    def test_known_defaults(self):
        d = approval.TOOL_DEFAULTS
        self.assertEqual(d["shutdown_jarvis"], "irreversible")
        self.assertEqual(d["send_message"], "irreversible")
        self.assertEqual(d["recall_memory"], "read")
        self.assertEqual(d["system_status"], "read")
        # Mixed tools: reversible at tool level; their handlers gate their
        # own irreversible sub-actions (computer_settings _IRREVERSIBLE,
        # file_controller delete = trash + undo).
        self.assertEqual(d["file_controller"], "reversible")
        self.assertEqual(d["computer_settings"], "reversible")
        # Mixed tools are NOT read: file_processor runs .py subprocesses and
        # writes outputs; flight_finder drives a browser and writes files.
        self.assertEqual(approval.tier_for("file_processor"), "reversible")
        self.assertEqual(approval.tier_for("flight_finder"), "reversible")

    def test_known_ungated_handlers_are_recorded_for_phase_2(self):
        ungated = approval.KNOWN_UNGATED
        self.assertIn("send_message", ungated)
        self.assertIn("shutdown_jarvis", ungated)
        self.assertTrue(any("file_processor" in u for u in ungated), ungated)
        self.assertTrue(any("file_controller" in u for u in ungated), ungated)

    def test_unknown_tool_defaults_to_reversible_not_read(self):
        self.assertEqual(approval.tier_for("no_such_tool"), "reversible")
        self.assertEqual(approval.DEFAULT_TIER, "reversible")

    def test_declared_wins_over_default(self):
        self.assertEqual(
            approval.tier_for("recall_memory", declared="irreversible"),
            "irreversible",
        )

    def test_invalid_declared_falls_back_to_default(self):
        self.assertEqual(
            approval.tier_for("recall_memory", declared="banana"), "read"
        )


class TestEvaluate(unittest.TestCase):
    def test_irreversible_default_requires_confirm(self):
        decision = approval.evaluate("send_message")
        self.assertEqual(decision.tier, "irreversible")
        self.assertEqual(decision.action, "confirm")

    def test_read_tool_is_allowed(self):
        decision = approval.evaluate("recall_memory")
        self.assertEqual(decision.tier, "read")
        self.assertEqual(decision.action, "allow")

    def test_untrusted_origin_never_self_approves_irreversible(self):
        for origin in ("web", "file", "mcp", "phone_audio", "call_audio",
                       "plugin", "dashboard", "user_voice"):
            decision = approval.evaluate(
                "anything", declared="irreversible", origin=origin
            )
            self.assertEqual(decision.action, "confirm", origin)
            self.assertEqual(decision.origin, origin)

    def test_decision_carries_tool_and_reason(self):
        decision = approval.evaluate("some_tool")
        self.assertEqual(decision.tool, "some_tool")
        self.assertTrue(decision.reason)

    def test_requires_confirmation(self):
        self.assertTrue(approval.requires_confirmation("irreversible"))
        self.assertTrue(approval.requires_confirmation(" IRREVERSIBLE "))
        self.assertFalse(approval.requires_confirmation("read"))
        self.assertFalse(approval.requires_confirmation("reversible"))
        self.assertFalse(approval.requires_confirmation("banana"))


class TestLoaderApproval(unittest.TestCase):
    """Loaders carry `approval` as metadata and strip_meta removes it."""

    def _write_action(self, directory: Path, stem: str, approval_value) -> None:
        (directory / f"{stem}.py").write_text(
            "def handler(parameters=None, player=None):\n"
            "    return 'ok'\n\n"
            "TOOL = {\n"
            "    'name': 'zz_" + stem + "',\n"
            "    'description': 'synthetic test action',\n"
            "    'parameters': {'type': 'OBJECT', 'properties': {}},\n"
            "    'handler': handler,\n"
            f"    'approval': {approval_value!r},\n"
            "}\n",
            encoding="utf-8",
        )

    def _write_plugin(self, directory: Path, stem: str, approval_value) -> None:
        (directory / f"{stem}.py").write_text(
            "PLUGIN = {\n"
            "    'name': 'zz_" + stem + "',\n"
            "    'description': 'synthetic test plugin',\n"
            "    'parameters': {'type': 'OBJECT', 'properties': {}},\n"
            f"    'approval': {approval_value!r},\n"
            "}\n\n"
            "def run(parameters, player=None, session_memory=None):\n"
            "    return 'ok'\n",
            encoding="utf-8",
        )

    def test_action_approval_declared_then_stripped(self):
        from core.action_loader import discover_actions, strip_meta
        with tempfile.TemporaryDirectory() as tmp:
            self._write_action(Path(tmp), "testapprovalact", "irreversible")
            registry = discover_actions(
                Path(tmp), reserved_names=set(), logger=lambda m: None
            )
            self.assertEqual(registry.approval("zz_testapprovalact"), "irreversible")
            decls = registry.get_tool_declarations()
            self.assertEqual(decls[0].get("approval"), "irreversible")
            self.assertNotIn("approval", strip_meta(decls)[0])

    def test_plugin_approval_normalized_then_stripped(self):
        from core.action_loader import strip_meta
        from core.plugin_loader import discover_plugins
        with tempfile.TemporaryDirectory() as tmp:
            self._write_plugin(Path(tmp), "testapprovalplug", " irreversible ")
            registry = discover_plugins(
                Path(tmp), core_tool_names=set(), logger=lambda m: None
            )
            self.assertEqual(registry.approval("zz_testapprovalplug"), "irreversible")
            decls = registry.get_tool_declarations()
            self.assertEqual(decls[0].get("approval"), "irreversible")
            self.assertNotIn("approval", strip_meta(decls)[0])

    def test_invalid_approval_loads_as_none(self):
        from core.action_loader import discover_actions
        with tempfile.TemporaryDirectory() as tmp:
            self._write_action(Path(tmp), "testbadapproval", "banana")
            registry = discover_actions(
                Path(tmp), reserved_names=set(), logger=lambda m: None
            )
            self.assertIn("zz_testbadapproval", registry.names())
            self.assertIsNone(registry.approval("zz_testbadapproval"))

    def test_real_actions_discover_and_strip_clean(self):
        from core.action_loader import META_KEYS, discover_actions, strip_meta
        self.assertIn("approval", META_KEYS)
        registry = discover_actions(
            ROOT / "actions", reserved_names=set(), logger=lambda m: None
        )
        self.assertEqual(len(registry.names()), 20)
        for decl in strip_meta(registry.get_tool_declarations()):
            self.assertNotIn("approval", decl)


class TestMainShadowWiring(unittest.TestCase):
    """main.py shadow-evaluates approval tiers; stale docstrings fixed."""

    def test_main_shadow_evaluates_approval(self):
        text = (ROOT / "main.py").read_text(encoding="utf-8")
        self.assertIn("approval_gate.evaluate", text)
        self.assertIn("def _declared_approval", text)

    def test_plugin_dispatch_path_shadow_evaluates_with_plugin_origin(self):
        text = (ROOT / "main.py").read_text(encoding="utf-8")
        start = text.index("def _run_tool_for_plugin")
        end = text.index("\n    def ", start + 1)
        body = text[start:end]
        self.assertIn("approval_gate.evaluate", body)
        self.assertIn('origin="plugin"', body)

    def test_dashboard_docstring_matches_http_default(self):
        text = (ROOT / "dashboard" / "server.py").read_text(encoding="utf-8")
        self.assertNotIn("refuses to start without TLS", text)
        self.assertIn("plain http", text[:1200].lower())

    def test_inputlock_docstring_phone_commands_refused(self):
        text = (ROOT / "core" / "inputlock.py").read_text(encoding="utf-8")
        self.assertNotIn("Not held: requests from the phone", text)


if __name__ == "__main__":
    unittest.main()
