import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

EXT = Path(__file__).resolve().parents[1] / "scripts/extension.py"


@unittest.skipUnless(shutil.which("git") and shutil.which("node"), "Git and Node required")
class FlowTests(unittest.TestCase):
    def test_extensions_with_mock_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            app = root / "app"
            app.mkdir()
            def git(*args):
                subprocess.run(["git", *args], cwd=app, check=True, capture_output=True)
            git("init")
            git("config", "user.email", "test@example.invalid")
            git("config", "user.name", "Test")
            (app / "app.js").write_text("const value = 1;\n")
            (app / "tests.mjs").write_text(
                "import assert from 'node:assert/strict';\n"
                "import { readFileSync } from 'node:fs';\n"
                "assert.match(readFileSync('app.js', 'utf8'), /value = 2/);\n")
            git("add", ".")
            git("commit", "-m", "baseline")
            codex = root / "codex"
            codex.write_text("#!/usr/bin/env python3\nfrom pathlib import Path\n"
                             "Path('app.js').write_text('const value = 2;\\n')\n")
            codex.chmod(0o755)
            agent = root / "pr-agent"
            agent.write_text("#!/usr/bin/env python3\nimport sys, json\nfrom pathlib import Path\n"
                             "Path(sys.argv[sys.argv.index('--json-output')+1]).write_text("
                             "json.dumps({'review': {'key_issues_to_review': []}}))\n")
            agent.chmod(0o755)
            env = dict(os.environ, BLACKOUT_TODO_APP_DIR=str(app),
                       BLACKOUT_TODO_RUN_DIR=str(root / "runs"),
                       BLACKOUT_CODEX=str(codex), BLACKOUT_PR_AGENT=str(agent))
            req = {"intent_id": "intent-1", "step_id": "development",
                   "attempt_id": "attempt-001", "original_markdown": "Change value"}
            def call(mode):
                proc = subprocess.run([sys.executable, str(EXT), mode],
                                      input=json.dumps(req), text=True, capture_output=True, env=env)
                self.assertEqual(proc.returncode, 0, proc.stderr)
                return json.loads(proc.stdout)
            self.assertEqual(call("develop")["status"], "ok")
            tests = call("tests")
            review = call("review")
            self.assertTrue(tests["observations"]["passed"])
            req["evidence"] = [tests, review]
            self.assertEqual(call("policy")["action"], "continue")
            agent.unlink()
            self.assertEqual(call("review"), review)
            work = root / "runs/intent-1/development/attempt-001/worktree"
            (work / "app.js").write_text("changed after review")
            proc = subprocess.run([sys.executable, str(EXT), "review"],
                                  input=json.dumps(req), text=True, capture_output=True, env=env)
            self.assertNotEqual(proc.returncode, 0)


if __name__ == "__main__":
    unittest.main()
