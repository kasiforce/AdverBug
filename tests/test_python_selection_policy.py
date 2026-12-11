import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "extract_functions"))
from extrac_function import get_parser
from selection_policy import dependency_signals, infer_source_roots, source_decision
from python_extract import EnhancedPythonFocalExtractor


class PythonSelectionPolicyTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def write(self, name, text=""):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def test_package_layout_ignores_repository_scripts(self):
        self.write("src/package/__init__.py")
        self.write("scripts/run.py")
        self.assertEqual(infer_source_roots(self.root)[:2], (["src/package"], "package_layout"))

    def test_metadata_supports_namespace_packages(self):
        self.write("pyproject.toml", '[tool.setuptools.packages.find]\nwhere=["src"]\ninclude=["namespace.*"]\n')
        self.write("src/namespace/module.py")
        self.assertEqual(infer_source_roots(self.root)[0], ["src/namespace"])

    def test_hatch_patterns_find_only_package_directories(self):
        self.write("pyproject.toml", '[tool.hatch.build]\ninclude=["/package*", "data.json"]\n')
        self.write("package/__init__.py")
        self.write("codegen/__init__.py")
        self.assertEqual(infer_source_roots(self.root)[0], ["package"])

    def test_bundled_package_requires_license_and_version(self):
        self.write("package/__init__.py")
        self.write("package/component/__init__.py", '__version__="1.0"\n')
        path = self.write("package/component/core.py", "def calculate():\n    return 1\n")
        self.assertTrue(source_decision(self.root, path)["eligible"])
        self.write("package/component/LICENSE", "MIT")
        decision = source_decision(self.root, path)
        self.assertFalse(decision["eligible"])
        self.assertEqual(decision["source_origin"], "bundled_component")

    def test_testing_helpers_are_distinguished_from_validation_code(self):
        path = self.write("package/checks.py", "import pytest\n" + "\n".join(
            f"def check_{i}(value):\n    assert value\n" for i in range(3)))
        self.assertFalse(source_decision(self.root, path)["eligible"])
        path.write_text("def check_value(value):\n    if value < 0:\n        raise ValueError()\n    return value\n")
        self.assertTrue(source_decision(self.root, path)["eligible"])

    def test_default_selection_applies_package_policy_and_inclusive_threshold(self):
        self.write("src/pkg/__init__.py", '__version__ = "1"\n')
        self.write("src/pkg/LICENSE", "MIT")
        def function(name, size):
            return f"def {name}(x):\n" + "    x += 1\n" * (size - 1) + "    return x\n"

        target = function("boundary", 50)
        self.write("src/pkg/core.py", function("below", 49) + target)
        self.write("src/pkg/_testing.py", target)
        self.write("src/pkg/third_party/lib.py", target)
        self.write("src/pkg/utils.py", "from . import _testing\n"
                   + "def check_value(x):\n    assert x\n" + "    assert x\n" * 2 + target)
        self.write("outside.py", target)
        rows = EnhancedPythonFocalExtractor(self.root, include_context=False).extract_and_select_functions()
        self.assertEqual([(r["src_file"], r["name"], r["lloc"]) for r in rows],
                         [("src/pkg/core.py", "boundary", 50)])
        self.assertIn("loose_project_outgoing_degree", rows[0])

    def test_fanout_skips_nested_decorators_and_counts_nested_body_calls(self):
        self.write("pkg/__init__.py")
        self.write("pkg/core.py", """def marker(arg):
    return lambda fn: fn
def option():
    return 1
def helper():
    return 2
def outer():
    @marker(option())
    def inner():
        return helper()
    return inner
""")
        extractor = EnhancedPythonFocalExtractor(self.root, min_lloc=0, include_context=False)
        rows = extractor.extract_and_select_functions()
        outer = next(row for row in rows if row["name"] == "outer")
        self.assertEqual(outer["outgoing_degree"], 1)
        self.assertEqual(outer["loose_project_outgoing_degree"], 1)
        self.assertEqual(outer["resolved_project_callee_count"], 1)

    def test_trailing_comma_annotation_preserves_source_and_statement_count(self):
        self.write("pkg/__init__.py")
        code = "def calculate(x: tuple[int, str,]) -> tuple[int, str,]:\n    x = x\n    return x\n"
        self.write("pkg/core.py", code)
        rows = EnhancedPythonFocalExtractor(self.root, min_lloc=0, include_context=False).extract_and_select_functions()
        self.assertEqual(rows[0]["lloc"], 2)
        self.assertEqual(rows[0]["code"], code.rstrip())

    def signals(self, code):
        tree = get_parser("python").parse(code.encode()).root_node
        function = next(n for n in tree.named_children if n.type == "function_definition")
        return dependency_signals(function, tree)

    def test_call_evidence_overrides_download_function_names(self):
        self.assertEqual(self.signals("def fetch_data(cache):\n    return cache[0]\n"), [])
        signals = self.signals("from urllib.request import urlopen as request\ndef calculate(url):\n    return request(url)\n")
        self.assertEqual(signals[0]["category"], "network")
        self.assertEqual(signals[0]["call"], "urllib.request.urlopen")

    def test_parameters_do_not_inherit_module_import_aliases(self):
        self.assertEqual(self.signals("import requests\ndef run(requests):\n    return requests.get()\n"), [])

    def test_local_bindings_shadow_dependencies_but_attribute_writes_do_not(self):
        self.assertEqual(self.signals("import requests\ndef run(items):\n"
                                      "    for requests, value in items:\n"
                                      "        requests.get(value)\n"), [])
        signals = self.signals("import requests as client\ndef run(target):\n"
                               "    target.client = 1\n    return client.get(target)\n")
        self.assertEqual([(s["call"], s["line"]) for s in signals], [("requests.get", 4)])

    def test_helper_detection_handles_relative_import_and_async_definition(self):
        path = self.write("package/checks.py", "from . import (_testing as tst,)\n"
                          "async def check_item(x):\n    assert x\n    tst.assert_equal(x, x)\n"
                          "    tst.assert_equal(x, x)\ndef work(): pass\n")
        self.assertFalse(source_decision(self.root, path)["eligible"])

    def test_selection_keeps_direct_and_indirect_network_callers(self):
        self.write("package/__init__.py")
        self.write("package/core.py", '''from urllib.request import urlopen as request
def helper(url):
    return request(url)
def calculate(url):
    return helper(url)
def fetch_data(values):
    return values[0]
''')
        extractor = EnhancedPythonFocalExtractor(self.root, min_lloc=0, include_context=False)
        rows = extractor.extract_and_select_functions()
        self.assertEqual({r["name"] for r in rows}, {"helper", "calculate", "fetch_data"})


if __name__ == "__main__":
    unittest.main()
