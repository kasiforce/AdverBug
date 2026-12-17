"""Check a container's Python source and supplement missing wheel build products."""

import ast
import copy
import importlib.util
import json
import shutil
import sys
from pathlib import Path

root = Path('/testbed')
entries = json.loads(Path('/adver-input.json').read_text())
# Extension packages installed as wheels may have generated modules and native
# libraries absent from the source checkout. Preserve every existing source file.
sys.path = [p for p in sys.path if p and not p.startswith('/testbed')]
for package in {Path(r['src_file']).parts[0] for r in entries} - {'src'}:
    target = root / package
    if not target.is_dir():
        continue
    spec = importlib.util.find_spec(package)
    if spec is None or not spec.submodule_search_locations:
        continue
    installed = Path(next(iter(spec.submodule_search_locations)))
    if installed.resolve() == target.resolve():
        continue
    for path in installed.rglob('*'):
        destination = target / path.relative_to(installed)
        if path.is_file() and '__pycache__' not in path.parts and not destination.exists():
            destination.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(path, destination)
    for libraries in installed.parent.glob('*.libs'):
        shutil.copytree(libraries, root / libraries.name, dirs_exist_ok=True)

def matching_dump(node):
    """Ignore docstring whitespace introduced by extraction, retaining all code."""
    node = copy.deepcopy(node)
    for child in ast.walk(node):
        if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            doc = ast.get_docstring(child, clean=False)
            if doc is not None:
                child.body[0].value.value = " ".join(doc.split())
    return ast.dump(node, include_attributes=False)


for entry in entries:
    path = root / entry['src_file']
    expected = matching_dump(ast.parse(entry['code']).body[0])
    matches = [n for n in ast.walk(ast.parse(path.read_text()))
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
               and matching_dump(n) == expected]
    if not matches:
        raise RuntimeError(f'Container source differs: {entry["src_file"]}:{entry["name"]}')
print(f'Verified {len(entries)} Python target implementations', flush=True)
