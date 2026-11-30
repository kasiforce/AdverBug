# Repository Guidelines

## Project Structure

- `extract_functions/` selects benchmark targets and extracts source context for Python, JavaScript, and Java. `gen_specification.py`, `gen_test/`, and `mini-swe-agent/src/minisweagent/run/benchmarks/` handle specification and test generation.
- `eval/` contains language-specific evaluators and report summarizers. `AdverBug/` holds experimental scripts and artifacts. `scripts/` contains dataset and result maintenance utilities.
- `tests/` contains root regression tests. `dataset/` holds benchmark inputs, `dockerfiles/` holds project-specific container recipes, and `projects/` holds local checkouts. `results/`, `eval_results/`, and `test_results/` hold run artifacts.

## Build, Test, and Development

Run these commands from the repository root in a Python environment with the project dependencies installed.

- `python -m pytest tests` runs the root regression suite.
- `python -m pytest tests/test_eval_module_coverage.py` runs the module coverage regression tests.
- `python eval/summarize_java.py --help` shows how to aggregate existing Java evaluation reports.
- `python -m pip install -e './mini-swe-agent[dev]'` installs the nested agent and its development tools for agent changes. Use the matching recipe under `dockerfiles/` for containerized benchmark runs.

## Coding Style

Use four spaces for Python indentation, `snake_case` for modules and functions, and `PascalCase` for classes. Follow adjacent code for type annotations and use `pathlib.Path` for filesystem paths. For changes inside `mini-swe-agent/`, follow its local contributor guide and run `ruff check .` and `ruff format --check .` from that directory.

## Testing Guidelines

Name root regression files `test_*.py` and test functions or methods `test_*`. Pytest runs both pytest-style tests and existing `unittest` cases. Use temporary paths and small fixtures for parser and evaluator regressions. For changes to coverage reporting, check the affected metrics and output fields. The root suite has no configured coverage threshold.

## Commits and Pull Requests

Use short, action-oriented subjects. The nested agent uses prefixes such as `feat:` and `fix(agents):`. In pull requests, describe the behavior change, name affected languages or benchmark stages, list verification commands, and link the issue when applicable. For result changes, include the input dataset and reproduction command. Keep provider credentials in local environment settings and document variable names in `.env.example`.
