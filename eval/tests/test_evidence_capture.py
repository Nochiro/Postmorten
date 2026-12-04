"""Offline replay tests: no Docker, network, database writes, or LLM calls."""
import asyncio
import copy
import json
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch

from eval.evidence_capture import check_bundle, collect, replay_factory, redact_secrets

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures/cart_crash/synthetic/evidence.json"


class EvidenceRegression(unittest.TestCase):
    def test_exception_after_stop_attempts_restart(self):
        from eval.capture_cart_crash import main
        from unittest.mock import Mock
        response = Mock()
        response.json.return_value = {"items": []}
        command_result = Mock(returncode=0, stdout="", stderr="")
        with tempfile.TemporaryDirectory() as temp:
            destination = str(Path(temp) / "capture")
            with patch("sys.argv", ["capture", "--allow-service-restart", "--output", destination]), patch("requests.get", return_value=response), patch("threading.Thread"), patch("time.sleep", side_effect=[None, RuntimeError("injected outage failure")]), patch("subprocess.run", return_value=command_result) as commands:
                with self.assertRaisesRegex(RuntimeError, "injected outage failure"):
                    main()
                self.assertEqual([call.args[0] for call in commands.call_args_list], [["docker", "compose", "stop", "cart-svc"], ["docker", "compose", "start", "cart-svc"]])
                self.assertTrue((Path(destination) / "capture_metadata.json").exists())
        print("PASS: exception after stopping cart triggers restart and saves metadata")

    def test_secrets_are_redacted_before_persistence(self):
        with patch.dict("os.environ", {"CAPTURE_TEST_API_KEY": "private-test-value-123"}):
            clean = redact_secrets({"message": "received private-test-value-123", "nested": [{"password": "hidden"}], "wire": "Bearer another-private-value"})
        self.assertEqual(clean["message"], "received [REDACTED]")
        self.assertEqual(clean["nested"][0]["password"], "[REDACTED]")
        self.assertNotIn("another-private-value", clean["wire"])
        print("PASS: secret values and credential fields are redacted before persistence")

    def setUp(self):
        self.bundle = json.loads(FIXTURE.read_text())

    def test_real_collector_replays_raw_mcp_responses(self):
        recorded = self.bundle["collector"]
        # Fail closed if replay accidentally tries network or starts an MCP process.
        with patch("subprocess.Popen", side_effect=AssertionError("offline test spawned a process")), patch("socket.socket.connect", side_effect=AssertionError("offline test used network")):
            actual = asyncio.run(collect(recorded["input"], replay_factory(recorded["tool_calls"])))
        self.assertEqual(actual["collector_output"], recorded["collector_output"])
        self.assertEqual(len(actual["tool_calls"]), 20)
        self.assertEqual({(c["tool"], json.dumps(c["arguments"], sort_keys=True)) for c in actual["tool_calls"]}, {(c["tool"], json.dumps(c["arguments"], sort_keys=True)) for c in recorded["tool_calls"]})
        bundle = copy.deepcopy(self.bundle)
        bundle["collector"] = actual
        checks = check_bundle(bundle)
        for status, message in checks:
            print(f"{status}: {message}")
        self.assertFalse([message for status, message in checks if status == "FAIL"])

    def test_missing_outage_signals_fail(self):
        for section in ("logs", "metrics"):
            with self.subTest(section=section):
                bundle = copy.deepcopy(self.bundle)
                bundle["collector"]["collector_output"][section] = {}
                self.assertTrue(any(status == "FAIL" for status, _ in check_bundle(bundle)))
        print("PASS: missing outage logs or metrics are rejected")

    def test_400_is_not_accepted_as_dependency_failure(self):
        bundle = copy.deepcopy(self.bundle)
        for row in bundle["traffic"]:
            if row["phase"] == "outage" and row["service"] == "checkout-svc":
                row["status"] = 400
        self.assertIn(("FAIL", "outage: checkout dependency failure (502) observed"), check_bundle(bundle))
        print("PASS: checkout 400 cannot substitute for outage 502")

    def test_tool_errors_do_not_pass_as_evidence(self):
        calls = copy.deepcopy(self.bundle["collector"]["tool_calls"])
        for call in calls:
            if call["tool"] == "query_metrics":
                call["response"] = [{"type": "text", "text": json.dumps({"error": "source unavailable"})}]
        output = asyncio.run(collect(self.bundle["collector"]["input"], replay_factory(calls)))
        bundle = copy.deepcopy(self.bundle)
        bundle["collector"] = output
        self.assertTrue(any(status == "FAIL" for status, _ in check_bundle(bundle)))
        print("PASS: MCP error payloads fail coverage checks")

    def test_missing_availability_fails(self):
        bundle = copy.deepcopy(self.bundle)
        bundle["supplemental"] = {}
        self.assertIn(("FAIL", "supplemental availability contains both up and down samples"), check_bundle(bundle))
        print("PASS: missing availability cannot silently pass")

    def test_live_capture_requires_explicit_opt_in(self):
        from eval.capture_cart_crash import main
        with patch("sys.argv", ["capture", "--output", "/tmp/unused-capture-test"]), patch("requests.get") as network, patch("subprocess.run") as command:
            with self.assertRaises(SystemExit) as stopped:
                main()
            self.assertEqual(stopped.exception.code, 2)
            network.assert_not_called()
            command.assert_not_called()
        print("PASS: live capture refuses to run without explicit opt-in")

    def test_ground_truth_not_in_model_input(self):
        raw = json.dumps(self.bundle["collector"])
        self.assertNotIn("expected_failure", raw)
        self.assertNotIn("controlled service stop", raw)
        self.assertNotIn("ground_truth", raw)
        print("PASS: expected cause excluded from collector input and evidence")


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(EvidenceRegression)
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    print(f"{'PASS' if result.wasSuccessful() else 'FAIL'}: {result.testsRun} offline regression tests")
    raise SystemExit(not result.wasSuccessful())
