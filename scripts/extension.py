"""Blackout external extensions. One JSON request on stdin, one response on stdout."""
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys


def run(args, cwd=None, input_text=None, check=True):
    return subprocess.run(args, cwd=cwd, input=input_text, text=True,
                          capture_output=True, check=check)


def run_path(req):
    root = Path(os.environ["BLACKOUT_TODO_RUN_DIR"]).expanduser().resolve()
    parts = [req["intent_id"], req["step_id"], req["attempt_id"]]
    if not all(isinstance(p, str) and re.fullmatch(r"[a-zA-Z0-9_-]+", p) for p in parts):
        raise ValueError("Invalid run identity")
    return root.joinpath(*parts)


def develop(req):
    source = Path(os.environ["BLACKOUT_TODO_APP_DIR"]).expanduser().resolve()
    folder = run_path(req)
    folder.mkdir(parents=True, exist_ok=False)
    work = folder / "worktree"
    # Each attempt gets its own detached worktree and index.
    run(["git", "worktree", "add", "--detach", str(work), "HEAD"], cwd=source)
    feedback = []
    step_root = folder.parent
    for previous in sorted(step_root.iterdir()):
        if previous != folder and previous.is_dir():
            for name in ("tests.json", "review.json"):
                report = previous / name
                if report.is_file():
                    feedback.append(report.read_text()[:20000])
    prompt = ("Implement this intent in the current repository. Preserve existing behavior. "
              "Do not commit, push or modify files outside this worktree.\n\n"
              + req["original_markdown"] + "\nPrevious evaluation reports:\n"
              + "\n".join(feedback))
    if req.get("human_response"):
        prompt += "\nHuman feedback: " + req["human_response"]["text"]
    run([os.environ.get("BLACKOUT_CODEX", "codex"), "exec", "--sandbox",
         "workspace-write", "-"], cwd=work, input_text=prompt)
    run(["git", "add", "-A"], cwd=work)
    diff = run(["git", "diff", "--cached", "--binary", "--no-ext-diff", "HEAD"], cwd=work).stdout
    if not diff.strip():
        raise ValueError("Development produced no changes")
    patch = folder / "change.diff"
    patch.write_text(diff)
    return {"status": "ok", "output_markdown": "Implementation prepared in an isolated worktree.",
            "artifact_refs": [str(patch)]}


def evidence(name, observations, path):
    result = {"evaluator": name, "status": "ok", "observations": observations,
              "artifact_ref": str(path)}
    path.write_text(json.dumps(result, indent=2))
    return result


def patch_digest(folder):
    patch = folder / "change.diff"
    work = folder / "worktree"
    actual = run(["git", "diff", "--cached", "--binary", "--no-ext-diff", "HEAD"], cwd=work).stdout
    unstaged = run(["git", "diff", "--no-ext-diff"], cwd=work).stdout
    untracked = run(["git", "ls-files", "--others", "--exclude-standard"], cwd=work).stdout
    if unstaged or untracked or actual != patch.read_text():
        raise ValueError("Worktree changed after development")
    return hashlib.sha256(actual.encode()).hexdigest()


def cached(path, digest):
    if path.is_file():
        report = json.loads(path.read_text())
        if report.get("observations", {}).get("patch_sha256") != digest:
            raise ValueError("Evaluation does not match the current patch")
        return report
    return None


def tests(req):
    folder = run_path(req)
    work = folder / "worktree"
    if not work.is_dir():
        raise ValueError("Missing development worktree")
    digest = patch_digest(folder)
    previous = cached(folder / "tests.json", digest)
    if previous:
        return previous
    proc = run(["node", "--test", "tests.mjs"], cwd=work, check=False)
    log = proc.stdout + "\n" + proc.stderr
    # Node can exit zero while skipping tests. Expose that to the policy.
    skipped = bool(re.search(r"# skipped [1-9][0-9]*", log))
    return evidence("tests", {"patch_sha256": digest, "passed": proc.returncode == 0, "skipped": skipped,
                             "exit_code": proc.returncode, "log": log[-30000:]},
                    folder / "tests.json")


def review(req):
    folder = run_path(req)
    patch = folder / "change.diff"
    if not patch.is_file():
        raise ValueError("Missing patch")
    digest = patch_digest(folder)
    previous = cached(folder / "review.json", digest)
    if previous:
        return previous
    output = folder / "pr-agent-review.json"
    if output.exists():
        output.unlink()
    run([os.environ.get("BLACKOUT_PR_AGENT", "pr-agent"), "--diff-file", str(patch),
         "--json-output", str(output), "review"], cwd=folder)
    if not output.is_file():
        raise ValueError("PR-Agent did not produce a JSON review")
    raw = json.loads(output.read_text())
    body = raw.get("review") if isinstance(raw, dict) else None
    if not isinstance(body, dict) or not isinstance(body.get("key_issues_to_review"), list):
        raise ValueError("Unrecognized PR-Agent review schema")
    return evidence("code-review", {"patch_sha256": digest, "findings": body["key_issues_to_review"],
                                    "review": body}, folder / "review.json")


def policy(req):
    reports = {e["evaluator"]: e for e in req.get("evidence", [])}
    def decision(action, reason, **extra):
        return {"action": action, "reason": reason, **extra}
    if not all(n in reports and reports[n].get("status") == "ok"
               for n in ("tests", "code-review")):
        return decision("escalate", "Required evidence is missing.",
                        human_request="Check the missing evaluation evidence.")
    t = reports["tests"]["observations"]
    if t.get("passed") is not True:
        return decision("retry", "Automated tests failed.")
    findings = reports["code-review"]["observations"].get("findings")
    if t.get("skipped") or not isinstance(findings, list):
        return decision("escalate", "Evaluation needs verification.",
                        human_request="Review skipped tests or incomplete code review.")
    review_body = reports["code-review"]["observations"].get("review", {})
    security = str(review_body.get("security_concerns") or "").strip().lower()
    risk = review_body.get("risk_level")
    needs_review = bool(findings) or risk == "high" or security not in ("", "no", "none", "n/a")
    if needs_review:
        response = req.get("human_response") or {}
        if response.get("text") == "approve":
            return decision("continue", "Human approved the review findings.")
        if response.get("text") == "retry":
            return decision("retry", "Human requested changes.")
        if response.get("text") == "stop":
            return decision("stop", "Human stopped the intent.")
        return decision("escalate", "Code review reported findings.",
                        human_request="Review findings and reply approve, retry or stop.")
    return decision("continue", "Tests passed and review reported no findings.")


if __name__ == "__main__":
    try:
        request = json.load(sys.stdin)
        handlers = {"develop": develop, "tests": tests, "review": review, "policy": policy}
        result = handlers[sys.argv[1]](request)
        print(json.dumps(result))
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        sys.exit(1)
