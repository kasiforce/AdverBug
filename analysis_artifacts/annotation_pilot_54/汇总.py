"""从两套独立表单和裁决输入重建只读汇总。可从任意目录运行。"""
import csv
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ADMIN = ROOT / "协调者"
LEVELS = ("基础", "进阶", "挑战")
PENDING = "待确认"
STAGES = (("校准12", "校准", 12), ("独立42", "独立", 42))


def read(path):
    with path.open(encoding="utf-8-sig", newline="") as stream:
        return list(csv.DictReader(stream))


def save(name, rows):
    path = ADMIN / name
    temporary = path.with_suffix(".tmp")
    with temporary.open("w", encoding="utf-8-sig", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    temporary.replace(path)


def indexed(rows):
    by_id = {r["编号"]: r for r in rows}
    if len(rows) != len(by_id) or "" in by_id:
        raise ValueError("任务编号有重复或缺失")
    return by_id


def check_label(label, subtype, status, evidence, version, ident):
    if label not in ("", PENDING, *LEVELS):
        raise ValueError(f"{ident} 等级无效：{label}")
    if label == "挑战" and (subtype not in ("路径构造难", "结果验证难", "两者兼有")
                          or status != "已确认" or not evidence.strip()):
        raise ValueError(f"{ident} 的挑战判定缺少子型或已确认的证据")
    if label in LEVELS and not version.strip():
        raise ValueError(f"{ident} 缺少指南版本")


def agreement(rows):
    formal = [r for r in rows if r["阶段"] == "独立"]
    versions = {r[p+"_指南版本"].strip() for r in formal for p in ("A", "B")
                if r[p+"_独立等级"]}
    if "" in versions or len(versions) > 1:
        raise ValueError("独立阶段所有已提交记录应采用同一冻结版指南")
    n_submitted = sum(bool(r["A_独立等级"] and r["B_独立等级"]) for r in formal)
    counts = Counter((r["A_独立等级"], r["B_独立等级"]) for r in formal
                     if r["A_独立等级"] in LEVELS and r["B_独立等级"] in LEVELS)
    n = sum(counts.values())
    diagonal = sum(counts[a, a] for a in LEVELS)
    kappa = None
    if n_submitted == len(formal) and n:
        margins_a = Counter()
        margins_b = Counter()
        observed_loss = expected_loss = 0
        for (a, b), count in counts.items():
            margins_a[a] += count
            margins_b[b] += count
            observed_loss += abs(LEVELS.index(a) - LEVELS.index(b)) * count / n
        for i, a in enumerate(LEVELS):
            for j, b in enumerate(LEVELS):
                expected_loss += abs(i-j) * margins_a[a] * margins_b[b] / n**2
        if expected_loss:
            kappa = 1 - observed_loss / expected_loss
    result = [{"独立任务": len(formal), "双方已提交含待确认": n_submitted, "有效三级配对": n,
               "已提交但含待确认": n_submitted-n, "完全一致对数": diagonal,
               "完全一致率": diagonal/n if n_submitted == len(formal) and n else "N/A",
               "线性加权Cohen_kappa": kappa if kappa is not None else "N/A"}]
    matrix = [{"A等级": a, **{f"B_{b}": counts[a,b] for b in LEVELS}} for a in LEVELS]
    return result, matrix


def main():
    final = indexed(read(ADMIN / "裁决输入.csv"))
    rows = []
    for stem, phase, n in STAGES:
        a, b = (indexed(read(ROOT / f"标注者{person}" / (stem+".csv"))) for person in "AB")
        if len(a) != n or a.keys() != b.keys():
            raise ValueError(f"{phase}表单编号或数量不符")
        for ident, ar in a.items():
            br = b[ident]
            fields = list(ar)
            split = fields.index("实际调用入口")
            fixed = {k: ar[k] for k in fields[:split]}
            if list(br) != fields or any(br[k] != v for k, v in fixed.items()) or fixed["阶段"] != phase:
                raise ValueError(f"{ident} 两份表单静态信息不一致")
            for source in (ar, br):
                check_label(source["独立等级"], source["挑战子型"], source["证据状态"],
                            source["证据位置及命令或源码依据"], source["指南版本"], ident)
            item = final[ident]
            check_label(item["最终等级"], item["最终挑战子型"], item["最终证据状态"],
                        item["裁决理由与证据位置"], item["裁决指南版本"], ident)
            if item["最终等级"] in LEVELS and not (ar["独立等级"] and br["独立等级"] and item["裁决理由与证据位置"].strip()):
                raise ValueError(f"{ident} 最终等级缺少独立意见或裁决记录")
            rows.append({**fixed, **{"A_"+k: ar[k] for k in fields[split:]},
                         **{"B_"+k: br[k] for k in fields[split:]}, **item})
    if indexed(rows).keys() != final.keys():
        raise ValueError("裁决输入的编号与两阶段任务清单不一致")
    distribution = []
    for cell in read(ADMIN / "静态格清单.csv"):
        subset = [r for r in rows if all(r[k] == cell[k] for k in ("项目", "原CC格", "原宽松出度格"))]
        if len(subset) != int(cell["试标数"]):
            raise ValueError("静态格数量不符")
        counts = Counter(r["最终等级"] for r in subset)
        distribution.append({**cell, **{k: counts[k] for k in (*LEVELS, PENDING)}, "尚未裁决": counts[""]})
    stats, matrix = agreement(rows)
    save("54项总表.csv", rows)
    save("静态格与最终等级.csv", distribution)
    save("独立42一致性.csv", stats)
    save("独立42混淆表.csv", matrix)


if __name__ == "__main__":
    main()
