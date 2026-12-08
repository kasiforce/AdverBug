import sys
import tempfile
import unittest
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'extract_functions'))
from java_extra import JavaProjectTestScopeExtractor
from js_extra import JSProjectTestScopeExtractor
from py_extra import EnhancedPythonFocalExtractor


class AccessorFilteringTests(unittest.TestCase):
    def test_javascript_syntactic_accessors_are_excluded(self):
        source = '''
export class Widget {
    get value() { return this._value; }
    set value(item) { this._value = item; }
    getValue() { return this._value; }
    setValue(item) { this._value = item; }
}
export const api = {
    get size() { return 1; },
    set size(item) { this._size = item; },
    getData() { return 42; }
};
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'module.mjs'
            path.write_text(source)
            extractor = JSProjectTestScopeExtractor(directory, [str(path)])
            rows = extractor._extract_functions_from_file(str(path))
        self.assertEqual({row['name'] for row in rows}, {'getValue', 'setValue', 'getData'})

    def test_python_properties_are_excluded_but_ordinary_methods_remain(self):
        source = '''
import builtins
import functools
from functools import cached_property

class Widget:
    @property
    def value(self):
        return self._value

    @value.setter
    def value(self, item):
        self._value = item

    @value.getter
    def value(self):
        return self._value

    @value.deleter
    def value(self):
        del self._value

    @builtins.property
    def size(self):
        return 1

    @cached_property
    def cached(self):
        return 2

    @functools.cached_property
    def other_cached(self):
        return 3

    @staticmethod
    def getResult(item):
        return item + 1

    def setValue(self, item):
        self._value = item

def get_data():
    return 42
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'module.py'
            path.write_text(source)
            # Avoid call-graph computation; this method precedes threshold filtering.
            extractor = EnhancedPythonFocalExtractor(
                directory, [str(path)], min_loc_threshold=10**9,
            )
            rows = extractor._extract_focal_method(str(path))
        self.assertEqual({row['name'] for row in rows}, {'getResult', 'setValue', 'get_data'})

    def test_java_only_simple_field_accessors_are_excluded(self):
        source = '''
public class Widget {
    private int value;
    private boolean ready;
    private static int count;
    public int getValue() { return this.value; }
    public int getBare() { return value; }
    public boolean isReady() { return ready; }
    public void setValue(int value) { this.value = value; }
    public void setBare(int item) { value = item; }
    public static int getCount() { return Widget.count; }
    public static void setCount(int item) { Widget.count = item; }
    public int getComputed() { return value + 1; }
    public int getResult() { return calculate(); }
    public int getByIndex(int index) { return value; }
    public void setValidated(int item) {
        if (item < 0) throw new IllegalArgumentException();
        value = item;
    }
    public void setTransformed(int item) { value = Math.abs(item); }
    public void setIncrement(int item) { value += item; }
    public void setNoop(int value) { value = value; }
    public Widget setFluent(int item) { value = item; return this; }
    public int getLiteral() { return 1; }
    public int get() { return value; }
    public int isNumber() { return value; }
    public int readValue() { return value; }
    private int calculate() { return 1; }
}
'''
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / 'Widget.java'
            path.write_text(source)
            extractor = JavaProjectTestScopeExtractor(
                directory, [str(path)], min_loc_threshold=0,
                min_complexity_threshold=1, min_outgoing_degree_threshold=0,
            )
            rows = extractor.extract_and_select_functions()
        self.assertEqual({row['name'] for row in rows}, {
            'getComputed', 'getResult', 'getByIndex', 'setValidated',
            'setTransformed', 'setIncrement', 'setNoop', 'setFluent',
            'getLiteral', 'get', 'isNumber', 'readValue',
        })


if __name__ == '__main__':
    unittest.main()
