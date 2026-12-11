import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extract_functions"))
from java_extract import JavaProjectTestScopeExtractor, discover_java_files


def test_java_selection_and_nested_metric_scope(tmp_path):
    src = tmp_path / "src/main/java/pkg"
    src.mkdir(parents=True)
    (src / "Example.java").write_text("""package pkg;
class Example {
    int field;
    int value() { return field; }
    void update(int arg) { this.field = arg; }
    int identity(int field) { return field; }
    void stub() { throw new UnsupportedOperationException(); }
    @Deprecated class Old { class Nested { int ignore() { return 1; } } }
    static int helper() { return 3; }
    int outer(int x) {
        @SuppressWarnings(true ? "x" : "y") int local = x;
        class Inner { int inner() { if (local > 0) return Example.helper(); return 0; } }
        return 0;
    }
}
""")
    (src / "Checks.java").write_text("""import org.junit.Assert;
class Checks {
    void checkValue() { Assert.assertTrue(true); assert true; assert true; }
    void other() { System.out.println("ok"); }
}
""")
    (src / "Broken.java").write_text("class Broken { int method( }")
    extractor = JavaProjectTestScopeExtractor(tmp_path, discover_java_files(tmp_path),
                                               min_lloc=0, include_context=False)
    rows = {r["name"]: r for r in extractor.extract_and_select_functions()}
    assert rows.keys() == {"outer", "identity", "helper"}
    assert rows["outer"]["complexity"] == 2
    assert rows["outer"]["mnd"] == rows["outer"]["max_bpc"] == 1
    assert rows["outer"]["lloc"] == 5
    assert rows["outer"]["outgoing_degree"] == rows["outer"]["loose_project_outgoing_degree"] == 1
    assert len(extractor.parse_errors) == 1
    assert extractor.metric_errors == extractor.call_metric_errors == []


def test_default_threshold_includes_fifty(tmp_path):
    src = tmp_path / "src/main/java/pkg"
    src.mkdir(parents=True)
    methods = [f"int lines{size}(int x) {{" + "x++; " * (size - 1) + "return x; }"
               for size in (49, 50)]
    (src / "Sizes.java").write_text("class Sizes {\n" + "\n".join(methods) + "\n}")
    extractor = JavaProjectTestScopeExtractor(tmp_path, discover_java_files(tmp_path), include_context=False)
    assert [(r["name"], r["lloc"]) for r in extractor.extract_and_select_functions()] == [("lines50", 50)]


def test_archetype_templates_are_excluded(tmp_path):
    path = tmp_path / "module/src/main/resources/archetype-resources/src/main/java"
    path.mkdir(parents=True)
    (path / "Template.java").write_text("package ${package}; class Template {}")
    assert discover_java_files(tmp_path) == []
