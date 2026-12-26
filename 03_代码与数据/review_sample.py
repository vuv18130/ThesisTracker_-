"""Paired manual review of archived updates, selected without using outcomes."""
import random

import pandas as pd

import config as C
from evaluate import group, load_run
from views import delta, pct


def _updates(stocks):
    updates = {}
    for code, stock in stocks.items():
        tasks = {task['task_id']: task for task in stock['tasks']}
        for task_id, sequence in group(stock).items():
            task = tasks[task_id]
            for row in sequence:
                if abs(delta(row)) >= .01:
                    key = (code, task['category'], task_id, row['as_of'])
                    updates[key] = (task, row)
    return updates


def sample(independent, memory, seed=20261225):
    rng = random.Random(seed)
    first, second = _updates(independent), _updates(memory)
    common = sorted(key for key in first.keys() & second.keys() if first[key][0] == second[key][0])
    pairs = []
    for code in sorted(C.UNIVERSE):
        candidates = [key for key in common if key[0] == code and key[1] == 'fundamental']
        if not candidates:
            raise ValueError(f'{code} 无共同财报更新，不能生成完整抽样表')
        pairs.append(rng.choice(candidates))
    market = [key for key in common if key[1] == 'market']
    for task_id in rng.sample(sorted({key[2] for key in market}), 2):
        pairs.append(rng.choice([key for key in market if key[2] == task_id]))
    rng.shuffle(pairs)
    rows = []
    for number, key in enumerate(pairs, 1):
        code, category, task_id, day = key
        for name, stocks, updates in [('pro-stateless', independent, first), ('pro-full', memory, second)]:
            task, row = updates[key]
            references = [stocks[code]['cited_evidence'][ref] for ref in row['evidence']]
            pages = '；'.join(f"{ref['ann_id']}.pdf 第{ref['page']}页" for ref in references)
            rows.append({'配对': number, '公司': C.UNIVERSE[code]['name'], '任务编号': task_id,
                         '判断日': day, '命题': task['claim'], '批次': name, '上次概率': pct(row['prev_prob']),
                         '本次概率': pct(row['prob']), '模型原文': row['reason'], '原文定位': pages,
                         '证据支持度': '', '数字与口径正确': '', '推理成立': '', '复核人及备注': ''})
    return rows


if __name__ == '__main__':
    output = C.RUNS / 'figures/review_template.csv'
    output.parent.mkdir(parents=True, exist_ok=True)
    rows = sample(load_run('pro-stateless'), load_run('pro-full'))
    if output.exists():
        raise SystemExit('抽样表已存在。请先另存人工评审记录，避免覆盖。')
    pd.DataFrame(rows).to_csv(output, mode='x', index=False, encoding='utf-8-sig')
    print(f'已抽取 {len(rows)} 条历史更新，人工评价列留空：{output}')
