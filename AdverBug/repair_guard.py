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


def js_setup_failure(buggy, original):
    """Both implementations must show a setup failure, not an assertion failure."""
    for result in (buggy, original):
        output = re.sub(r"\x1b\[[0-9;]*m", "", result.get("output", ""))
        if result.get("passed") or result.get("returncode") == -1:
            return False
        if re.search(r"AssertionError|Expected(?:\s+\w+)?:|Received:|Matcher error:", output):
            return False
        if not result.get("load_error") and not _JS_SETUP_ERROR.search(output):
            return False
    return True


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


def repair_violation(language, before, after, *, setup=False):
    if not after or before == after:
        return ""
    signature = _python_signature if language == "python" else _signature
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
