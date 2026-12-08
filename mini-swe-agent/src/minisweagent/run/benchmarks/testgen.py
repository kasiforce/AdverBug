#!/usr/bin/env python3

"""Generate tests for target-scoped benchmark entries with mini-SWE-agent."""

import concurrent.futures
import copy
import io
import json
import re
import shlex
import subprocess
import threading
import time
import tokenize
import traceback
from pathlib import Path, PurePosixPath

import typer
from rich.live import Live

from minisweagent.config import builtin_config_dir, get_config_from_spec
from minisweagent.environments import get_environment
from minisweagent.models import get_model
from minisweagent.run.benchmarks.swebench import filter_instances
from minisweagent.run.benchmarks.utils.batch_progress import RunBatchProgressManager
from minisweagent.run.benchmarks.utils.common import ProgressTrackingAgent
from minisweagent.utils.log import add_file_handler, logger
from minisweagent.utils.serialize import UNSET, recursive_merge

DEFAULT_CONFIG_FILE = builtin_config_dir / "benchmarks" / "testgen_target_scoped.yaml"
app = typer.Typer(rich_markup_mode="rich", add_completion=False)
_RESULTS_LOCK = threading.Lock()
_RUN_ARTIFACTS_LOCK = threading.Lock()
TARGET_SCOPE_PROMPT_VERSION = "5"

INPUT_SCENARIOS = {
    "source-code-only": ("code", False),
    "source-code-plus-specification": ("code", True),
    "buggy-code-only": ("buggy_code", False),
    "buggy-code-plus-specification": ("buggy_code", True),
    "specification-only": (None, True),
}

TEST_FRAMEWORKS = {
    "java": "JUnit 5",
    "python": "pytest",
    "javascript": "Jest",
}

LANGUAGE_AGNOSTIC_TASK_TEMPLATE = """You MUST generate and validate tests according to all requirements below.
Use the specified testing framework for both the test code and validation.
Do not substitute another framework, even if its API is compatible.

Testing framework:
{test_framework}

Test target:
{target}

{specification}
Testing focus:
{scope_contract}

{test_output_contract}
"""

TARGET_SCOPE_INSTRUCTIONS = {
    "function": (
        "Exercise the specified function or method through its intended callable or public entry point. "
        "Cover its observable outcomes, important branches, error paths, side effects, and meaningful "
        "interactions with direct collaborators. Do not call out-of-scope helpers directly merely to "
        "increase their coverage."
    ),
    "specification_only_function": (
        "Use the supplied specification as the authoritative source of expected behavior, and exercise the "
        "target through its intended callable or public entry point. The target implementation is hidden in "
        "this workspace, so use execution only to validate compilation and test setup."
    ),
    "source_file": (
        "Exercise the externally observable behavior implemented by the specified source file. Prioritize "
        "its public functions, classes, and their interactions. Cover private helpers through those entry "
        "points unless they are themselves part of the file's observable contract."
    ),
    "module": (
        "Exercise the public APIs and workflows of the specified module, including "
        "interactions between its internal components. Keep the suite focused on the named module instead "
        "of expanding into unrelated repository behavior. Treat the listed production files as the complete "
        "module boundary."
    ),
}

TEST_DIRECTORY_NAMES = (
    "test",
    "tests",
    "__test__",
    "__tests__",
    "spec",
    "specs",
    "androidTest",
    "testFixtures",
)

TEST_SOURCE_EXPRESSIONS = {
    "java": (
        r"! -ipath '*/src/main/*' "
        r"\( -name '*.java' -o -name '*.scala' -o -name '*.kt' -o -name '*.groovy' \)"
    ),
    "python": r"-name '*.py' ! -iname conftest.py",
    "javascript": (
        r"\( -name '*.js' -o -name '*.jsx' -o -name '*.mjs' -o -name '*.cjs' "
        r"-o -name '*.ts' -o -name '*.tsx' \)"
    ),
}

TEST_SOURCE_SUFFIXES = {
    "java": {".java", ".scala", ".kt", ".groovy"},
    "python": {".py"},
    "javascript": {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"},
}

TEST_FILE_PRUNE_DIR_NAMES = {
    "java": (".git", "venv", ".venv", "__pycache__"),
    "python": (".git", "venv", ".venv", "__pycache__"),
    "javascript": (".git", "node_modules", "dist", "build"),
}

TEST_ARTIFACT_DIR_NAMES = (
    "*/target/test-classes",
    "*/target/generated-test-sources",
    "*/target/surefire-reports",
    "*/target/failsafe-reports",
    "*/build/classes/java/test",
    "*/build/classes/kotlin/test",
    "*/build/classes/groovy/test",
    "*/build/resources/test",
    "*/build/test-results",
    "*/build/reports/tests",
    "*/__pycache__",
    "*/.pytest_cache",
    "*/coverage",
    "*/.nyc_output",
    "*/.jest-cache",
    "*/.cache/jest",
    "*/node_modules/.cache/jest",
)

BUILD_OR_TEST_CONFIG_FILENAMES = {
    "build.gradle",
    "build.gradle.kts",
    "gradle.properties",
    "libs.versions.toml",
    "maven.config",
    "pom.xml",
    "settings.gradle",
    "settings.gradle.kts",
    "pipfile",
    "pipfile.lock",
    "poetry.lock",
    "pyproject.toml",
    "pytest.ini",
    "setup.cfg",
    "setup.py",
    "tox.ini",
    "uv.lock",
    "npm-shrinkwrap.json",
    "package-lock.json",
    "package.json",
    "pnpm-lock.yaml",
    "yarn.lock",
}


def infer_language(entry: dict, requested: str = "auto") -> str:
    if requested != "auto":
        language = requested.lower()
        return "javascript" if language in {"js", "javascript"} else language
    if entry.get("language"):
        language = str(entry["language"]).lower()
        return "javascript" if language in {"js", "javascript"} else language
    target_files = entry.get("target_files") or entry.get("files") or []
    suffix = Path(entry.get("src_file") or (target_files[0] if target_files else "")).suffix.lower()
    if suffix == ".java":
        return "java"
    if suffix == ".py":
        return "python"
    if suffix in {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}:
        return "javascript"
    raise ValueError("Cannot infer language from entry.language, src_file, or target files")


def validate_test_path(test_file: str) -> PurePosixPath:
    path = PurePosixPath(test_file)
    if not test_file or path.is_absolute() or ".." in path.parts:
        raise ValueError(f"test_file must be a safe relative path, got {test_file!r}")
    return path


def resolve_test_output(entry: dict, target_type: str | None = None) -> tuple[PurePosixPath, bool]:
    resolved_type = target_type or resolve_target_type(entry)
    if resolved_type == "module":
        return validate_test_path(entry.get("test_module", "")), True
    return validate_test_path(entry.get("test_file", "")), False


def format_test_output_contract(path: PurePosixPath, is_module: bool) -> str:
    if is_module:
        return (
            "Required test module:\n"
            f"You MUST write every generated test file under exactly `{path}`. You may create as many "
            "cohesive test files as the target module needs, but do not create test files outside this directory."
        )
    return f"Required test file:\nYou MUST write the complete generated test suite to exactly `{path}`."


def apply_target_budget(config: dict, target_type: str) -> dict:
    instance_config = copy.deepcopy(config)
    target_budgets = instance_config.pop("target_budgets", {})
    return recursive_merge(instance_config, target_budgets.get(target_type, {}))


def build_test_file_find_command(language: str, *, delete: bool = False) -> str:
    try:
        prune_names = TEST_FILE_PRUNE_DIR_NAMES[language]
        source_expression = TEST_SOURCE_EXPRESSIONS[language]
    except KeyError as error:
        raise ValueError(f"Unsupported language: {language!r}") from error
    action = "-print -exec rm -f -- {} +" if delete else "-print"
    prunes = " -o ".join(f"-name {shlex.quote(name)}" for name in prune_names)
    test_paths = " -o ".join(
        f"-ipath {shlex.quote(f'*/{directory_name}/*')}" for directory_name in TEST_DIRECTORY_NAMES
    )
    return (
        "find . "
        rf"\( -type d \( {prunes} \) \) -prune -o "
        rf"-type f \( {test_paths} \) {source_expression} {action}"
    )


def build_test_artifact_find_command(*, delete: bool = False) -> str:
    paths = " -o ".join(f"-path {shlex.quote(path)}" for path in TEST_ARTIFACT_DIR_NAMES)
    action = "-exec rm -rf -- {} +" if delete else "-print"
    return f"find . -depth -type d \\( {paths} \\) {action}"


def remove_existing_tests(env, language: str) -> list[str]:
    listing = env.execute({"command": build_test_file_find_command(language)})
    if listing["returncode"] != 0:
        raise RuntimeError(f"Failed to enumerate existing tests: {listing['output']}")
    files = [line.removeprefix("./") for line in listing["output"].splitlines() if line.strip()]
    deletion = env.execute({"command": build_test_file_find_command(language, delete=True)})
    if deletion["returncode"] != 0:
        raise RuntimeError(f"Failed to delete existing tests: {deletion['output']}")
    artifact_cleanup = env.execute({"command": build_test_artifact_find_command(delete=True)})
    if artifact_cleanup["returncode"] != 0:
        raise RuntimeError(f"Failed to delete compiled test artifacts: {artifact_cleanup['output']}")

    return files


def create_sanitized_git_baseline(env) -> None:
    """Discard recoverable history and make the prepared scenario the repository baseline."""

    # Removing only the working-tree files is insufficient: an agent could recover them with
    # `git show`. Reinitialize a history-free repository while preserving status-based auditing.
    reinitialize = env.execute(
        {
            "command": (
                "rm -rf /testbed/.git && git init -q /testbed && "
                "git -C /testbed config user.name benchmark && "
                "git -C /testbed config user.email benchmark@localhost && "
                "git -C /testbed add -A && "
                "git -C /testbed -c core.hooksPath=/dev/null commit -q --no-gpg-sign -m sanitized-baseline"
            )
        }
    )
    if reinitialize["returncode"] != 0:
        raise RuntimeError(f"Failed to create sanitized Git baseline: {reinitialize['output']}")


def scenario_requires_artifact_rebuild(input_scenario: str) -> bool:
    """Return whether the scenario changes or hides production implementation code."""
    return input_scenario.startswith("buggy-code") or input_scenario == "specification-only"


def java_target_archive_entries(entry: dict) -> tuple[str, ...]:
    """Return class/source paths that identify Maven archives containing the target class."""
    class_name = str(entry.get("full_class_name") or "").strip()
    if not class_name:
        return ()
    class_path = class_name.replace(".", "/")
    return (f"{class_path}.class", f"{class_path}.java")


def rebuild_java_scenario_artifacts(env, entry: dict) -> None:
    """Replace pre-scenario Java build outputs with artifacts built from the prepared source tree."""
    cleanup_parts = [
        "find /testbed -type d -name target -prune -exec rm -rf -- {} +",
    ]
    archive_entries = java_target_archive_entries(entry)
    if archive_entries:
        needles = " ".join(shlex.quote(path) for path in archive_entries)
        cleanup_parts.append(
            "if [ -d /root/.m2/repository ]; then "
            f"for needle in {needles}; do "
            "find /root/.m2/repository -type f -name '*.jar' -exec sh -c '"
            "needle=$1; shift; for archive do "
            "if jar tf \"$archive\" | grep -Fqx -- \"$needle\"; then rm -f -- \"$archive\"; fi; "
            "done' sh \"$needle\" {} +; "
            "done; fi"
        )
    cleanup = env.execute({"command": " && ".join(cleanup_parts)})
    if cleanup["returncode"] != 0:
        raise RuntimeError(f"Failed to remove pre-scenario Java artifacts: {cleanup['output']}")

    rebuild = env.execute(
        {
            "command": (
                "cd /testbed && "
                "if [ -x ./mvnw ]; then maven=./mvnw; else maven=mvn; fi && "
                '"$maven" -B -ntp clean install -DskipTests '
                "-Dgpg.skip=true -Dmaven.javadoc.skip=true"
            )
        }
    )
    if rebuild["returncode"] != 0:
        raise RuntimeError(f"Failed to rebuild Java artifacts from prepared scenario: {rebuild['output']}")


def make_instance_id(entry: dict, index: int) -> str:
    project = Path(entry.get("project_root", "project")).name or "project"
    target = entry.get("name") or entry.get("module") or Path(entry.get("src_file", "target")).stem
    raw = f"{project}__{target}__{entry.get('start_line', index)}__{index}"
    return re.sub(r"[^A-Za-z0-9_.-]+", "-", raw)


def resolve_test_framework(entry: dict, language: str, override: str | None = None) -> str:
    if override:
        return override
    if entry.get("test_framework"):
        return str(entry["test_framework"])
    try:
        return TEST_FRAMEWORKS[language]
    except KeyError as error:
        raise ValueError(f"Unsupported language: {language!r}") from error


def resolve_target_type(entry: dict) -> str:
    raw_type = entry.get("target_type") or entry.get("type")
    if raw_type is None:
        if "module" in entry:
            return "module"
        if "src_file" in entry and "code" not in entry:
            return "source_file"
        return "function"
    aliases = {
        "function": "function",
        "method": "function",
        "function_or_method": "function",
        "file": "source_file",
        "source_file": "source_file",
        "module": "module",
        "directory_module": "module",
    }
    try:
        return aliases[str(raw_type).lower()]
    except KeyError as error:
        raise ValueError(f"Unsupported target type: {raw_type!r}") from error


def select_code(entry: dict, field: str, buggy_code_index: int) -> str:
    value = entry.get(field)
    if field == "buggy_code" and isinstance(value, list):
        try:
            value = value[buggy_code_index]
        except IndexError as error:
            raise ValueError(
                f"buggy_code index {buggy_code_index} is out of range for {len(value)} variants"
            ) from error
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"Input scenario requires a non-empty {field!r} field")
    return value


def replace_unique_code(source: str, original_code: str, replacement_code: str) -> str:
    occurrences = source.count(original_code)
    if occurrences != 1:
        raise ValueError(f"Original target code occurs {occurrences} times in production file; expected 1")
    if original_code == replacement_code:
        raise ValueError("Original and replacement target code must differ")
    return source.replace(original_code, replacement_code, 1)


def build_hidden_target_code(original_code: str, language: str) -> str:
    """Keep a target's declaration but replace its implementation with a throwing placeholder."""
    if language == "python":
        lines = original_code.splitlines()
        try:
            tokens = tokenize.generate_tokens(io.StringIO(original_code).readline)
            saw_def = False
            nesting = 0
            header_end: tuple[int, int] | None = None
            for token in tokens:
                if token.type == tokenize.NAME and token.string == "def":
                    saw_def = True
                    continue
                if not saw_def or token.type != tokenize.OP:
                    continue
                if token.string in "([{":
                    nesting += 1
                elif token.string in ")]}":
                    nesting -= 1
                elif token.string == ":" and nesting == 0:
                    header_end = token.end
                    break
        except (IndentationError, tokenize.TokenError) as error:
            raise ValueError("Cannot parse Python target declaration") from error
        if header_end is None:
            raise ValueError("Cannot find Python target function header")
        header_line, header_column = header_end
        declaration = lines[: header_line - 1] + [lines[header_line - 1][:header_column]]
        def_line = next(
            (line for line in lines if re.match(r"^\s*(?:async\s+)?def\s+", line)),
            None,
        )
        if def_line is None:
            raise ValueError("Cannot find Python target function declaration")
        indent = re.match(r"^\s*", def_line).group(0) + "    "
        return "\n".join(declaration + [f'{indent}raise NotImplementedError("implementation hidden")'])

    if language not in {"java", "javascript"}:
        raise ValueError(f"Unsupported language for implementation hiding: {language!r}")
    opening = original_code.find("{")
    closing = original_code.rfind("}")
    if opening < 0 or closing <= opening:
        raise ValueError(f"Cannot find {language} target function body")
    line_start = original_code.rfind("\n", 0, opening) + 1
    declaration_indent = re.match(r"^[ \t]*", original_code[line_start:opening]).group(0)
    body_indent = declaration_indent + "    "
    exception = "UnsupportedOperationException" if language == "java" else "Error"
    placeholder = f'throw new {exception}("implementation hidden");'
    return (
        original_code[: opening + 1]
        + "\n"
        + body_indent
        + placeholder
        + "\n"
        + declaration_indent
        + original_code[closing:]
    )


def hide_target_implementation(env, entry: dict, language: str, temporary: Path) -> None:
    """Replace the exact target function in the container while leaving helpers untouched."""
    container_id = getattr(env, "container_id", None)
    executable = getattr(getattr(env, "config", None), "executable", None)
    cwd = getattr(getattr(env, "config", None), "cwd", None)
    if not container_id or not executable or not cwd:
        raise RuntimeError("Docker container information is unavailable for implementation hiding")
    source_path = PurePosixPath(cwd) / validate_test_path(str(entry.get("src_file") or ""))
    temporary.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [executable, "cp", f"{container_id}:{source_path}", str(temporary)],
            check=True,
            capture_output=True,
            text=True,
        )
        original_code = select_code(entry, "code", 0)
        temporary.write_text(
            replace_unique_code(
                temporary.read_text(encoding="utf-8"),
                original_code,
                build_hidden_target_code(original_code, language),
            ),
            encoding="utf-8",
        )
        subprocess.run(
            [executable, "cp", str(temporary), f"{container_id}:{source_path}"],
            check=True,
            capture_output=True,
            text=True,
        )
    finally:
        temporary.unlink(missing_ok=True)


def inject_buggy_code(env, entry: dict, buggy_code_index: int, temporary: Path) -> None:
    container_id = getattr(env, "container_id", None)
    executable = getattr(getattr(env, "config", None), "executable", None)
    cwd = getattr(getattr(env, "config", None), "cwd", None)
    if not container_id or not executable or not cwd:
        raise RuntimeError("Docker container information is unavailable for buggy-code injection")
    source_path = PurePosixPath(cwd) / validate_test_path(str(entry.get("src_file") or ""))
    temporary.parent.mkdir(parents=True, exist_ok=True)
    try:
        subprocess.run(
            [executable, "cp", f"{container_id}:{source_path}", str(temporary)],
            check=True,
            capture_output=True,
            text=True,
        )
        temporary.write_text(
            replace_unique_code(
                temporary.read_text(encoding="utf-8"),
                select_code(entry, "code", 0),
                select_code(entry, "buggy_code", buggy_code_index),
            ),
            encoding="utf-8",
        )
        subprocess.run(
            [executable, "cp", str(temporary), f"{container_id}:{source_path}"],
            check=True,
            capture_output=True,
            text=True,
        )
    finally:
        temporary.unlink(missing_ok=True)


def resolve_function_inputs(
    entry: dict, input_scenario: str, buggy_code_index: int
) -> tuple[str | None, str | None]:
    try:
        code_field, include_specification = INPUT_SCENARIOS[input_scenario]
    except KeyError as error:
        raise ValueError(f"Unsupported input scenario: {input_scenario!r}") from error
    code = select_code(entry, code_field, buggy_code_index) if code_field else None
    specification = str(entry.get("specification") or "").strip() if include_specification else None
    if include_specification and not specification:
        raise ValueError("Input scenario requires a non-empty 'specification' field")
    return code, specification


def format_target(entry: dict, target_type: str, code: str | None = None) -> str:
    if target_type == "function":
        target_class = entry.get("full_class_name") or entry.get("class_name")
        class_description = f"\n\nTarget class:\n{target_class}" if target_class else ""
        target_code = (
            f"Target function or method:\n<target_code>\n{code}\n</target_code>\n\n"
            if code is not None
            else f"Target function or method:\n{entry.get('name', '')}\n\n"
        )
        return (
            f"{target_code}Production file:\n{entry.get('src_file', '')}{class_description}"
        )
    if target_type == "source_file":
        return f"Production source file:\n{entry.get('src_file', '')}"
    files = entry.get("target_files") or entry.get("files") or []
    file_description = "\n".join(f"- {path}" for path in files)
    if entry.get("module_scope") == "recursive_directory":
        scope_description = (
            "This directory is a recursive module. The production files listed below are its complete "
            "test scope; do not test repository files outside this list."
        )
    else:
        scope_description = (
            "The production files listed below are the complete module test scope; do not test repository "
            "files outside this list."
        )
    return (
        f"Module:\n{entry.get('module') or entry.get('target_name', '')}\n\n"
        f"Module scope:\n{scope_description}\n\nProduction files:\n{file_description}"
    )


def format_specification(specification: str | None) -> str:
    if not specification:
        return ""
    return f"Behavioral specification:\n<specification>\n{specification}\n</specification>\n\n"


def resolve_scope_instruction(target_type: str, input_scenario: str) -> str:
    if target_type == "function" and input_scenario == "specification-only":
        return TARGET_SCOPE_INSTRUCTIONS["specification_only_function"]
    return TARGET_SCOPE_INSTRUCTIONS[target_type]


def build_task(
    entry: dict,
    language: str,
    test_framework: str | None = None,
    input_scenario: str = "source-code-only",
    buggy_code_index: int = 0,
) -> str:
    resolved_framework = resolve_test_framework(entry, language, test_framework)
    target_type = resolve_target_type(entry)
    test_output, is_module = resolve_test_output(entry, target_type)
    code, specification = (
        resolve_function_inputs(entry, input_scenario, buggy_code_index)
        if target_type == "function"
        else (None, None)
    )
    return LANGUAGE_AGNOSTIC_TASK_TEMPLATE.format(
        test_framework=resolved_framework,
        target=format_target(entry, target_type, code),
        specification=format_specification(specification),
        scope_contract=resolve_scope_instruction(target_type, input_scenario),
        test_output_contract=format_test_output_contract(test_output, is_module),
    )


def parse_modified_files(status: str) -> list[str]:
    files = []
    for line in status.splitlines():
        if len(line) < 4:
            continue
        path = line[3:].strip()
        if " -> " in path:
            path = path.rsplit(" -> ", 1)[1]
        files.append(path.strip('"'))
    return files


def is_build_or_test_config_path(path: str) -> bool:
    name = PurePosixPath(path).name.lower()
    return (
        name in BUILD_OR_TEST_CONFIG_FILENAMES
        or (name.startswith("requirements") and name.endswith(".txt"))
        or name.startswith(("jest.config.", "babel.config."))
    )


def is_path_within(path: str | PurePosixPath, directory: str | PurePosixPath) -> bool:
    path_parts = PurePosixPath(path).parts
    directory_parts = PurePosixPath(directory).parts
    return path_parts[: len(directory_parts)] == directory_parts


def is_allowed_modified_path(
    path: str, required_test_output: str | PurePosixPath, *, output_is_module: bool = False
) -> bool:
    if any(part.lower() in {".circleci", ".github", ".gitlab"} for part in PurePosixPath(path).parts):
        return False
    output_matches = (
        is_path_within(path, required_test_output)
        if output_is_module
        else PurePosixPath(path) == PurePosixPath(required_test_output)
    )
    return output_matches or is_build_or_test_config_path(path)


def is_completed_result(
    result: dict, input_scenario: str | None = None, buggy_code_index: int = 0
) -> bool:
    if not result.get("generated_tests"):
        return False
    metadata = result.get("mini_swe_agent")
    if not isinstance(metadata, dict):
        return input_scenario is None
    completed = (
        metadata.get("exit_status") == "Submitted"
        and metadata.get("test_file_created") is True
        and not metadata.get("policy_violations")
    )
    if not completed or input_scenario is None:
        return completed
    return metadata.get("input_scenario") == input_scenario and (
        not input_scenario.startswith("buggy-code")
        or metadata.get("buggy_code_index") == buggy_code_index
    )


def copy_container_file(env, container_path: PurePosixPath, destination: Path) -> str:
    container_id = getattr(env, "container_id", None)
    executable = getattr(getattr(env, "config", None), "executable", None)
    if not container_id or not executable:
        raise RuntimeError("Docker container information is unavailable")
    destination.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [executable, "cp", f"{container_id}:{container_path}", str(destination)],
        check=True,
        capture_output=True,
        text=True,
    )
    try:
        return destination.read_text(encoding="utf-8")
    finally:
        destination.unlink(missing_ok=True)


def write_results(path: Path, results: list[dict]) -> None:
    with _RESULTS_LOCK:
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)


def write_run_artifact(output_dir: Path, filename: str, key: str, value: object) -> None:
    """Store per-instance run data in one project-level JSON file."""
    path = output_dir / filename
    with _RUN_ARTIFACTS_LOCK:
        data = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
        data[key] = value
        temporary = path.with_suffix(path.suffix + ".tmp")
        temporary.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
        temporary.replace(path)


def compact_trajectory(data: dict) -> dict:
    """Remove reproducible configuration from the persisted trajectory."""
    info = data.get("info")
    if isinstance(info, dict):
        info.pop("config", None)
    return data


def process_instance(
    instance: dict,
    results: list[dict],
    output_dataset: Path,
    output_dir: Path,
    config: dict,
    image: str,
    language: str,
    test_framework: str | None,
    input_scenario: str,
    buggy_code_index: int,
    remove_tests: bool,
    progress_manager: RunBatchProgressManager,
) -> None:
    index = instance["_index"]
    instance_id = instance["instance_id"]
    target_type = resolve_target_type(instance)
    test_path, output_is_module = resolve_test_output(instance, target_type)
    instance_config = apply_target_budget(config, target_type)
    progress_manager.on_instance_start(instance_id)
    progress_manager.update_instance_status(instance_id, "Starting environment")

    env = None
    agent = None
    exit_status = "InfrastructureError"
    error_info: dict = {}
    generated_files: list[dict] = []
    generated_config_files: list[dict] = []
    modified_files: list[str] = []
    removed_test_files: list[str] = []
    bug_injected = False
    implementation_hidden = False
    started = time.monotonic()
    try:
        environment_config = instance_config.setdefault("environment", {})
        environment_config["image"] = image
        environment_config.setdefault("cwd", "/testbed")
        env = get_environment(environment_config, default_type="docker")
        if input_scenario.startswith("buggy-code"):
            inject_buggy_code(
                env,
                instance,
                buggy_code_index,
                output_dir / f".{instance_id}.bug_patch.tmp",
            )
            bug_injected = True
        elif input_scenario == "specification-only" and target_type == "function":
            hide_target_implementation(
                env,
                instance,
                language,
                output_dir / f".{instance_id}.hidden_implementation.tmp",
            )
            implementation_hidden = True
        if remove_tests:
            removed_test_files = remove_existing_tests(env, language)
            # All instances of a project run against the same clean checkout.
            # Keep one isolation manifest for the whole project, not one per function.
            manifest = output_dir / "removed_original_tests.json"
            with _RUN_ARTIFACTS_LOCK:
                if not manifest.exists():
                    manifest.write_text(
                        json.dumps(removed_test_files, indent=2, ensure_ascii=False), encoding="utf-8"
                    )
        if scenario_requires_artifact_rebuild(input_scenario) and language == "java":
            progress_manager.update_instance_status(instance_id, "Rebuilding sanitized Java artifacts")
            rebuild_java_scenario_artifacts(env, instance)
        if remove_tests:
            create_sanitized_git_baseline(env)
        target = PurePosixPath("/testbed") / test_path
        setup_command = (
            f"mkdir -p {shlex.quote(str(target))}"
            if output_is_module
            else f"mkdir -p {shlex.quote(str(target.parent))} && rm -f {shlex.quote(str(target))}"
        )
        setup = env.execute({"command": setup_command})
        if setup["returncode"] != 0:
            raise RuntimeError(f"Failed to prepare target test path: {setup['output']}")

        model = get_model(config=instance_config.get("model", {}))
        agent_config = dict(instance_config.get("agent", {}))
        # Keep trajectories in one project-level JSON instead of creating one
        # directory and trajectory file for every target function.
        agent_config["output_path"] = None
        agent = ProgressTrackingAgent(
            model,
            env,
            progress_manager=progress_manager,
            instance_id=instance_id,
            **agent_config,
        )
        info = agent.run(
            build_task(instance, language, test_framework, input_scenario, buggy_code_index),
            instance=instance,
        )
        exit_status = info.get("exit_status", "")

        status = env.execute({"command": "git status --porcelain --untracked-files=all"})
        modified_files = parse_modified_files(status["output"])
        generated_paths = (
            [
                path
                for path in modified_files
                if is_path_within(path, test_path)
                and PurePosixPath(path).suffix.lower() in TEST_SOURCE_SUFFIXES[language]
            ]
            if output_is_module
            else [str(test_path)]
        )
        for position, path in enumerate(generated_paths):
            safe_path = validate_test_path(path)
            exists = env.execute({"command": f"test -f {shlex.quote(str(PurePosixPath('/testbed') / safe_path))}"})
            if exists["returncode"] != 0:
                continue
            suffix = safe_path.suffix or ".txt"
            generated_files.append(
                {
                    "path": str(safe_path),
                    "code": copy_container_file(
                        env,
                        PurePosixPath("/testbed") / safe_path,
                        output_dir / f".{instance_id}.generated_{position}{suffix}",
                    ),
                }
            )
        config_paths = dict.fromkeys(path for path in modified_files if is_build_or_test_config_path(path))
        for position, path in enumerate(config_paths):
            safe_path = validate_test_path(path)
            exists = env.execute(
                {"command": f"test -f {shlex.quote(str(PurePosixPath('/testbed') / safe_path))}"}
            )
            if exists["returncode"] != 0:
                continue
            suffix = safe_path.suffix or ".txt"
            generated_config_files.append(
                {
                    "path": str(safe_path),
                    "code": copy_container_file(
                        env,
                        PurePosixPath("/testbed") / safe_path,
                        output_dir / f".{instance_id}.generated_config_{position}{suffix}",
                    ),
                }
            )
    except Exception as error:
        logger.error("Error processing %s: %s", instance_id, error, exc_info=True)
        exit_status = type(error).__name__
        error_info = {"exception": str(error), "traceback": traceback.format_exc()}
    finally:
        elapsed = time.monotonic() - started
        trajectory = None
        if agent is not None:
            trajectory = agent.save(
                None,
                {"info": {"exit_status": exit_status, **error_info}, "instance_id": instance_id},
            )
            trajectory = compact_trajectory(trajectory)
            write_run_artifact(output_dir, "trajectories.json", instance_id, trajectory)
        result = dict(results[index])
        result["generated_tests"] = [item["code"] for item in generated_files]
        result["generated_test_files"] = generated_files
        result["generated_config_files"] = generated_config_files
        result["mini_swe_agent"] = {
            "instance_id": instance_id,
            "image": image,
            "language": language,
            "target_type": target_type,
            "target_scope_prompt_version": TARGET_SCOPE_PROMPT_VERSION,
            "input_scenario": input_scenario,
            "buggy_code_index": buggy_code_index if input_scenario.startswith("buggy-code") else None,
            "repository_code_variant": (
                "buggy"
                if bug_injected
                else "implementation-hidden"
                if implementation_hidden
                else "original"
            ),
            "bug_injected": bug_injected,
            "implementation_hidden": implementation_hidden,
            "test_framework": resolve_test_framework(instance, language, test_framework),
            "resource_limits": {
                "step_limit": instance_config.get("agent", {}).get("step_limit", 0),
                "cost_limit": instance_config.get("agent", {}).get("cost_limit", 0),
                "wall_time_limit_seconds": instance_config.get("agent", {}).get("wall_time_limit_seconds", 0),
                "command_timeout_seconds": instance_config.get("environment", {}).get("timeout"),
                "container_timeout": instance_config.get("environment", {}).get("container_timeout"),
            },
            "test_isolation": {
                "existing_tests_removed": remove_tests,
                "removed_test_file_count": len(removed_test_files),
                "git_history_reinitialized": remove_tests,
                "manifest": str(output_dir / "removed_original_tests.json") if remove_tests else None,
            },
            "exit_status": exit_status,
            "test_output": {"path": str(test_path), "kind": "module" if output_is_module else "file"},
            "test_file_created": bool(generated_files),
            "modified_files": modified_files,
            "policy_violations": [
                path
                for path in modified_files
                if not is_allowed_modified_path(path, test_path, output_is_module=output_is_module)
            ],
            "time_seconds": elapsed,
            "model_cost": agent.cost if agent is not None else 0.0,
            "api_calls": agent.n_calls if agent is not None else 0,
            "trajectory": str(output_dir / "trajectories.json"),
            **error_info,
        }
        results[index] = result
        write_results(output_dataset, results)
        if env is not None:
            env.cleanup()
        progress_manager.on_instance_end(instance_id, exit_status)


@app.command()
def main(
    dataset: Path = typer.Option(..., "--dataset", exists=True, readable=True, help="Input target dataset JSON"),
    image: str = typer.Option(..., "--image", help="Docker image containing the clean project"),
    output_dataset: Path | None = typer.Option(None, "--output-dataset", help="Result JSON with generated test code"),
    output: Path | None = typer.Option(None, "-o", "--output", help="Trajectory and extracted-file directory"),
    language: str = typer.Option("auto", "--language", help="auto, java, python, or javascript/js"),
    test_framework: str | None = typer.Option(
        None,
        "--test-framework",
        help="Override framework description; otherwise use entry.test_framework or language default",
    ),
    input_scenario: str = typer.Option(
        ...,
        "--input-scenario",
        help=(
            "Prompt evidence: source-code-only, source-code-plus-specification, buggy-code-only, "
            "buggy-code-plus-specification, or specification-only"
        ),
    ),
    buggy_code_index: int = typer.Option(
        0,
        "--buggy-code-index",
        min=0,
        help="Index into entry.buggy_code when a buggy-code scenario is selected",
    ),
    slice_spec: str = typer.Option("", "--slice", help="Python slice, for example 0:5"),
    filter_spec: str = typer.Option("", "--filter", help="Instance ID regular expression"),
    shuffle: bool = typer.Option(False, "--shuffle", help="Shuffle deterministically"),
    workers: int = typer.Option(1, "-w", "--workers", min=1),
    model: str | None = typer.Option(None, "-m", "--model"),
    model_class: str | None = typer.Option(None, "--model-class"),
    redo_existing: bool = typer.Option(False, "--redo-existing"),
    remove_tests: bool = typer.Option(
        True,
        "--remove-existing-tests/--keep-existing-tests",
        help="Remove original test sources and Git history before the agent starts",
    ),
    config_spec: list[str] = typer.Option([str(DEFAULT_CONFIG_FILE)], "-c", "--config"),
) -> None:
    if input_scenario not in INPUT_SCENARIOS:
        raise typer.BadParameter(
            f"Must be one of: {', '.join(INPUT_SCENARIOS)}", param_hint="--input-scenario"
        )
    requires_sanitized_history = input_scenario.startswith("buggy-code") or (
        input_scenario == "specification-only"
    )
    if requires_sanitized_history and not remove_tests:
        raise typer.BadParameter(
            "Buggy-code and specification-only scenarios require --remove-existing-tests so Git history "
            "cannot reveal original code",
            param_hint="--keep-existing-tests",
        )
    raw = json.loads(dataset.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise typer.BadParameter("Dataset must be a JSON array")
    output_path = output or Path(f"testgen_results_{dataset.stem}_{int(time.time())}")
    output_path.mkdir(parents=True, exist_ok=True)
    result_path = output_dataset or output_path / f"{dataset.stem}_with_tests.json"
    result_path.parent.mkdir(parents=True, exist_ok=True)
    results = json.loads(result_path.read_text(encoding="utf-8")) if result_path.exists() else raw
    if len(results) != len(raw):
        raise typer.BadParameter("Existing output dataset length does not match the input dataset")
    write_results(result_path, results)
    add_file_handler(output_path / "minisweagent.log")

    instances = []
    for index, entry in enumerate(raw):
        instance = dict(entry)
        instance["_index"] = index
        instance["instance_id"] = make_instance_id(entry, index)
        instances.append(instance)
    instances = filter_instances(instances, filter_spec=filter_spec, slice_spec=slice_spec, shuffle=shuffle)
    if not redo_existing:
        instances = [
            instance
            for instance in instances
            if not is_completed_result(results[instance["_index"]], input_scenario, buggy_code_index)
        ]

    configs = [get_config_from_spec(spec) for spec in config_spec]
    configs.append({"model": {"model_name": model or UNSET, "model_class": model_class or UNSET}})
    config = recursive_merge(*configs)
    progress_manager = RunBatchProgressManager(len(instances), output_path / f"exit_statuses_{int(time.time())}.yaml")

    def run(futures: dict[concurrent.futures.Future, str]) -> None:
        for future in concurrent.futures.as_completed(futures):
            try:
                future.result()
            except concurrent.futures.CancelledError:
                pass
            except Exception as error:
                progress_manager.on_uncaught_exception(futures[future], error)

    with Live(progress_manager.render_group, refresh_per_second=4):
        with concurrent.futures.ThreadPoolExecutor(max_workers=workers) as executor:
            futures = {
                executor.submit(
                    process_instance,
                    instance,
                    results,
                    result_path,
                    output_path,
                    config,
                    image,
                    infer_language(instance, language),
                    test_framework,
                    input_scenario,
                    buggy_code_index,
                    remove_tests,
                    progress_manager,
                ): instance["instance_id"]
                for instance in instances
            }
            try:
                run(futures)
            except KeyboardInterrupt:
                for future in futures:
                    future.cancel()
                run(futures)

    logger.info("Generated tests written to %s", result_path)


if __name__ == "__main__":
    app()
