import subprocess
import os
import sys
import json
import xml.etree.ElementTree as ET
from argparse import ArgumentParser

import csv
import xml.etree.ElementTree as ET

from pathlib import Path
from collections import defaultdict
import tempfile
import re



def syntax_analyse(data_file):
    import javalang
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
                javalang.parse.parse(test)
                syntax_correct += 1
            except Exception as e:
                pass

    return {"total": total, "syntax_correct": syntax_correct, "syntax_correct_rate": syntax_correct / total}


def calculate_test_pass_rate(report_dir):
    """解析 /results/reports 下所有的 JUnit XML"""
    total = 0
    passed = 0
    failures = 0
    errors = 0

    if not os.path.exists(report_dir):
        return {"total": 0, "passed": 0, "failures": 0, "errors": 0, "pass_rate": 0}

    for filename in os.listdir(report_dir):
        if filename.endswith(".xml"):
            try:
                tree = ET.parse(os.path.join(report_dir, filename))
                root = tree.getroot()
                # 有些报告 root 是 testsuite，有些是 testsuites
                suites = [root] if root.tag == 'testsuite' else root.findall('testsuite')
                for suite in suites:
                    total += int(suite.attrib.get('tests', 0))
                    failures += int(suite.attrib.get('failures', 0))
                    errors += int(suite.attrib.get('errors', 0))
            except Exception as e:
                print(f"解析 {filename} 失败: {e}")

    passed = total - failures - errors
    pass_rate = (passed / total) if total > 0 else 0
    return {
        "total": total,
        "passed": passed,
        "failures": failures,
        "errors": errors,
        "pass_rate": pass_rate
    }


def get_coverage_rates(xml_path, output_methods='function_coverage.csv', output_files='file_coverage.csv'):
    """
    解析JaCoCo XML报告，提取方法级和文件级行/分支覆盖率。
    
    Args:
        xml_path (str): jacoco.xml文件路径
        output_methods (str): 输出的方法级CSV文件名
        output_files (str): 输出的文件级CSV文件名
    """
    if not os.path.exists(xml_path):
        return 

    tree = ET.parse(xml_path)
    root = tree.getroot()

    # 存储方法级数据
    methods_data = []
    # 存储文件级行覆盖率（从<sourcefile>解析）
    file_line_coverage = {}
    # 存储文件级分支覆盖率（从<class>累加）
    file_branch_coverage = defaultdict(lambda: {'missed': 0, 'covered': 0})

    # 遍历所有package
    for package in root.findall('package'):
        package_name = package.get('name')  # 如 "org/apache/commons/cli/help"

        # --- 处理每个<class>，提取方法级数据，并累加分⽀到文件级 ---
        for cls in package.findall('class'):
            source_file = cls.get('sourcefilename')
            if source_file:
                file_key = f"{package_name}/{source_file}"  # 用包路径+文件名作为唯一键

                # 累加该类的分支覆盖率（用于文件级）
                branch_counter = cls.find("./counter[@type='BRANCH']")
                if branch_counter is not None:
                    file_branch_coverage[file_key]['missed'] += int(branch_counter.get('missed'))
                    file_branch_coverage[file_key]['covered'] += int(branch_counter.get('covered'))

                # 处理该类下的每个方法
                for method in cls.findall('method'):
                    method_name = method.get('name')
                    method_desc = method.get('desc')  # 方法描述，用于区分重载

                    # 方法行覆盖率
                    line_counter = method.find("./counter[@type='LINE']")
                    if line_counter is not None:
                        line_missed = int(line_counter.get('missed'))
                        line_covered = int(line_counter.get('covered'))
                    else:
                        line_missed = line_covered = 0

                    # 方法分支覆盖率
                    branch_counter_m = method.find("./counter[@type='BRANCH']")
                    if branch_counter_m is not None:
                        branch_missed = int(branch_counter_m.get('missed'))
                        branch_covered = int(branch_counter_m.get('covered'))
                    else:
                        branch_missed = branch_covered = 0

                    methods_data.append({
                        'package': package_name.replace('/', '.'),
                        'class': cls.get('name').replace('/', '.'),
                        'method': method_name,
                        'desc': method_desc,
                        'line_missed': line_missed,
                        'line_covered': line_covered,
                        'branch_missed': branch_missed,
                        'branch_covered': branch_covered
                    })

        # --- 处理<sourcefile>，获取文件级行覆盖率 ---
        for sourcefile in package.findall('sourcefile'):
            sourcefile_name = sourcefile.get('name')
            file_key = f"{package_name}/{sourcefile_name}"

            # 统计该文件中的行覆盖
            total_lines = 0
            covered_lines = 0
            for line in sourcefile.findall('line'):
                total_lines += 1
                ci = int(line.get('ci', 0))
                if ci > 0:  # 只要该行有指令被覆盖，即视为已覆盖
                    covered_lines += 1

            file_line_coverage[file_key] = {
                'total_lines': total_lines,
                'covered_lines': covered_lines,
                'missed_lines': total_lines - covered_lines
            }

    # --- 合并文件级数据（行覆盖 + 分支覆盖） ---
    # 最终文件级列表
    file_data = []
    # 所有出现在<sourcefile>中的文件（可能会有部分文件没有分支，但需要输出）
    all_file_keys = set(file_line_coverage.keys()) | set(file_branch_coverage.keys())
    for file_key in sorted(all_file_keys):
        # 行覆盖
        line_info = file_line_coverage.get(file_key, {'total_lines': 0, 'covered_lines': 0, 'missed_lines': 0})
        total_lines = line_info['total_lines']
        covered_lines = line_info['covered_lines']
        missed_lines = line_info['missed_lines']

        # 分支覆盖
        branch_info = file_branch_coverage.get(file_key, {'missed': 0, 'covered': 0})
        branch_missed = branch_info['missed']
        branch_covered = branch_info['covered']
        total_branches = branch_missed + branch_covered

        # 计算百分比
        line_coverage_percent = (covered_lines / total_lines * 100) if total_lines > 0 else 0
        branch_coverage_percent = (branch_covered / total_branches * 100) if total_branches > 0 else 0

        file_data.append({
            'file': file_key,
            'line_missed': missed_lines,
            'line_covered': covered_lines,
            'total_lines': total_lines,
            'line_coverage': f"{line_coverage_percent:.2f}",
            'branch_missed': branch_missed,
            'branch_covered': branch_covered,
            'total_branches': total_branches,
            'branch_coverage': f"{branch_coverage_percent:.2f}"
        })

    method_line_total = sum(m['line_missed'] + m['line_covered'] for m in methods_data)
    method_line_covered = sum(m['line_covered'] for m in methods_data)
    overall_line_coverage = (method_line_covered / method_line_total * 100) if method_line_total > 0 else 0
    method_branch_total = sum(m['branch_missed'] + m['branch_covered'] for m in methods_data)
    method_branch_covered = sum(m['branch_covered'] for m in methods_data)
    overall_branch_coverage = (method_branch_covered / method_branch_total * 100) if method_branch_total > 0 else 0
    file_line_total = sum(f['total_lines'] for f in file_data)
    file_line_covered = sum(f['line_covered'] for f in file_data)
    overall_file_line_coverage = (file_line_covered / file_line_total * 100) if file_line_total > 0 else 0
    file_branch_total = sum(f['total_branches'] for f in file_data)
    file_branch_covered = sum(f['branch_covered'] for f in file_data)
    overall_file_branch_coverage = (file_branch_covered / file_branch_total * 100) if file_branch_total > 0 else 0
    # --- 写入方法级CSV ---
    with open(output_methods, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['Package', 'Class', 'Method', 'Desc', 
                         'Line_Missed', 'Line_Covered', 'Branch_Missed', 'Branch_Covered'])
        for m in methods_data:
            writer.writerow([
                m['package'], m['class'], m['method'], m['desc'],
                m['line_missed'], m['line_covered'],
                m['branch_missed'], m['branch_covered']
            ])
        writer.writerow([method_line_total, method_line_covered, overall_line_coverage, method_branch_total, method_branch_covered, overall_branch_coverage])

    # --- 写入文件级CSV ---
    with open(output_files, 'w', newline='', encoding='utf-8') as f:
        writer = csv.writer(f)
        writer.writerow(['File', 'Line_Missed', 'Line_Covered', 'Total_Lines', 'Line_Coverage%',
                         'Branch_Missed', 'Branch_Covered', 'Total_Branches', 'Branch_Coverage%'])
        for file in file_data:
            writer.writerow([
                file['file'],
                file['line_missed'], file['line_covered'], file['total_lines'], file['line_coverage'],
                file['branch_missed'], file['branch_covered'], file['total_branches'], file['branch_coverage']
            ])
        writer.writerow(['Total', '', file_line_covered, file_line_total, overall_file_line_coverage, '', file_branch_covered, file_branch_total, overall_file_branch_coverage])

    print(f"完成！已生成 {output_methods} 和 {output_files}")

def parse_junit_xml(report_dir):
    """解析 JUnit XML 报告以获取编译/通过率"""
    total_tests = 0
    failures = 0
    errors = 0

    # 遍历目录下所有的 XML 测试报告
    if not os.path.exists(report_dir):
        return {"compile_status": "failed", "pass_rate": 0}

    for filename in os.listdir(report_dir):
        if filename.endswith(".xml") and filename.startswith("TEST-"):
            tree = ET.parse(os.path.join(report_dir, filename))
            root = tree.getroot()
            total_tests += int(root.attrib.get('tests', 0))
            failures += int(root.attrib.get('failures', 0))
            errors += int(root.attrib.get('errors', 0))

    passed = total_tests - failures - errors
    pass_rate = (passed / total_tests) if total_tests > 0 else 0
    return {
        "total": total_tests,
        "passed": passed,
        "failures": failures,
        "errors": errors,
        "pass_rate": pass_rate
    }


def parse_jacoco_csv(csv_path):
    """解析 JaCoCo CSV 报告获取覆盖率"""
    if not os.path.exists(csv_path):
        return {"line_coverage": 0, "branch_coverage": 0}

    # JaCoCo CSV 结构: [0]GROUP, [1]PACKAGE, [2]CLASS, [3]INSTRUCTION_MISSED, [4]INSTRUCTION_COVERED...
    # [5]BRANCH_MISSED, [6]BRANCH_COVERED, [7]LINE_MISSED, [8]LINE_COVERED...
    try:
        missed_lines = 0
        covered_lines = 0
        missed_branches = 0
        covered_branches = 0

        with open(csv_path, 'r') as f:
            lines = f.readlines()[1:]  # 跳过表头
            for line in lines:
                parts = line.split(',')
                missed_branches += int(parts[5])
                covered_branches += int(parts[6])
                missed_lines += int(parts[7])
                covered_lines += int(parts[8])

        line_cov = covered_lines / (covered_lines + missed_lines) if (covered_lines + missed_lines) > 0 else 0
        branch_cov = covered_branches / (covered_branches + missed_branches) if (
                                                                                            covered_branches + missed_branches) > 0 else 0

        return {
            "line_coverage": line_cov,
            "branch_coverage": branch_cov
        }
    except Exception as e:
        print(f"解析覆盖率失败: {e}")
        return {"line_coverage": 0, "branch_coverage": 0}


def get_compiled_tests_count(test_results_dir):
    """读取成功编译的测试文件数量"""
    count_file = os.path.join(test_results_dir, "compiled_tests_count.txt")

    if os.path.exists(count_file):
        try:
            with open(count_file, 'r') as f:
                count = int(f.read().strip())
            return count
        except (ValueError, IOError) as e:
            print(f"读取编译测试计数失败: {e}")
            return 0
    else:
        print("未找到编译测试计数文件")
        return 0

def _matches_target(mutation, item):
    source = mutation.findtext("sourceFile", "")
    cls = mutation.findtext("mutatedClass", "")
    key = cls.rpartition(".")[0].replace(".", "/")
    key = f"{key}/{source}".lstrip("/")
    files = item.get("files", []) if item.get("target_type") == "module" else [item.get("src_file", "")]
    keys = [str(path).replace("\\", "/").split("src/main/java/")[-1] for path in files]
    if key not in keys:
        return False
    if item.get("target_type") in {"module", "source_file", "file"}:
        return True
    name = item.get("name", "")
    if name == item.get("class_name") or item.get("type") == "constructor":
        name = "<init>"
    if mutation.findtext("mutatedMethod") != name:
        return False
    requested_class = item.get("full_class_name")
    if requested_class and cls != requested_class:
        package, _, binary = cls.rpartition(".")
        leaf = binary.split("$")[-1]
        aliases = {cls.replace("$", "."), f"{package}.{leaf}".lstrip(".")}
        if "$" not in binary or requested_class not in aliases:
            return False
    if not requested_class and item.get("class_name"):
        if cls.split(".")[-1].split("$")[-1] != item["class_name"]:
            return False
    descriptor = item.get("descriptor") or item.get("method_descriptor")
    if descriptor and mutation.findtext("methodDescription") != descriptor:
        return False
    start, end = item.get("start_line"), item.get("end_line")
    if start and end:
        return int(start) <= int(mutation.findtext("lineNumber", "0")) <= int(end)
    if not descriptor:
        raise ValueError("Function targets require a JVM descriptor or start_line/end_line")
    return True


def _production_sources(item):
    files = item["files"] if item.get("target_type") == "module" else [item["src_file"]]
    modules = defaultdict(list)
    for filename in files:
        path = Path(str(filename).replace("\\", "/"))
        if path.is_absolute() or ".." in path.parts or path.suffix != ".java":
            raise ValueError(f"Invalid source: {path}")
        prefix, marker, key = path.as_posix().rpartition("src/main/java/")
        if not marker or not prefix and not path.is_file():
            matches = list(Path(".").glob("**/src/main/java/" + key))
            if len(matches) != 1:
                raise ValueError(f"Missing or ambiguous source: {path}")
            path = matches[0]
            prefix = path.as_posix().rpartition("src/main/java/")[0]
        if not path.is_file():
            raise ValueError(f"Missing source: {path}")
        modules[Path(prefix)].append(path.as_posix())
    if not modules:
        raise ValueError("No production sources")
    return modules


def _pit_target_classes(modules):
    # javap reports the SourceFile attribute even for package-private top-level types.
    targets = set()
    for module, files in modules.items():
        root = module / "target/classes"
        packages = defaultdict(set)
        for filename in files:
            key = Path(filename).relative_to(module / "src/main/java")
            packages[key.parent].add(key.name)
        for package, sources in packages.items():
            classes = sorted((root / package).glob("*.class"))
            found = set()
            for offset in range(0, len(classes), 100):
                batch = classes[offset:offset + 100]
                output = subprocess.check_output(
                    ["javap", "-J-Duser.language=en", "-sysinfo", "-p", *map(str, batch)],
                    text=True, encoding="utf8", errors="replace")
                blocks = re.split(r"(?m)^Classfile ", output)[1:]
                if len(blocks) != len(batch):
                    raise ValueError("Cannot identify javap output")
                for path, block in zip(batch, blocks):
                    source = re.search(r'(?m)^ *Compiled from "([^"]+)"', block)
                    if source and source[1] in sources:
                        found.add(source[1])
                        targets.add(".".join((*package.parts, path.stem)))
            missing = sources - found - {"package-info.java", "module-info.java"}
            if missing:
                raise ValueError(f"No compiled classes for {sorted(missing)}")
    if not targets:
        raise ValueError("No compiled mutation targets")
    return ",".join(sorted(targets))


from collections import Counter
import hashlib
import shutil

METRICS = ("mutation_score", "covered_mutation_score", "mutant_coverage")
COUNTS = ("total_mutations", "killed_mutations", "survived_mutations",
          "no_coverage_mutations", "run_error_mutations")
FAILURES = {"failed", "test_compile_failed", "no_tests", "all_skipped"}


def score(k, s, u):
    n = k + s + u
    return dict(zip(METRICS, (k/n if n else None, k/(k+s) if k+s else None,
                              (k+s)/n if n else None)))


def parse_pitest_reports(results_dir, item=None, report_sources=None):
    counts = Counter()
    errors = []
    reports = total = 0
    for path in sorted(Path(results_dir).rglob("*_pitest_mutations.xml")):
        try:
            scoped = item
            if report_sources and item and item.get("target_type") == "module":
                scoped = dict(item, files=report_sources.get(path.name, []))
            root = ET.parse(path).getroot()
            if root.tag != "mutations":
                raise ValueError("unexpected PIT root")
            reports += 1
            for m in root.findall("mutation"):
                total += 1
                if not all(m.findtext(k) for k in ("sourceFile", "mutatedClass", "mutatedMethod")):
                    raise ValueError("missing mutation identity")
                if scoped is None or _matches_target(m, scoped):
                    counts[m.get("status", "UNKNOWN")] += 1
        except (ET.ParseError, OSError, ValueError) as exc:
            errors.append(f"{path}: {exc}")
    k, s, u = (counts[x] for x in ("KILLED", "SURVIVED", "NO_COVERAGE"))
    n = k + s + u
    matched = sum(counts.values())
    status = ("parse_error" if errors else "no_report" if not reports else
              "no_matching_mutations" if not matched else
              "no_valid_mutations" if not n else "success")
    return dict(all_mutations=total, target_mutations=matched, total_mutations=n,
                killed_mutations=k, survived_mutations=s, no_coverage_mutations=u,
                run_error_mutations=matched-n, status_counts=dict(counts),
                reports_found=reports, parse_errors=errors, mutation_status=status,
                **(score(k,s,u) if status == "success" else dict.fromkeys(METRICS)))


def dump(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False, indent=2), encoding="utf8")


def class_name(p):
    src = p.read_text(encoding="utf8")
    pkg = re.search(r"(?m)^\s*package\s+([\w.$]+)\s*;", src)
    name = (pkg[1]+"." if pkg else "") + p.stem
    if not re.fullmatch(r"[\w.$]+", name):
        raise ValueError("Unsupported Java test name: "+name)
    return name


def baseline(reports, names):
    seen = Counter()
    bad = skipped = 0
    for p in reports:
        root = ET.parse(p).getroot()
        for case in root.iter("testcase"):
            cls = case.get("classname", "")
            name = next((n for n in names if cls == n or cls.startswith(n+"$")), None)
            if not name:
                return "unexpected_test"
            if case.find("skipped") is not None:
                skipped += 1
                continue
            seen[name] += 1
            bad += int(any(case.find(t) is not None for t in ("failure","error")))
    if bad:
        return "failed"
    if not seen:
        return "all_skipped" if skipped else "no_tests"
    return "passed" if set(seen) == set(names) else "incomplete_tests"


PIT_VERSION = "1.15.3"
PIT_JUNIT_VERSION = "1.2.1"
JUPITER_VERSION = "5.10.2"


def configure_pom(path):
    """Pin direct test dependencies and PIT in the disposable module POM."""
    from xml.dom.minidom import parse

    doc = parse(str(path))

    def children(node, tag):
        return [c for c in node.childNodes if getattr(c, "tagName", None) == tag]

    def child(node, tag):
        return next(iter(children(node, tag)), None) or node.appendChild(doc.createElement(tag))

    def set_text(node, tag, value):
        field = child(node, tag)
        while field.firstChild:
            field.removeChild(field.firstChild)
        field.appendChild(doc.createTextNode(value))

    def artifact(parent, tag, group, name, version):
        for node in children(parent, tag):
            if any(e.firstChild and e.firstChild.nodeValue.strip() == name
                   for e in children(node, "artifactId")):
                break
        else:
            node = parent.appendChild(doc.createElement(tag))
        for key, value in (("groupId", group), ("artifactId", name), ("version", version)):
            set_text(node, key, value)
        return node

    project = doc.documentElement
    deps = child(project, "dependencies")
    for name in ("junit-jupiter-api", "junit-jupiter-engine", "junit-jupiter-params"):
        dep = artifact(deps, "dependency", "org.junit.jupiter", name, JUPITER_VERSION)
        set_text(dep, "scope", "test")
    plugins = child(child(project, "build"), "plugins")
    pit = artifact(plugins, "plugin", "org.pitest", "pitest-maven", PIT_VERSION)
    artifact(child(pit, "dependencies"), "dependency", "org.pitest",
             "pitest-junit5-plugin", PIT_JUNIT_VERSION)
    path.write_bytes(doc.toxml(encoding="utf-8"))


def worker():
    os.chdir("/testbed")
    out = Path("/results")
    state = dict(baseline_status="infrastructure_error", pitest_status="not_run")
    def finish(b, pit="not_run"):
        state.update(baseline_status=b, pitest_status=pit)
        dump(out/"state.json",state)
        (out/"baseline_status.txt").write_text(b)
        (out/"pitest_status.txt").write_text(pit)
    def run(stage, args):
        with (out/(stage+".log")).open("wb") as log:
            return subprocess.run(args, stdout=log, stderr=subprocess.STDOUT).returncode
    item = json.loads(Path("/testbed/input.json").read_text())[0]
    tests = [Path(line) for line in Path("/eval-input/test_files.txt").read_text().splitlines()]
    module = tests[0].parent
    while module != Path(".") and not (module / "pom.xml").is_file():
        module = module.parent
    state.update(pit_version=PIT_VERSION, pit_junit_plugin=PIT_JUNIT_VERSION,
                 junit_version=JUPITER_VERSION, mutators="DEFAULTS")
    if not (Path("/eval-input/files") / module / "pom.xml").exists():
        configure_pom(module / "pom.xml")
    if run("baseline", ["bash", "/eval/java_eval_container.sh"]):
        return finish("infrastructure_error")
    if (out / "compile_exit_code.txt").read_text().strip() != "0":
        log = (out / "compile.log").read_text(errors="replace")
        generated_error = any("[ERROR]" in line and any(p.name in line for p in tests)
                              for line in log.splitlines())
        return finish("test_compile_failed" if generated_error else "infrastructure_error")
    names = sorted(set(map(class_name, tests)))
    state["test_classes"] = names
    if len(names) != len(tests):
        return finish("ambiguous_test_class")
    code = int((out / "test_exit_code.txt").read_text())
    reports = list((out / "reports").glob("TEST-*.xml"))
    mvn = ["/testbed/mvnw" if os.access("/testbed/mvnw", os.X_OK) else "mvn",
           "-B", "-ntp", "-f", str(module / "pom.xml"), "-Drat.skip=true",
           "-DskipTests=false", "-Dmaven.test.skip=false", "-Dmutators=DEFAULTS"]
    b = baseline(reports,names)
    if code and b != "failed":
        return finish("infrastructure_error")
    if b != "passed":
        return finish(b)
    finish(b,"interrupted")
    try:
        expected = _production_sources(item)
        if set(expected) != {module}:
            raise ValueError("Production and test sources must share a Maven module")
        targets = _pit_target_classes(expected)
    except (ValueError, OSError, subprocess.CalledProcessError) as exc:
        state["scope_error"] = str(exc)
        return finish(b, "scope_error")
    state["target_classes"] = targets.split(",")
    state["report_sources"] = {
        f"{i}_pitest_mutations.xml": expected[module]
        for i, module in enumerate(sorted(expected))
    }
    patterns = ",".join(x for n in names for x in (n,n+"$*"))
    # PIT splits Surefire's tautological Undertow filter into invalid Jupiter tags.
    pom = module / "pom.xml"
    expression = "io.undertow.testutils.category.UnitTest | !io.undertow.testutils.category.UnitTest"
    original = pom.read_text()
    if expression in original:
        pom.write_text(original.replace(f"<groups>{expression}</groups>", ""))
    mvn.extend(["-Dverbose=true", "-Dtest.categories="])
    if "<java.util.logging.manager>org.jboss.logmanager.LogManager" in (module / "pom.xml").read_text():
        mvn.append("-DjvmArgs=-Djava.util.logging.manager=org.jboss.logmanager.LogManager")
    code = run("pitest_run", mvn+[f"org.pitest:pitest-maven:{PIT_VERSION}:mutationCoverage",
        "-DtargetClasses="+targets,"-DtargetTests="+patterns,"-DwithHistory=false",
        "-DoutputFormats=XML","-DtimestampedReports=false","-DfailWhenNoMutations=false",
        "-DmutationThreshold=0","-DcoverageThreshold=0","-DskipFailingTests=false"])
    missing = []
    for i,module in enumerate(sorted(expected)):
        paths = list((module/"target/pit-reports").rglob("mutations.xml"))
        if len(paths)!=1:
            missing.append(str(module))
        else:
            shutil.copyfile(paths[0],out/(str(i)+"_pitest_mutations.xml"))
    state["expected_modules"] = sorted(map(str,expected))
    state["missing_or_duplicate_reports"] = missing
    finish(b,"failed" if code else "incomplete_reports" if missing else "passed")


def collect(out,item,code):
    state_path = out/"state.json"
    state = json.loads(state_path.read_text()) if state_path.exists() else {
        "baseline_status":"infrastructure_error","pitest_status":"not_run"}
    log = out / "pitest_run.log"
    if log.is_file() and "junit 5 plugin is not installed" in log.read_text(errors="replace").lower():
        state["pitest_status"] = "missing_junit_plugin"
    r = parse_pitest_reports(out, item, state.get("report_sources"))
    r.update(state,container_exit_code=code)
    b = r["baseline_status"]
    if code:
        r["mutation_status"]="container_error"
    elif b!="passed":
        r["mutation_status"]=b
    elif r["pitest_status"]!="passed":
        r["mutation_status"]="pitest_"+r["pitest_status"]
    elif not r["parse_errors"] and r["reports_found"]!=len(state["expected_modules"]):
        r["mutation_status"]="incomplete_reports"
    if r["mutation_status"]!="success":
        r.update(dict.fromkeys(METRICS))
    r["end_to_end_mutation_score"]=0.0 if not code and b in FAILURES else r["mutation_score"]
    dump(out/"mut.json",r)
    return r


def create_and_run_java(dockerfile_path,repo_dir,data_file,output_dir=None,build=True,image=None):
    data = Path(data_file).resolve()
    item = json.loads(data.read_text(encoding="utf8"))[0]
    out = Path(output_dir or tempfile.mkdtemp()).resolve()
    out.mkdir(parents=True,exist_ok=True)
    if (out/"state.json").exists() or any(out.glob("*_pitest_mutations.xml")):
        raise ValueError("Use a clean task output directory")
    build = build and not image
    image = image or "java-repo-"+hashlib.sha256(str(Path(repo_dir).resolve()).encode()).hexdigest()[:16]
    if build:
        subprocess.run(["docker","build","-t",image,"-f",dockerfile_path,"."],check=True)
    if __package__:
        from . import eval_java as java
    else:
        import eval_java as java
    stage = out / "stage"
    try:
        java._stage_item(dict(item, bug_patch=None), stage)
        first_test = Path((stage / "test_file.txt").read_text().strip())
        for parent in first_test.parents:
            staged_pom = stage / "files" / parent / "pom.xml"
            if staged_pom.is_file():
                configure_pom(staged_pom)
                break
    except ValueError as exc:
        status = "no_tests" if str(exc) in {"generated_tests is empty", "generated_test_files is empty"} else "generator_error"
        dump(out / "state.json", dict(baseline_status=status, pitest_status="not_run", error=str(exc)))
        return collect(out, item, 0)
    args = ["docker","run","--rm","-v",f"{out}:/results",
            "-v",f"{stage}:/eval-input:ro",
            "-v",f"{java.INSTANCE_SCRIPT}:/eval/java_eval_container.sh:ro",
            "-v",f"{data}:/testbed/input.json:ro",
            "-v",f"{Path(__file__).resolve()}:/tmp/pit_worker.py:ro"]
    args += [image,"bash","-ec",
             "command -v python3 >/dev/null || { apt-get update && apt-get install -y python3; }; exec python3 /tmp/pit_worker.py --worker"]
    with (out/"container.log").open("wb") as log:
        code = subprocess.run(args,stdout=log,stderr=subprocess.STDOUT).returncode
    return collect(out,item,code)


def summarize(tasks):
    valid = [t for t in tasks if t["mutation_status"]=="success"]
    s = {k:sum(t[k] for t in valid) for k in COUNTS}
    s["reports_found"]=sum(t["reports_found"] for t in tasks)
    s["tasks_without_reports"]=sum(not t["reports_found"] for t in tasks)
    s["status_counts"]=dict(Counter(t["mutation_status"] for t in tasks))
    s["tasks"]=tasks
    for k,v in score(s["killed_mutations"],s["survived_mutations"],s["no_coverage_mutations"]).items():
        s["micro_"+k]=v
    for k in METRICS+("end_to_end_mutation_score",):
        values=[t[k] for t in tasks if t[k] is not None]
        s[k]=sum(values)/len(values) if values else None
        s[k+"_task_count"]=len(values)
    return s


def evaluate_tasks(dockerfile_path,repo_dir,data_file,output_dir,image=None):
    items=json.loads(Path(data_file).read_text(encoding="utf8"))
    if not isinstance(items,list):
        raise ValueError("Dataset must be a JSON list")
    output=Path(output_dir).resolve()
    output.mkdir(parents=True,exist_ok=True)
    tasks=[]
    for i,item in enumerate(items):
        folder=Path(tempfile.mkdtemp(prefix=f"task_{i:05d}_",dir=output))
        data=folder/"input.json"
        dump(data,[item])
        r=create_and_run_java(dockerfile_path,repo_dir,data,folder,build=i==0,image=image)
        tasks.append(dict(r,task_index=i,reports_dir=str(folder)))
        print(i,r["mutation_status"],r["mutation_score"],flush=True)
    result=summarize(tasks)
    dump(output/"mut.json",result)
    return result


if __name__=="__main__":
    if sys.argv[1:]==["--worker"]:
        worker()
    else:
        parser=ArgumentParser(description="One Docker per Java task. Run from the original Docker build context.")
        parser.add_argument("--image")
        parser.add_argument("--dockerfile")
        parser.add_argument("--repo-dir", default=".")
        for key in ("data-file","output-dir"):
            parser.add_argument("--"+key,required=True)
        args = parser.parse_args()
        if not args.image and not (args.dockerfile and args.repo_dir != "."):
            parser.error("provide --image or --dockerfile and --repo-dir")
        evaluate_tasks(args.dockerfile, args.repo_dir, args.data_file, args.output_dir, args.image)
