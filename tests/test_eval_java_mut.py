import shutil
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from eval import eval_java, eval_java_mut as mut


@pytest.mark.skipif(not shutil.which("javac") or not shutil.which("javap"), reason="requires JDK")
def test_compiled_scope(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    for module in ("first", "second"):
        source = Path(module, "src/main/java/p/Outer.java")
        source.parent.mkdir(parents=True)
        source.write_text("package p; class Outer { class Inner {} } class Peer {}")
        other = source.with_name("Other.java")
        other.write_text("package p; class Other {}")
        output = Path(module, "target/classes")
        output.mkdir(parents=True)
        subprocess.run(["javac", "-d", output, source, other], check=True)
    modules = mut._production_sources({"src_file": str(source)})
    assert list(modules) == [Path("second")]
    assert mut._pit_target_classes(modules) == "p.Outer,p.Outer$Inner,p.Peer"


def test_inner_method():
    item = dict(src_file="src/main/java/p/Outer.java", full_class_name="p.Inner",
                name="f", start_line=10, end_line=20, descriptor="(I)V")
    node = ET.fromstring("""<mutation><sourceFile>Outer.java</sourceFile>
        <mutatedClass>p.Outer$Inner</mutatedClass><mutatedMethod>f</mutatedMethod>
        <methodDescription>(I)V</methodDescription><lineNumber>12</lineNumber></mutation>""")
    assert mut._matches_target(node, item)
    assert not mut._matches_target(node, dict(item, descriptor="()V"))
    assert not mut._matches_target(node, dict(item, full_class_name="p.Outer"))


def test_module_tests_and_reports(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    entries = [{"path": f"{n}/src/test/java/Test{n}.java", "code": f"class Test{n} {{}}"}
               for n in ("A", "B")]
    item = dict(target_type="module", generated_test_files=entries,
                files=["A/src/main/java/p/X.java", "B/src/main/java/p/Y.java"])
    eval_java._stage_item(item, tmp_path)
    paths = (tmp_path / "test_files.txt").read_text().splitlines()
    assert [(tmp_path / "files" / path).read_text().strip() for path in paths] == [e["code"] for e in entries]
    reports = {}
    for i, status in enumerate(("KILLED", "SURVIVED")):
        path = Path(f"{i}_pitest_mutations.xml")
        reports[path.name] = [item["files"][i]]
        path.write_text(f"""<mutations><mutation status="{status}"><sourceFile>X.java</sourceFile>
            <mutatedClass>p.X</mutatedClass><mutatedMethod>f</mutatedMethod></mutation></mutations>""")
    result = mut.parse_pitest_reports(tmp_path, item, reports)
    assert result["total_mutations"] == 1
    assert result["mutation_score"] == 1


def test_pin_jupiter_and_pit_without_replacing_existing_plugins(tmp_path):
    pom = tmp_path / "pom.xml"
    pom.write_text("""<project xmlns="http://maven.apache.org/POM/4.0.0">
        <dependencies><dependency><groupId>org.junit.jupiter</groupId>
        <artifactId>junit-jupiter-api</artifactId><version>5.5.2</version></dependency></dependencies>
        <build><plugins><plugin><artifactId>maven-surefire-plugin</artifactId>
        </plugin></plugins></build></project>""")
    mut.configure_pom(pom)
    mut.configure_pom(pom)
    root = ET.parse(pom).getroot()
    for node in root.iter():
        node.tag = node.tag.split("}")[-1]
    deps = root.findall("dependencies/dependency")
    assert len(deps) == 3
    assert all(d.findtext("version") == "5.10.2" and d.findtext("scope") == "test" for d in deps)
    plugins = root.findall("build/plugins/plugin")
    assert [p.findtext("artifactId") for p in plugins] == ["maven-surefire-plugin", "pitest-maven"]
    assert plugins[1].findtext("version") == "1.15.3"
    assert plugins[1].findtext("dependencies/dependency/version") == "1.2.1"


def test_missing_jupiter_plugin_invalidates_successful_build(tmp_path):
    mut.dump(tmp_path / "state.json", {"baseline_status": "passed", "pitest_status": "passed",
                                       "expected_modules": ["core"]})
    (tmp_path / "pitest_run.log").write_text("WARNING: the pitest junit 5 plugin is not installed")
    (tmp_path / "0_pitest_mutations.xml").write_text("""<mutations><mutation status="NO_COVERAGE">
        <sourceFile>X.java</sourceFile><mutatedClass>p.X</mutatedClass>
        <mutatedMethod>f</mutatedMethod></mutation></mutations>""")
    result = mut.collect(tmp_path, dict(target_type="file", src_file="src/main/java/p/X.java"), 0)
    assert result["mutation_status"] == "pitest_missing_junit_plugin"
    assert result["end_to_end_mutation_score"] is None
