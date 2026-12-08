"""Compare fixed fanout cuts using only extracted static metrics."""
import csv
import json
import math
from collections import Counter
from pathlib import Path
from statistics import median

OUT=Path(__file__).resolve().parent


def write(name, rows):
    with (OUT/name).open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]));w.writeheader();w.writerows(rows)


def quantile(values,p):
    return sorted(values)[max(0,math.ceil(len(values)*p)-1)]


def main(metric, prefix):
    summary,projects,comparison=[],[],[]
    languages={}
    for language in ("java","js","python"):
        groups={p.stem:json.loads(p.read_text()) for p in sorted((OUT/"candidates"/language).glob("*.json"))}
        groups={k:v for k,v in groups.items() if v}
        languages[language]=groups
        for name,rows in groups.items():
            vals=[r[metric] for r in rows]
            assert all(r["loc"]>=10 and r["complexity"]>=1 for r in rows)
            projects.append(dict(language=language,project=name,functions=len(rows),
                zero=sum(v==0 for v in vals),median=median(vals),
                q33=quantile(vals,1/3),q67=quantile(vals,2/3),
                p90=quantile(vals,.9),p95=quantile(vals,.95),max=max(vals)))
        vals=[r[metric] for rows in groups.values() for r in rows]
        summary.append(dict(language=language,projects=len(groups),functions=len(vals),
            zero=sum(v==0 for v in vals),median=median(vals),
            q33=quantile(vals,1/3),q67=quantile(vals,2/3),
            p90=quantile(vals,.9),p95=quantile(vals,.95),max=max(vals)))
        for a,b in [(0,2),(1,4),(2,4),(1,3),(1,5),(2,5),(2,8),(3,8),(3,10),(5,10),(5,15),(10,20)]:
            band=[0,0,0]; presence=[0,0,0]; empty=short=0;fan_empty=0;per_project_balance=[]
            for rows in groups.values():
                grid=[[0]*3 for _ in range(3)]
                for r in rows:
                    v=r[metric];j=int(v>a)+int(v>b)
                    cc=r["complexity"];i=int(cc>10)+int(cc>20)
                    grid[i][j]+=1;band[j]+=1
                totals=[sum(grid[i][j] for i in range(3)) for j in range(3)]
                for j,n in enumerate(totals):presence[j]+=int(n>0)
                fan_empty+=sum(n==0 for n in totals)
                empty+=sum(n==0 for row in grid for n in row)
                short+=sum(n<3 for row in grid for n in row)
                per_project_balance.append([n/len(rows) for n in totals])
            comparison.append(dict(language=language,low_max=a,middle_max=b,projects=len(groups),functions=len(vals),
                **{f"functions_{j}":band[j] for j in range(3)},
                **{f"projects_{j}":presence[j] for j in range(3)},
                **{f"project_equal_share_{j}":sum(x[j] for x in per_project_balance)/len(groups) for j in range(3)},
                fanout_empty_pct=fan_empty/(3*len(groups))*100,
                grid_empty_pct=empty/(9*len(groups))*100,
                grid_lt3_pct=short/(9*len(groups))*100))
    write(prefix+"language_distribution.csv",summary)
    write(prefix+"project_distribution.csv",projects)
    write(prefix+"fixed_cut_comparison.csv",comparison)
    hist=[]
    for language,groups in languages.items():
        counts=Counter(r[metric] for rows in groups.values() for r in rows)
        hist.extend(dict(language=language,fanout=v,count=n) for v,n in sorted(counts.items()))
    write(prefix+"fanout_histogram.csv",hist)
    print(json.dumps(summary,ensure_ascii=False,indent=2))
    for r in comparison:
        if (r["low_max"],r["middle_max"]) in [(1,3),(2,5),(3,8)]:
            print(r)


if __name__=="__main__":
    main("project_outgoing_degree", "strict_")
    main("loose_project_outgoing_degree", "loose_")
