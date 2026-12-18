"""Resume missing GPT source evaluations using the corrected per-target images."""

import json
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
import eval_java
import eval_js
import eval_py

BASE = ROOT / "eval_results/lloc50_cross_language"
OUT = BASE / "gpt_6_luna_src_src"
INPUT = ROOT / "results/lloc50_cross_language/gpt_6_luna_src"
MISSING = OUT / "missing_targets.json"


def read(path):
    return json.loads(path.read_text())


def save(path, value):
    temp = path.with_suffix(".tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n")
    temp.replace(path)


def evaluate(job):
    lang, project, index, item, image = job
    options = dict(image=image, item=item, index=index, output_dir=OUT / lang / project,
                   timeout=1200, keep_logs=False)
    if lang == "java":
        item["syntax_evaluation"] = eval_java.analyse_java_syntax(item)
        result = eval_java.evaluate_instance(**options, jacoco_version=eval_java.DEFAULT_JACOCO_VERSION,
                                             keep_individual_xml=False)
    elif lang == "python":
        item["syntax_evaluation"] = eval_py.analyse_python_syntax(item)
        result = eval_py.evaluate_instance(**options, test_timeout=60, keep_individual_json=False,
                                           install_eval_deps=True)
    else:
        result = eval_js.evaluate_instance(**options, test_timeout=60, coverage_provider="babel",
                                           install_eval_deps=True)
        item["syntax_evaluation"] = result.get("syntax", {})
    item["evaluation"] = result
    return result


def main():
    jobs = []
    projects = {}
    pending = {(r["language"], r["project"], r["index"]): r for r in read(MISSING)}
    for (lang, project, index), record in pending.items():
        directory = OUT / lang / project
        if directory not in projects:
            data = read(INPUT / lang / (project + ".json"))
            env = read(BASE / "deepseek_flash_src_src" / lang / project / "summary.json")
            info = read(directory / "summary.json")
            old = read(directory / "evaluated_results.json")
            rows = dict(zip(info["target_indices"], old, strict=True))
            assert all(all(row[k] == v for k, v in data[i].items()) for i, row in rows.items())
            projects[directory] = data, env, info, rows
        data, env, info, rows = projects[directory]
        item = data[index]
        assert all(record[k] == item[k] for k in ("name", "src_file", "start_line", "end_line"))
        assert index not in rows
        image = env["image_overrides"].get(str(index), env["image"])
        jobs.append((lang, project, index, item, image))

    with ThreadPoolExecutor(max_workers=8) as pool:
        tasks = {pool.submit(evaluate, job): job for job in jobs}
        for future in as_completed(tasks):
            lang, project, index, item, image = tasks[future]
            result = future.result()
            print(lang, project, index, result.get("failure_stage"), result.get("test_pass"),
                  result.get("container_exit_code"), flush=True)
            if result.get("container_exit_code") in (125, 126, 127, 137) or result.get("compile_exit_code") is None:
                continue
            directory = OUT / lang / project
            data, env, info, rows = projects[directory]
            rows[index] = item
            info.setdefault("image", image)
            if image != info["image"]:
                info.setdefault("image_overrides", {})[str(index)] = image
            info["target_indices"] = sorted(rows)
            info["evaluated_count"] = len(rows)
            evaluations = [r["evaluation"] for r in rows.values()]
            for key in ("compile_pass", "test_pass"):
                info[key + "_count"] = sum(e.get(key) is True for e in evaluations)
            info["exec_count"] = sum(bool(e.get("coverage_data") or e.get("jacoco_exec")) for e in evaluations)
            save(directory / "evaluated_results.json", [rows[i] for i in sorted(rows)])
            save(directory / "summary.json", info)
            del pending[lang, project, index]
            save(MISSING, list(pending.values()))
    return bool(pending)


if __name__ == "__main__":
    sys.exit(main())
