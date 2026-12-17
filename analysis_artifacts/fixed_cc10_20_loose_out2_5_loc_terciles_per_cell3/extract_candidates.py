"""Re-extract existing benchmark projects with LOC>=10, CC>=1, fanout>=0."""
import concurrent.futures
import hashlib
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
PYTHON = "/data/home/cjy/miniconda3/envs/software-testing/bin/python"


def extract(item):
    language, name, project = item
    output = OUT / "candidates" / language / (name + ".json")
    log = OUT / "logs" / (language + "_" + name + ".log")
    output.parent.mkdir(parents=True, exist_ok=True)
    log.parent.mkdir(exist_ok=True)
    command = [PYTHON, str(ROOT / "extract_functions" / ({"python":"py","java":"java","js":"js"}[language]+"_extra.py")),
               "--project-root", project, "--output", str(output), "--selection-mode", "all",
               "--min-loc", "10", "--min-complexity", "1", "--min-outgoing-degree", "0"]
    if language == "js":
        command += ["--min-project-functions", "1"]
    commit = subprocess.check_output(["git", "-C", project, "rev-parse", "HEAD"], text=True).strip()
    with log.open("w") as stream:
        result = subprocess.run(command, stdout=stream, stderr=subprocess.STDOUT, cwd=ROOT)
    info = dict(language=language, name=name, project_root=project, commit=commit, returncode=result.returncode, command=command)
    if result.returncode == 0:
        rows=json.loads(output.read_text())
        info.update(count=len(rows), sha256=hashlib.sha256(output.read_bytes()).hexdigest())
    (OUT / "logs" / (language+"_"+name+".json")).write_text(json.dumps(info,ensure_ascii=False,indent=2))
    print(language,name,info.get("count","FAILED"),flush=True)
    return info


if __name__ == "__main__":
    import sys

    if len(sys.argv) == 4:
        result = extract((sys.argv[1], sys.argv[2], sys.argv[3]))
        sys.exit(0 if result["returncode"] == 0 else result["returncode"])
    items=[]
    for language in ("python","js","java"):
        for file in sorted((ROOT/"dataset/loc_ge_100_out_3_loose"/language).glob("*.json")):
            if file.stem.endswith("_specification") or file.stem=="llmgen_js_menace-classic":
                continue
            rows=json.loads(file.read_text())
            items.append((language,file.stem,rows[0]["project_root"]))
    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        results=list(pool.map(extract,items))
    (OUT/"extraction_manifest.json").write_text(json.dumps(results,ensure_ascii=False,indent=2))
    assert all(r["returncode"]==0 for r in results)
