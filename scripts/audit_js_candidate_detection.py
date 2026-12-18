"""Run source-only Jest suites against historical JS mutations in isolated containers."""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
if __name__ != "__main__" or sys.argv[1:] != ["worker"]:
    from eval.eval_js import _stage_item

DATA = Path("lloc50_cross_language")
BASE = ROOT / "test_results" / DATA
OUT = ROOT / "analysis_artifacts" / DATA / "js_candidate_detection"


def read(path):
    return json.loads(path.read_text())


def identity(row):
    return tuple(row[k] for k in ("src_file", "name", "start_line", "end_line", "code"))


def jobs():
    for model in ("deepseek_flash", "gpt_6_luna"):
        for path in sorted((ROOT / "eval_results" / DATA / (model + "_src_src/js")).glob("*/evaluated_results.json")):
            project = path.parent.name
            image = read(path.parent / "summary.json")["image"]
            tests = {identity(r): r for r in read(path)}
            accepted = {r.get("replay_key"): r["buggy_code"][0] for r in read(BASE / "js" / project / "final_results.json")}
            for p in sorted((BASE / "history/javascript/lloc50_reviewed_20261216" / project).glob("entry_*/filter_stats.json")):
                row = read(p.parent / "input.json")[0]
                test = tests[identity(row)]
                bugs = {}
                for a in read(p)[0]["attempts"]:
                    code = a.get("bug_code")
                    if not code:
                        continue
                    key = f"javascript/{project}/{p.parent.name}/attempt_{a['attempt']:02d}"
                    bugs[key] = dict(code=code, accepted=key in accepted, outcome=a["outcome"])
                    if key in accepted:
                        assert accepted[key].strip() == code.strip()
                if bugs:
                    yield model, project, p.parent.name, image, test, bugs


def worker():
    import os
    import shutil
    os.chdir("/testbed")
    stage = Path("/audit")
    data = read(stage / "job.json")
    shutil.copytree(stage / "files", ".", dirs_exist_ok=True)
    if data["project"] == "CyberChef":
        subprocess.run(["npx", "grunt", "configTests"], stdout=subprocess.DEVNULL, check=True, timeout=90)
    tests = (stage / "test_files.txt").read_text().splitlines()
    jest = next((p for p in ("node_modules/.bin/jest", ".adverbug_jest_runtime/node_modules/.bin/jest") if Path(p).exists()), "jest")
    cmd = [jest, "--runTestsByPath", *tests, *["--testMatch=**/" + t for t in tests],
           "--runInBand", "--forceExit", "--json", "--outputFile=/tmp/report.json",
           "--modulePathIgnorePatterns=/testbed/tests/fixtures/", "--modulePathIgnorePatterns=/testbed/test/fixtures/", "--testTimeout=60000"]
    os.environ.update(ADVER_TRACE_DISABLED="1", NODE_OPTIONS=os.getenv("NODE_OPTIONS", "") + " --experimental-vm-modules")
    src = Path(data["src_file"])
    original = src.read_text()
    old = data["code"]
    lines = original.splitlines(True)
    start = sum(map(len, lines[:data["start_line"] - 1]))
    end = sum(map(len, lines[:data["end_line"]]))
    if original[start:end].count(old) != 1:
        assert original.count(old) == 1
        start, end = 0, len(original)
    result = {}
    for key, bug in [("original", None), *data["bugs"].items()]:
        if bug:
            replacement = bug["code"].rstrip("\n") + ("\n" if old.endswith("\n") else "")
            src.write_text(original[:start] + original[start:end].replace(old, replacement, 1) + original[end:])
        report = Path("/tmp/report.json")
        report.unlink(missing_ok=True)
        try:
            proc = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=95)
            r = read(report) if report.exists() else {}
            passed, failed = r.get("numPassedTests", 0), r.get("numFailedTests", 0)
            errors = [msg for s in r.get("testResults", []) for a in s["assertionResults"] for msg in a.get("failureMessages", [])]
            status = "pass" if passed and not proc.returncode and not failed else "error"
            if failed and errors:
                status = "timeout" if all("Exceeded timeout" in m for m in errors) else "detected"
            result[key] = dict(status=status, passed=passed, failed=failed, error=next(iter(errors), "" if status=="pass" else (str(r.get("testResults", "")) or proc.stderr.decode(errors="replace")))[:450])
        except subprocess.TimeoutExpired:
            result[key] = dict(status="timeout")
        if key == "original" and result[key]["status"] != "pass":
            break
    print(json.dumps(result))


def audit(job):
    model, project, entry, image, test, bugs = job
    dest = OUT / model / project / (entry + ".json")
    if dest.exists() and read(dest).get("results", {}).get("original", {}).get("status", "pass") == "pass":
        return
    ev = test["evaluation"]
    info = dict(name=test["name"], image=image, coverage=((ev.get("coverage") or {}).get("target_function") or {}).get("line"),
                bugs={k: dict(accepted=v["accepted"], outcome=v["outcome"]) for k,v in bugs.items()})
    if ev["test_pass"]:
        with tempfile.TemporaryDirectory() as tmp:
            stage = Path(tmp)
            _stage_item(test, stage)
            data = {k:test[k] for k in ("src_file", "code", "start_line", "end_line")}
            data.update(project=project, bugs=bugs)
            (stage / "job.json").write_text(json.dumps(data))
            proc = subprocess.run(["docker", "run", "--pull", "never", "--rm", "--network", "none",
                                   "-v", tmp + ":/audit:ro", "-v", str(Path(__file__).resolve()) + ":/worker.py:ro",
                                   "--entrypoint", "python3", image, "/worker.py", "worker"], capture_output=True, text=True)
            if proc.returncode:
                print(dest, proc.stderr[-400:], flush=True)
                return
            info["results"] = json.loads(proc.stdout)
    dest.parent.mkdir(exist_ok=True, parents=True)
    dest.write_text(json.dumps(info, indent=2))


if __name__ == "__main__":
    if sys.argv[1:] == ["worker"]:
        worker()
    else:
        tasks = list(jobs())
        print(len(tasks), sum(len(t[-1]) for t in tasks), flush=True)
        with concurrent.futures.ThreadPoolExecutor(16) as pool:
            list(pool.map(audit, tasks))
