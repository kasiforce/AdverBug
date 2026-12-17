import subprocess
import os
import sys
import json
import re
import shlex
import sqlite3
from collections import Counter
from argparse import ArgumentParser
from pathlib import Path



def syntax_analyse(data_file):
    with open(data_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    total = 0
    syntax_correct = 0

    for item in data:
        test_code = item.get("generated_tests", "")
        for test in test_code:
            if not test.strip():
                continue

            total += 1
            try:
                compile(test, '<string>', 'exec')
                syntax_correct += 1
            except Exception as e:
                pass

    return {"total": total, "syntax_correct": syntax_correct, "syntax_correct_rate": syntax_correct / total if total else None}


def create_and_run_py(dockerfile_path, gen_tests_dir, cover_source, project_root, data_file, image="repo-with-test", skip_build=False, resume_cache=None, serial_cache=False, output_dir=None, container_name=None, mutmut_version=None):
    cwd = os.getcwd()
    mutmut_version = mutmut_version or ('3.8.0' if Path(project_root).name == 'pylint' else '2.5.1')
    print(f"当前工作目录: {cwd}")

    with open(data_file, 'r', encoding='utf-8') as f:
        data = json.load(f)

    # Original generation files are lists; repaired files use items/repair_history.
    if isinstance(data, list):
        fix_data = data
    else:
        fix_data = []
        for func in data['items']:
            history = func.get('repair_history', [])
            code = history[-1]['test_code'] if history else ''
            if code.strip():
                fix_data.append({**func, 'generated_tests': [code]})
    is_repaired = isinstance(data, dict)
    normalized_dir = Path('test_results/python_mut_inputs')
    normalized_dir.mkdir(parents=True, exist_ok=True)
    fix_data_path = str(normalized_dir / (Path(data_file).stem + '.json'))
    Path(fix_data_path).write_text(json.dumps(fix_data, indent=2, ensure_ascii=False), encoding='utf-8')
    container_data_path = '/testbed/mutation_input.json'
    source_files = set()
    for func in fix_data:
        rel_root = func.get('project_root', '').split('projects/', 1)[-1].split('/', 1)
        prefix = rel_root[1] if len(rel_root) > 1 else ''
        source_files.add(str(Path(prefix) / func['src_file']))
    mutation_paths = shlex.quote(','.join(sorted(source_files)))
    test_directories = set()
    for func in fix_data:
        rel_root = func.get('project_root', '').split('projects/', 1)[-1].split('/', 1)
        prefix = rel_root[1] if len(rel_root) > 1 else ''
        test_path = Path(prefix if prefix != 'src' else '') / func['test_file']
        for index, part in enumerate(test_path.parts):
            if part in ['test', 'tests', 'gen_tests']:
                test_directories.add(str(Path(*test_path.parts[:index + 1])))
                break
        else:
            test_directories.add(str(test_path.parent))
    mutation_test_dirs = shlex.quote(':'.join(sorted(test_directories)))

    syntax_report = syntax_analyse(fix_data_path)

    project_dir = os.path.join(cwd, project_root)

    # 确保 test_results 目录
    test_results_dir = os.path.join(cwd, "test_results", "python")
    repo_name = project_root
    if "/" in project_root:
        repo_name = project_root.split("/")[1]
    test_results_dir = os.path.join(test_results_dir, repo_name)

    spec = "specification" if "specification" in data_file else ""
    model = data_file.replace(".json","").split('_')[-1]
    framework = data_file.replace(".json","").split('_')[-2]
    mut_dir = framework + '_' + model + "_mut"
    if spec:
        mut_dir = spec + '_' + mut_dir
    if is_repaired:
        mut_dir += '_fix'
    test_results_dir = os.path.join(test_results_dir, mut_dir)
    if output_dir:
        test_results_dir = os.path.abspath(output_dir)
    print(test_results_dir)
    os.makedirs(test_results_dir, exist_ok=True)
    import hashlib
    manifest = {"input": data_file, "input_sha256": hashlib.sha256(Path(data_file).read_bytes()).hexdigest(),
                "input_variant": "repaired_last_history" if is_repaired else "original",
                "tasks": len(fix_data), "input_tasks": len(data["items"]) if is_repaired else len(data),
                "omitted_empty_repair_entries": [{k: f.get(k) for k in ["src_file", "name", "class_name", "repair_status"]} for f in data["items"] if not f.get("repair_history") or not f["repair_history"][-1].get("test_code", "").strip()] if is_repaired else [],
                "image": image, "dockerfile": dockerfile_path,
                "syntax_report": syntax_report, "mutmut_version": mutmut_version, "serial_cache": serial_cache,
                "resume_cache": resume_cache, "container_name": container_name,
                "evaluation_sources": {str(p): hashlib.sha256(Path(p).read_bytes()).hexdigest() for p in
                    ["eval_py_mut.py", "gen_test/run_mutmut.py", "gen_test/delete_py_fail_test.py", "gen_test/gen_py_test.py", "gen_test/run_mutmut3.py", "gen_test/audit_mutmut_interruptions.py"]},
                "test_directories": sorted(test_directories), "score_scope": "selected source files; no coverage filter"}
    Path(test_results_dir, 'input_manifest.json').write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding='utf-8')

    


    # 构建镜像
    print("开始构建镜像...")
    try:
        if not skip_build:
            # These project Dockerfiles clone source and do not COPY host files.
            # Send the original Dockerfile verbatim without uploading result directories.
            subprocess.run(
                ["docker", "build", "-t", image, "-"],
                input=Path(dockerfile_path).read_text(encoding='utf-8'),
                text=True, check=True, cwd=cwd,
            )
    except subprocess.CalledProcessError as e:
        print(f"镜像构建失败: {e}")
        sys.exit(1)

    print("镜像构建成功")

    extra_options = []
    if resume_cache:
        extra_options += ["-v", f"{os.path.abspath(resume_cache)}:/resume_checkpoint.sqlite:ro"]
    if serial_cache:
        extra_options += ["-e", "CCF_MUTMUT_SERIAL=1", "-e", "CCF_MUTMUT_CHECKPOINT_DIR=/results"]
    if container_name:
        extra_options += ["--name", container_name]
    # 运行测试
    print("运行测试...")
    try:
        subprocess.run([
            "docker", "run", "--rm", *extra_options,
            "-v", f"{test_results_dir}:/results",
            "-v", f"{cwd}/gen_test/gen_py_test.py:/testbed/gentests_files.py:ro",
            # "-v", "setup.cfg:/testbed/setup.cfg",
            "-v", f"{os.path.abspath(fix_data_path)}:{container_data_path}:ro",
            "-v", f"{cwd}/gen_test/delete_py_fail_test.py:/testbed/delete_fail.py:ro",
            "-v", f"{cwd}/gen_test/run_mutmut.py:/testbed/run_mutmut.py:ro",
            "-v", f"{cwd}/gen_test/run_mutmut3.py:/testbed/run_mutmut3.py:ro",
            "-v", f"{cwd}/gen_test/audit_mutmut_interruptions.py:/testbed/audit_mutmut_interruptions.py:ro",
            image,
            "bash", "-c", f"""
            cd /testbed
            git rev-parse HEAD > /results/project_commit.txt
            python --version > /results/python_version.txt

            pip install pytest==8.3.5 pytest-json-report pytest-timeout coverage pytest-asyncio==0.25.3 pytest-mock pycares tomli toml mutmut=={mutmut_version} || exit 1

            python /testbed/gentests_files.py \
                --project-root /testbed \
                --data-path {container_data_path}

            # ======================
            # 1. coverage + pytest
            #  --source=markitdown_sample_plugin\
            # ======================
            coverage run \
                --omit="test_*.py,*_test.py,*/tests/*,*/test/*,*/gen_tests/*" \
                -m pytest \
                -o asyncio_default_fixture_loop_scope=function --import-mode=importlib \
                --continue-on-collection-errors \
                --timeout=2 \
                -q --disable-warnings --tb=no \
                --json-report \
                --json-report-file=/results/report.json

            # coverage json -o /results/coverage.json

            python /testbed/delete_fail.py /results/report.json --yes

            # Keep report.json unchanged; verify the filtered mutation baseline separately.
            baseline_clean=0
            for cleanup_round in 1 2 3; do
                python -m pytest -o asyncio_default_fixture_loop_scope=function --import-mode=importlib \
                    --continue-on-collection-errors --timeout=2 -q --disable-warnings --tb=short \
                    --json-report --json-report-file=/results/mutation_baseline_$cleanup_round.json
                if [ $? -eq 0 ]; then baseline_clean=1; break; fi
                python /testbed/delete_fail.py /results/mutation_baseline_$cleanup_round.json --yes || exit 1
            done
            if [ "$baseline_clean" -ne 1 ]; then
                echo "Mutation baseline still fails after cleanup; see mutation_baseline reports."
                exit 1
            fi

            # mutmut run || true
            # MUTMUT_RUNNER="python -m pytest -o asyncio_default_fixture_loop_scope=function --import-mode=importlib --continue-on-collection-errors --timeout=2 -q --disable-warnings --tb=no" \
            # mutmut run packages/  || true
            # mutmut run --paths-to-mutate "packages/markitdown/src/markitdown/converters/_transcribe_audio.py,packages/markitdown/src/markitdown/_stream_info.py,packages/markitdown/src/markitdown/converters/_youtube_converter.py,packages/markitdown/src/markitdown/converters/_outlook_msg_converter.py,packages/markitdown/src/markitdown/converter_utils/docx/pre_process.py,packages/markitdown/src/markitdown/converters/_doc_intel_converter.py,packages/markitdown-sample-plugin/src/markitdown_sample_plugin/_plugin.py,packages/markitdown/src/markitdown/converter_utils/docx/math/omml.py,packages/markitdown-mcp/src/markitdown_mcp/__main__.py,packages/markitdown/src/markitdown/_markitdown.py,packages/markitdown/src/markitdown/converters/_epub_converter.py" --runner "python -m pytest /testbed/packages/markitdown-sample-plugin/test /testbed/packages/markitdown/test /testbed/packages/markitdown-mcp/test -o asyncio_default_fixture_loop_scope=function --import-mode=importlib --continue-on-collection-errors --timeout=2 -q --disable-warnings --tb=no"
            if [ "{mutmut_version}" = "3.8.0" ]; then
                python /testbed/run_mutmut3.py --paths {mutation_paths} --results /results
            else
            if [ -f /resume_checkpoint.sqlite ]; then cp /resume_checkpoint.sqlite /testbed/.mutmut-cache; fi
            python /testbed/run_mutmut.py run --paths-to-mutate {mutation_paths} --tests-dir {mutation_test_dirs} --runner "python -m pytest -o asyncio_default_fixture_loop_scope=function --import-mode=importlib --continue-on-collection-errors --timeout=2 -q --disable-warnings --tb=no"
            mutation_exit=$?
            echo "$mutation_exit" > /results/mutmut_exit_code.txt
            if [ -f .mutmut-cache ]; then cp .mutmut-cache /results/.mutmut-cache; fi

            
            python /testbed/run_mutmut.py results > /results/mutmut_results.txt
            python /testbed/run_mutmut.py junitxml > /results/test.xml
            fi

#             # ======================
#             # 2. mutmut config
#             # ======================

#             cat >> setup.cfg << 'EOF'
# [mutmut]
# paths_to_mutate = packages/markitdown/src
# backup = False
# runner = python -m pytest --rootdir=/testbed -o asyncio_default_fixture_loop_scope=function --import-mode=importlib \
#                 --continue-on-collection-errors \
#                 --timeout=10 \
#                 -q --disable-warnings --tb=no 
# do_not_mutate=
#     */tests/*
#     */test/*
#     */gen_tests/*
# EOF


#             # export MUTMUT_CONFIG=mutmut.cfg

#             # ======================
#             # 3. run mutmut
#             # ======================
#             mutmut run || true

#             # ======================
#             # 4. save results
#             # ======================
#             python /testbed/run_mutmut.py results > /results/mutmut_results.txt
            
            """
        ], check=True, cwd=cwd)


        # compile, testcase = calculate_compile_pass_rate(test_results_dir + "/report.json")
        # compile["compile_pass_rate"] = compile["compile_pass"] / syntax_report["total"]
        # coverage = get_coverage_rate(test_results_dir + "/coverage.json", data_file, project_root)
        # summary = syntax_report | compile | testcase | coverage
        # summary = compile | coverage
        mutation = parse_mutmut_results(os.path.join(test_results_dir, "mutmut_results.txt"))
        with open(test_results_dir + "/mut.json", 'w', encoding='utf-8') as f:
            json.dump(mutation, f, indent=2, ensure_ascii=False)

    except subprocess.CalledProcessError as e:
        print(f"测试运行失败: {e}")
        sys.exit(1)

    print("测试完成")
    print(f"报告位置: {test_results_dir}")

def parse_mutmut_results(results_file):
    """Read real mutmut 2 cache states; text keyword counts are not mutant counts."""
    modern_report = Path(results_file).parent / 'mutmut3_report.json'
    if modern_report.exists():
        return json.loads(modern_report.read_text())
    result = {"tool": "mutmut", "mutation_score": None}
    cache = Path(results_file).parent / '.mutmut-cache'
    if not cache.exists():
        return {**result, "status": "missing_mutation_cache"}
    try:
        with sqlite3.connect(f'file:{cache.resolve()}?mode=ro', uri=True) as db:
            counts = Counter(dict(db.execute('SELECT status, COUNT(*) FROM Mutant GROUP BY status')))
        killed, survived = counts['ok_killed'], counts['bad_survived']
        exit_file = cache.parent / 'mutmut_exit_code.txt'
        exit_code = int(exit_file.read_text().strip()) if exit_file.exists() else None
        valid = exit_code is not None and 0 <= exit_code <= 14 and not (exit_code & 1) and not counts['untested']
        denominator = killed + survived
        return {**result, 'status': ('completed' if denominator else 'no_effective_mutants') if valid else 'incomplete',
                'status_counts': dict(counts), 'total_mutants': sum(counts.values()),
                'killed_mutants': killed, 'survived_mutants': survived,
                'timeout_mutants': counts['bad_timeout'], 'suspicious_mutants': counts['ok_suspicious'],
                'mutmut_exit_code': exit_code,
                'mutation_score': killed / denominator if valid and denominator else None}
    except (sqlite3.Error, ValueError) as exc:
        return {**result, 'status': 'invalid_mutation_cache', 'error': str(exc)}


def load_data_file(data_path, project_root):
    """加载 data_file.json，返回文件路径集合和函数标识集合"""
    with open(data_path, 'r', encoding='utf-8') as f:
        data = json.load(f)

    file_paths = set()
    func_keys = set()
    print(project_root)

    for entry in data:
        # print(entry.get("project_root", ''))
        src_file = entry.get('src_file')
        if not src_file:
            continue
        project_root1 = entry.get('project_root').split(project_root)[-1].split('/', 1)[-1]  # 提取相对路径
        src_file = os.path.join(project_root1, src_file)
        file_paths.add(src_file)

        name = entry.get('name', '')
        class_name = entry.get('class_name')
        if class_name:
            func_name = f"{class_name}.{name}"
        else:
            func_name = name
        func_key = f"{src_file}:{func_name}"
        func_keys.add(func_key)

    return file_paths, func_keys

import json

def get_coverage_rate(coverage_file, data_file, project_root):
    """
    仅统计：
      - 文件级：行覆盖率、分支覆盖率
      - 函数级：行覆盖率、分支覆盖率
      - 汇总：所有文件 / 所有函数的行、分支覆盖率
    """

    focal_files, focal_funcs = load_data_file(data_file, project_root)

    with open(coverage_file, "r", encoding="utf-8") as f:
        report = json.load(f)

    result = {
        "filtered_stats": {
            "file": {
                "total_lines": 0,
                "covered_lines": 0,
                "total_branches": 0,
                "covered_branches": 0
            },
            "function": {
                "total_lines": 0,
                "covered_lines": 0,
                "total_branches": 0,
                "covered_branches": 0
            }
        },
        "file_coverage": {},
        "function_coverage": {}
    }

    # ===== 文件级汇总计数 =====
    total_file_lines = 0
    covered_file_lines = 0
    total_file_branches = 0
    covered_file_branches = 0

    # ===== 函数级汇总计数 =====
    total_func_lines = 0
    covered_func_lines = 0
    total_func_branches = 0
    covered_func_branches = 0

    for file_path, file_data in report.get("files", {}).items():
        if file_path not in focal_files:
            continue
        summary = file_data.get("summary", {})

        # ---------- 文件级 ----------
        f_total_lines = int(summary.get("num_statements", 0) or 0)
        f_covered_lines = int(summary.get("covered_lines", 0) or 0)
        f_total_branches = int(summary.get("num_branches", 0) or 0)
        f_covered_branches = int(summary.get("covered_branches", 0) or 0)

        file_line_pct = round((f_covered_lines / f_total_lines) * 100, 2) if f_total_lines else 0.0
        file_branch_pct = round((f_covered_branches / f_total_branches) * 100, 2) if f_total_branches else 0.0

        result["file_coverage"][file_path] = {
            "covered_line": f_covered_lines,
            "total_line": f_total_lines,
            "line_coverage": file_line_pct,
            "covered_branch": f_covered_branches,
            "total_branch": f_total_branches,
            "branch_coverage": file_branch_pct
        }

        total_file_lines += f_total_lines
        covered_file_lines += f_covered_lines
        total_file_branches += f_total_branches
        covered_file_branches += f_covered_branches

        # ---------- 函数级 ----------
        for func_name, func_data in (file_data.get("functions") or {}).items():
            if f"{file_path}:{func_name}" not in focal_funcs:
                continue
            if not func_name:
                continue

            s = func_data.get("summary", {})
            fn_total_lines = int(s.get("num_statements", 0) or 0)
            fn_covered_lines = int(s.get("covered_lines", 0) or 0)
            fn_total_branches = int(s.get("num_branches", func_data.get("num_branches", 0)) or 0)
            fn_covered_branches = int(s.get("covered_branches", func_data.get("covered_branches", 0)) or 0)

            fn_line_pct = round((fn_covered_lines / fn_total_lines) * 100, 2) if fn_total_lines else 0.0
            fn_branch_pct = round((fn_covered_branches / fn_total_branches) * 100, 2) if fn_total_branches else 0.0

            key = f"{file_path}:{func_name}"
            result["function_coverage"][key] = {
                "covered_line": fn_covered_lines,
                "total_line": fn_total_lines,
                "line_coverage": fn_line_pct,
                "covered_branch": fn_covered_branches,
                "total_branch": fn_total_branches,
                "branch_coverage": fn_branch_pct
            }

            total_func_lines += fn_total_lines
            covered_func_lines += fn_covered_lines
            total_func_branches += fn_total_branches
            covered_func_branches += fn_covered_branches

    # ===== 汇总覆盖率 =====
    if total_file_lines > 0:
        # result["filtered_stats"]["file_line_coverage"] = round(
        #     covered_file_lines / total_file_lines * 100, 2
        # )
        result["filtered_stats"]["file"]["total_lines"] = total_file_lines
        result["filtered_stats"]["file"]["covered_lines"] = covered_file_lines
    if total_file_branches > 0:
        # result["filtered_stats"]["file_branch_coverage"] = round(
        #     covered_file_branches / total_file_branches * 100, 2
        # )
        result["filtered_stats"]["file"]["total_branches"] = total_file_branches
        result["filtered_stats"]["file"]["covered_branches"] = covered_file_branches
    if total_func_lines > 0:
        # result["filtered_stats"]["function_line_coverage"] = round(
        #     covered_func_lines / total_func_lines * 100, 2
        # )
        result["filtered_stats"]["function"]["total_lines"] = total_func_lines
        result["filtered_stats"]["function"]["covered_lines"] = covered_func_lines
    if total_func_branches > 0:
        # result["filtered_stats"]["function_branch_coverage"] = round(
        #     covered_func_branches / total_func_branches * 100, 2
        # )
        result["filtered_stats"]["function"]["total_branches"] = total_func_branches
        result["filtered_stats"]["function"]["covered_branches"] = covered_func_branches

    return result


def calculate_compile_pass_rate(report_file):
    with open(report_file, 'r') as f:
        report = json.load(f)

    # 统计模块级收集器
    modules = []
    for collector in report.get('collectors', []):
        nodeid = collector.get('nodeid', '')

        # 判断是否为模块（文件）收集器
        # 1. nodeid以.py结尾
        # 2. 不包含::（不是类或函数收集器）
        # 3. 不是目录（type不是Dir）
        if (nodeid.endswith('.py') and
                '::' not in nodeid and
                collector.get('result') is not None):  # 确保是收集器节点
            print(nodeid)
            modules.append({
                'nodeid': nodeid,
                'outcome': collector.get('outcome'),
                'longrepr': collector.get('longrepr', '')
            })

    total = len(modules)
    passed = sum(1 for m in modules if m['outcome'] == 'passed')
    # failed = total - passed

    # print(f"总模块数: {total}")
    print(f"成功导入: {passed}")
    # print(f"导入失败: {failed}")
    # print(f"编译通过率: {passed/total*100:.2f}%")
    testcase = report.get('summary', {})
    if testcase['total']==0:
        testcase['test_pass_rate'] = 0
        testcase['run_pass_rate'] = 0
    else:
        testcase['test_pass_rate'] = testcase.get('passed', 0) / testcase['total']
        testcase['run_pass_rate'] = (testcase.get('total', 0) - testcase.get('error', 0)) / testcase['total']
    testcase = {
        "testcase": testcase
    }
    compile = {
        # "total files": total,
        "compile_pass": passed
    }



    return compile, testcase



if __name__ == "__main__":
    parser = ArgumentParser(description="Evaluate original or repaired generated Python tests with mutmut.")
    parser.add_argument('--dockerfile-path', default='output/flask/dockerfile')
    parser.add_argument('--project-root', default='projects/flask')
    parser.add_argument('--data-file', required=True)
    parser.add_argument('--image', default='repo-with-test')
    parser.add_argument('--skip-build', action='store_true', help='Reuse the specified existing project image.')
    parser.add_argument('--resume-cache', help='Resume a saved mutmut cache for identical inputs and project version.')
    parser.add_argument('--serial-cache', action='store_true', help='Use one process for mutation-cache access.')
    parser.add_argument('--output-dir', help='Save this run separately from previous attempts.')
    parser.add_argument('--container-name', help='Name the experiment container for monitoring and stopping.')
    parser.add_argument('--mutmut-version', choices=['2.5.1', '3.8.0'], help='Default: 3.8.0 for pylint, 2.5.1 otherwise.')
    args = parser.parse_args()
    create_and_run_py(args.dockerfile_path, '', '', args.project_root, args.data_file,
                      image=args.image, skip_build=args.skip_build, resume_cache=args.resume_cache, serial_cache=args.serial_cache, output_dir=args.output_dir, container_name=args.container_name, mutmut_version=args.mutmut_version)
