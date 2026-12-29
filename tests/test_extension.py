import importlib.util
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

spec = importlib.util.spec_from_file_location("extension", Path(__file__).resolve().parents[1] / "scripts/extension.py")
ext = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ext)


def request(passed=True, skipped=False, findings=None):
    return {"evidence": [
        {"evaluator": "tests", "status": "ok",
         "observations": {"passed": passed, "skipped": skipped}},
        {"evaluator": "code-review", "status": "ok",
         "observations": {"findings": [] if findings is None else findings}},
    ]}


class PolicyTests(unittest.TestCase):
    def test_continue(self):
        self.assertEqual(ext.policy(request())["action"], "continue")

    def test_retry(self):
        self.assertEqual(ext.policy(request(passed=False))["action"], "retry")

    def test_escalate(self):
        self.assertEqual(ext.policy(request(findings=[{"issue": "bug"}]))["action"], "escalate")
        self.assertEqual(ext.policy(request(skipped=True))["action"], "escalate")
        self.assertEqual(ext.policy({"evidence": []})["action"], "escalate")

    def test_human_response(self):
        q = request(findings=[{"issue": "bug"}])
        for response, action in [("approve", "continue"), ("retry", "retry"), ("stop", "stop")]:
            q["human_response"] = {"text": response}
            self.assertEqual(ext.policy(q)["action"], action)

    def test_missing_review_is_not_approval(self):
        q = request()
        q["evidence"][1]["observations"] = {}
        self.assertEqual(ext.policy(q)["action"], "escalate")

    def test_reject_unsafe_identity(self):
        with tempfile.TemporaryDirectory() as d, patch.dict("os.environ", {"BLACKOUT_TODO_RUN_DIR": d}):
            with self.assertRaises(ValueError):
                ext.run_path({"intent_id": "../x", "step_id": "step", "attempt_id": "attempt"})


if __name__ == "__main__":
    unittest.main()
