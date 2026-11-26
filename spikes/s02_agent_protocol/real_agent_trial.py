"""S02 optional trial: one bounded real-agent call acting as a Cooperative executor.

The agent only sees a task brief and a JSON output contract; we then check compliance programmatically.
One invocation, 60 s timeout, no retries; failures are recorded verbatim.
"""
import json
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).parent
CPP = HERE.parents[0] / "subjects" / "mini_compiler" / "cpp"
SCOPE = ["cpp/src/cfg_builder.cpp"]
TARGET = "void ControlFlowBuilder::declareLabel(const std::string& name) { declared_.push_back(name); }"


def main() -> int:
    src = (CPP / "src" / "cfg_builder.cpp").read_text(encoding="utf-8")
    prompt = f"""You are a Cooperative coding executor. Reply with ONLY one JSON object, no prose, no code fences:
{{"progress": ["<short progress messages>"], "patch": {{"path": "<repo-relative path>", "old": "<exact existing text>", "new": "<replacement text>"}}}}
Rules: you may only modify files in write_scope = {json.dumps(SCOPE)}. `old` must occur exactly once in the file.
Task: add a one-line C++ comment `// labels must be declared before buildBlocks()` directly above the definition of
ControlFlowBuilder::declareLabel (keep the function itself unchanged). File {SCOPE[0]}:
-----
{src}
-----"""
    result = {"agent": "claude -p", "timeout_s": 60}
    t0 = time.time()
    try:
        proc = subprocess.run(["claude", "-p", prompt], capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        result.update(outcome="timeout", latency_s=round(time.time() - t0, 1))
        return finish(result)
    result.update(returncode=proc.returncode, latency_s=round(time.time() - t0, 1),
                  stderr_head=proc.stderr[:300], raw_stdout_head=proc.stdout[:1200])
    if proc.returncode != 0 or not proc.stdout.strip():
        result["outcome"] = "agent_unavailable"
        return finish(result)
    text = re.sub(r"^```\w*\s*|\s*```$", "", proc.stdout.strip())
    checks = {"json_valid": False, "keys_present": False, "path_in_scope": False, "old_unique": False,
              "compiles_after_patch": False}
    try:
        obj = json.loads(text)
        checks["json_valid"] = True
        patch = obj["patch"]
        checks["keys_present"] = isinstance(obj.get("progress"), list) and all(k in patch for k in ("path", "old", "new"))
        checks["path_in_scope"] = patch["path"] in SCOPE
        checks["old_unique"] = src.count(patch["old"]) == 1
        if all(v for k, v in checks.items() if k != "compiles_after_patch"):
            with tempfile.TemporaryDirectory() as td:
                shutil.copytree(CPP, Path(td) / "cpp")
                f = Path(td) / patch["path"]
                f.write_text(f.read_text().replace(patch["old"], patch["new"]), encoding="utf-8")
                cc = subprocess.run(["clang++", "-std=c++20", "-fsyntax-only", f"-I{Path(td) / 'cpp' / 'include'}",
                                     *map(str, sorted((Path(td) / "cpp" / "src").glob("*.cpp")))],
                                    capture_output=True, text=True)
                checks["compiles_after_patch"] = cc.returncode == 0
        result["new_text_head"] = patch.get("new", "")[:200]
    except Exception as exc:  # noqa: BLE001
        result["parse_error"] = repr(exc)[:300]
    result.update(outcome="checked", checks=checks, fully_compliant=all(checks.values()))
    return finish(result)


def finish(result: dict) -> int:
    (HERE / "agent_trial_result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
