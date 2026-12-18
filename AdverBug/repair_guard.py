"""Static checks for closed-book repairs. No parser dependencies in benchmark images."""
import ast
import re


def _python_signature(source):
    tree = ast.parse(source)
    protected = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name.startswith("test"):
            protected.append((node.name, ast.dump(node.args), tuple(map(ast.dump, node.decorator_list))))
        elif isinstance(node, (ast.Assert, ast.Return, ast.Raise, ast.ExceptHandler)):
            protected.append(ast.dump(node))
        elif isinstance(node, ast.Constant) and not isinstance(node.value, str):
            protected.append(ast.dump(node))
        elif isinstance(node, ast.Call):
            name = getattr(node.func, "attr", getattr(node.func, "id", ""))
            if name.startswith(("assert", "skip")) or name in {"raises", "fail", "xfail", "warns"}:
                protected.append(ast.dump(node))
            elif node.args or node.keywords:
                protected.append(tuple(ast.dump(arg) for arg in [*node.args, *node.keywords]))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)) and isinstance(
                node.value, (ast.Constant, ast.List, ast.Tuple, ast.Dict, ast.UnaryOp, ast.Set)):
            protected.append(ast.dump(node))
    return protected


_TOKEN = re.compile(
    r'''//[^\n]*|/\*[\s\S]*?\*/|"(?:\\.|[^"\\])*"|'(?:\\.|[^'\\])*'|\x60(?:\\.|[^\x60\\])*\x60|[\w$]+|[^\s]'''
)


_JS_SETUP_ERROR = re.compile(
    r"Cannot find module|MODULE_NOT_FOUND|ERR_MODULE_NOT_FOUND|SyntaxError:|unexpected token|"
    r"does not provide an export|Must use import to load ES Module|"
    r"ReferenceError: (?:jest|require|module|exports|describe|test|it|expect|"
    r"beforeEach|afterEach|beforeAll|afterAll|TextDecoder|TextEncoder) is not defined",
    re.I,
)


_JS_ASSERTION = re.compile(
    r"AssertionError|JestAssertionError|Matcher error:|Expected(?:[ \t]+\w+){0,4}:|"
    r"Received(?:[ \t]+\w+){0,4}:|expect\(received\)\.|expect\.assertions\(",
    re.I,
)
_JS_RUNTIME = re.compile(
    r"^\s*(?:TypeError|ReferenceError|RangeError|URIError|EvalError|Error):\s+\S", re.M
)


def js_failure_kind(message):
    """Classify a Jest diagnostic, giving assertion failures priority."""
    text = re.sub(r"\x1b\[[0-9;]*m", "", str(message or ""))
    if _JS_ASSERTION.search(text):
        return "assertion"
    if _JS_SETUP_ERROR.search(text):
        return "load"
    if _JS_RUNTIME.search(text):
        return "runtime"
    return "unknown"


def js_repair_kind(buggy, original):
    """Use conservative routing when Jest failures are mixed or ambiguous."""
    kinds = []
    for result in (buggy, original):
        if result.get("passed") or result.get("returncode") == -1:
            return "false_positive"
        reported = result.get("failure_kinds") or []
        kind = js_failure_kind(result.get("output"))
        if kind == "assertion" or "assertion" in reported:
            return "false_positive"
        if reported:
            kinds.append(set(reported))
        else:
            kinds.append({"load" if result.get("load_error") else kind})
    if kinds == [{"load"}, {"load"}]:
        return "load"
    if kinds == [{"runtime"}, {"runtime"}]:
        return "runtime"
    return "false_positive"


def js_setup_failure(buggy, original):
    return js_repair_kind(buggy, original) == "load"


_JS_IMPORT = re.compile(
    r"""\bimport\s+(?:[\w$]+\s*,?\s*)?(?:\{[\w$\s,]*\}|\*\s+as\s+[\w$]+)?\s*from\s*"""
    r"""|\b(?:const|let|var)\s+\{[\w$\s,:]*\}\s*=\s*require\s*\(\s*"""
)


def _setup_tokens(tokens):
    # Operate on tokens so import-like strings and comments cannot hide assertions.
    normalized = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in ("import", "const", "let", "var"):
            j = i + 1
            while j < len(tokens) and re.fullmatch(r"[\w$]+|[{},:*]", tokens[j]):
                if tokens[j] == "from":
                    break
                j += 1
            if token != "import" and tokens[j:j+3] == ["=", "require", "("]:
                j += 2
            if (j + 1 < len(tokens) and tokens[j+1][0] in "'\""
                    and _JS_IMPORT.fullmatch(" ".join(tokens[i:j+1]))):
                # Do not treat destructured Jest globals as test calls.
                i = j + 2
                if tokens[j] == "(" and tokens[i:i+1] == [")"]:
                    i += 1
                continue
        if token[0] in "'\"`" and tokens[i-1:i] == ["("]:
            if (tokens[max(0, i-2):i] in (["import", "("], ["require", "("])
                    or (i >= 4 and tokens[i-4:i-2] == ["jest", "."]
                        and tokens[i-2] in {"mock", "doMock", "unmock", "unstable_mockModule",
                                            "requireActual", "requireMock", "setMock"})):
                token = "__MODULE_PATH__"
        normalized.append(token)
        i += 1
    return normalized


def _signature(source, *, setup=False):
    tokens = [m.group() for m in _TOKEN.finditer(source)
              if not m.group().startswith(("//", "/*"))]
    if setup:
        tokens = _setup_tokens(tokens)
    return _protected_tokens(tokens)


def _protected_tokens(tokens):
    protected = []
    for i, token in enumerate(tokens):
        if token in {"test", "it", "describe", "xtest", "xit", "fit", "ftest", "xdescribe", "fdescribe"}:
            protected.append(tuple(tokens[i:i + 3]))
        if token in {"@", "catch", "return", "throw", "skip", "only", "todo", "disabled"}:
            protected.append(tuple(tokens[i:i + 2]))
        if token in {"Test", "ParameterizedTest", "RepeatedTest", "TestFactory", "TestTemplate"}:
            end = next((j for j in range(i, len(tokens)) if tokens[j] in ("{", ";")), len(tokens))
            protected.append(tuple(tokens[i:end]))
        if token.startswith(("assert", "assume")) or token in {"expect", "fail", "verify"}:
            # Include chained matchers and nested arguments, ignoring formatting.
            depth = 0
            end = len(tokens)
            for j in range(i, len(tokens)):
                if tokens[j] in ("(", "[", "{"):
                    depth += 1
                elif tokens[j] in (")", "]", "}"):
                    depth -= 1
                if depth < 0 or (not depth and tokens[j] == ";"):
                    end = j
                    break
                if not depth and tokens[j] == ")" and tokens[j+1:j+2] != ["."]:
                    end = j + 1
                    break
            protected.append(tuple(tokens[i:end]))
        if token[0].isdigit() or token[0] in "'\"\x60" or token in {"true", "false", "null", "undefined"}:
            if tokens[max(0, i-2):i] == ["require", "("] or tokens[i-1:i] == ["from"]:
                continue
            protected.append((tokens[i-1] if i and tokens[i-1] in ("-", "+") else "", token))
    return protected


def _runtime_signature(source):
    """Allow Jest setup changes, retaining assertion chains, inputs and control flow."""
    tokens = [m.group() for m in _TOKEN.finditer(source)
              if not m.group().startswith(("//", "/*"))]
    protected = []
    for i, token in enumerate(tokens):
        # Jest 30 removed this alias. Only normalize the matcher call itself.
        if (token == "toThrowError" and tokens[i-1:i] == ["."]
                and tokens[i+1:i+2] == ["("] and i >= 2
                and tokens[i-2] in (")", "not", "rejects", "resolves")):
            tokens[i] = "toThrow"
        if token in {"if", "else", "switch", "try", "finally", "while", "for", "await",
                     "beforeAll", "beforeEach", "afterAll", "afterEach", "xit", "xtest"}:
            protected.append(token)
        if token in {"test", "it", "describe", "expect", "assert"} and tokens[i+1:i+2] == ["="]:
            protected.append(("assignment", token))
    # Retain the full assertion text before normalizing import and spy setup.
    assertions = [part for part in _protected_tokens(tokens)
                  if part[0] in {"expect", "assert", "fail", "verify"}]
    tokens = _setup_tokens(tokens)
    # A new spy can need a method-name string. Do not ignore other string arguments.
    for i in range(6, len(tokens) - 1):
        if (tokens[i-6:i-2] == ["jest", ".", "spyOn", "("] and tokens[i-1] == ","
                and tokens[i+1] == ")" and re.fullmatch(r"""['"][\w$]+['"]""", tokens[i])):
            tokens[i] = "__SPY_METHOD__"
    return protected, assertions, _protected_tokens(tokens)


def repair_violation(language, before, after, *, setup=False, runtime=False):
    if not after or before == after:
        return ""
    signature = _python_signature if language == "python" else _signature
    if language == "javascript" and runtime:
        signature = _runtime_signature
    try:
        if language == "javascript" and setup:
            if _signature(before, setup=True) != _signature(after, setup=True):
                return "setup repair changed protected test behavior"
            return ""
        if signature(before) != signature(after):
            return "closed-book repair changed protected test behavior"
    except (SyntaxError, ValueError, RecursionError):
        return "closed-book repair could not be verified"
    return ""
