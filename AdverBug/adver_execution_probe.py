"""Observe target calls inside the pytest process without changing verdicts."""
import json
import os
import sys
from pathlib import Path


def pytest_sessionstart(session):
    path, name, start, output = json.loads(os.environ.pop("ADVER_PY_TRACE"))
    source = Path(path).resolve()
    previous = sys.getprofile()
    observed = set()
    calls = 0

    def profile(frame, event, arg):
        nonlocal calls
        if event == "call" and frame.f_code.co_name == name:
            code = frame.f_code
            observed.add(code.co_filename)
            if code.co_firstlineno == start and Path(code.co_filename).resolve() == source:
                calls += 1
        if previous:
            previous(frame, event, arg)

    def finish():
        sys.setprofile(previous)
        loaded = any(os.path.realpath(module.__dict__.get("__file__") or "") == str(source)
                     for module in list(sys.modules.values()) if isinstance(module, type(sys))
                     and isinstance(module.__dict__.get("__file__"), str))
        Path(output).write_text(json.dumps(dict(source=str(source), loaded=loaded,
                                                calls=calls, observed_paths=sorted(observed))))

    session.config.add_cleanup(finish)
    sys.setprofile(profile)
