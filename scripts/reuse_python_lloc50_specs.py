"""Reuse specifications only when target identity and normalized source AST match."""

import ast
import csv
import json
import textwrap
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CURRENT = ROOT / 'dataset/lloc50_cross_language/python'
OLD = ROOT / 'dataset/loc_ge_100_out_3_loose/python'
OUTPUT = ROOT / 'dataset/lloc50_cross_language/python_adverbug_20261213'
PROJECTS = ['darts', 'dowhy', 'jc', 'plotly', 'scikit', 'sktime', 'sqlglot', 'textual']
SECTIONS = ['Functional Description:', 'Args:', 'Returns:', 'Preconditions:',
            'Postconditions:', 'Invariants:', 'Exception:']


def identity(record):
    return (record['src_file'], record.get('full_class_name') or record.get('class_name') or '', record['name'])


def source_trees(code):
    variants = [code, textwrap.dedent(code)]
    if '\n' in code:
        first, rest = code.split('\n', 1)
        # Legacy extraction stripped only the first line's class indentation.
        variants += [textwrap.dedent(' ' * n + first + '\n' + rest) for n in (4, 8, 12)]
    trees = set()
    for variant in variants:
        try:
            tree = ast.parse(variant)
        except SyntaxError:
            continue
        if len(tree.body) == 1 and isinstance(tree.body[0], (ast.FunctionDef, ast.AsyncFunctionDef)):
            trees.add(ast.dump(tree, include_attributes=False))
    return trees


def main():
    OUTPUT.mkdir(exist_ok=True)
    summary, provenance = [], []
    for project in PROJECTS:
        targets = json.loads((CURRENT / f'{project}.json').read_text())
        source = OLD / f'{project}_specification.json'
        old = json.loads(source.read_text())
        reused = 0
        for index, target in enumerate(targets):
            matches = [(j, r) for j, r in enumerate(old)
                       if identity(r) == identity(target)
                       and source_trees(r['code']) & source_trees(target['code'])
                       and r.get('specification_status') == 'ok'
                       and all(section in r.get('specification', '') for section in SECTIONS)]
            if not matches:
                continue
            if len({r['specification'] for _, r in matches}) != 1:
                raise ValueError(f'Conflicting specifications: {project}/{index}')
            old_index, matched = matches[0]
            target['specification'] = matched['specification']
            target['specification_status'] = 'ok'
            provenance.append(dict(project=project,index=index,src_file=target['src_file'],
                class_name=target.get('full_class_name') or target.get('class_name') or '',
                name=target['name'],source=str(source.relative_to(ROOT)),source_index=old_index,
                match='exact_text' if target['code'] == matched['code'] else 'ast_equivalent_after_indent_normalization'))
            reused += 1
        output = OUTPUT / f'{project}_specification.json'
        if output.exists():
            previous = json.loads(output.read_text())
            if previous != targets:
                raise ValueError(f'Refusing to overwrite different prepared specifications: {output}')
        output.write_text(json.dumps(targets,ensure_ascii=False,indent=2)+'\n')
        original = json.loads((CURRENT / f'{project}.json').read_text())
        assert all(all(record[k] == value for k,value in before.items())
                   for before,record in zip(original,targets))
        summary.append(dict(project=project,targets=len(targets),old_specifications=len(old),
                            reused=reused,needs_generation=len(targets)-reused))
    with (OUTPUT / 'reused_specifications.csv').open('w',encoding='utf-8-sig',newline='') as stream:
        writer = csv.DictWriter(stream,fieldnames=list(provenance[0]))
        writer.writeheader()
        writer.writerows(provenance)
    totals = {key:sum(row[key] for row in summary)
              for key in ['targets','old_specifications','reused','needs_generation']}
    assert totals['targets'] == 154 and totals['reused'] == 56
    (OUTPUT / 'reuse_summary.json').write_text(json.dumps(dict(totals=totals,projects=summary),ensure_ascii=False,indent=2)+'\n')
    (OUTPUT / 'README.md').write_text(
        '# Python specification 复用准备\n\n'
        '范围为 lloc50_cross_language/python 的全部 154 个函数，不剔除旧数据集重叠函数。'
        '从 loc_ge_100_out_3_loose/python 的 97 条旧 spec 中复用 56 条，98 条尚需生成。\n\n'
        '匹配键为源文件、完整类名（缺失时类名）和函数名，再比较包含装饰器、参数、函数体及文档字符串的 AST。'
        '旧数据的首行缩进截断只做规范化；不忽略函数体差异，不按行号或同名方法直接套用。'
        '只复制 specification 和 specification_status，保留本次数据集其他字段。'
        '旧 spec 的章节和状态已检查；本步骤不代表重新完成源码语义审查。\n\n'
        '各项目 *_specification.json 保留全部函数，其中未命中的记录尚无 specification。'
        '复用来源和旧记录索引见 reused_specifications.csv，项目统计见 reuse_summary.json。\n')
    print(json.dumps(dict(totals=totals,projects=summary),ensure_ascii=False,indent=2))


if __name__ == '__main__':
    main()
