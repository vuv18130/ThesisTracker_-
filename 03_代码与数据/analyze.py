"""Render tabular results from the same rows used by the web comparison."""
import argparse
import config as C
import evaluate as ev
import report_charts as charts
from views import MODES, pct

FIGURES = {
    'brier_compare': '首次和最终判断的概率误差',
    'stability_tradeoff': '方向翻转、平均变动与更新方向',
    'case_replay': '寒武纪：从半年报判断到三季报验证',
    'calibration': '校准曲线与各区间样本数',
    'per_stock': '分公司共同任务的 Brier 分数',
    'asymmetry': '按最终结果分组的概率变动幅度',
    'weight_sensitivity': '六种更新权重的离线试验',
}


def number(value):
    return '—' if value is None else f'{value:.4f}'


def summary(scores, records, sweep=None, frames=None):
    shared = charts.shared_rows(scores, records)
    names = [MODES[s['mode']] for s in scores]
    if len(set(names)) != len(names):
        names = [s['run_name'] for s in scores]
    n = len(shared[0]); nf = sum(r['cat']=='fundamental' for r in shared[0])
    out = ['# ThesisTracker ｜ 投研判断更新实验', '',
           f'验证截至 {C.RESOLVE_END}。共同样本共 {n} 个命题：财报 {nf} 个，行情 {n-nf} 个。'
           'Brier 是概率与 0/1 结果的均方误差，越小越好。最终判断指实际结果可见前的最后一次判断。', '']

    def table(title, columns, rows):
        out.extend([f'## {title}', '', '| ' + ' | '.join(columns) + ' |', '|---|'+'---:|'*(len(columns)-1)])
        out.extend('| ' + ' | '.join(map(str,row)) + ' |' for row in rows)
        out.append('')

    table('1. 同一批命题，按任务等权比较', ['模式','批次','共同 N','首次 Brier','最终 Brier','最终准确率'],
          [(label, s['run_name'], n, number(s['common_first']['brier']), number(s['common']['brier']),
            f"{s['common']['acc']:.2%}") for s,label in zip(scores,names)])
    out += ['概率达到 50% 视为预测成立。自适应模拟复用独立重估的概率与证据，不能计为新增模型推理。','']
    table('2. 各批次全量与分类误差', ['模式','全量 N','最终 Brier','准确率','财报 N','财报最终','行情 N','行情首次','行情最终'],
          [(label,s['final']['n'], number(s['final']['brier']),pct(s['final']['acc']),s['fund']['n'],number(s['fund']['brier']),
            s['market']['n'],number(s['market_first']['brier']),number(s['market']['brier'])) for s,label in zip(scores,names)])
    out += ['静态基线只覆盖期初行情任务，不能拿它的全量成绩与动态组直接排名。分类误差均为 Brier。','']
    table('3. 判断如何更新（各组全量）', ['模式','相邻更新','翻转次数','平均绝对变动','方向正确 / 有效更新','方向正确率','原页核查'],
          [(label,s['n_updates'],s['flips'],number(s['mean_abs_shift']) if s['n_updates'] else '—',
            f"{s['n_correct_updates']} / {s['n_nonzero_updates']}" if s['n_nonzero_updates'] else '—',
            f"{s['update_dir_acc']:.1%}" if s['update_dir_acc'] is not None else '—',
            s['quote_verified'] if s['mode']!='adaptive' else '复用独立组') for s,label in zip(scores,names)])
    out += ['翻转指跨越 50% 判定线。平均绝对变动含维持；概率差四舍五入至四位小数后，绝对值 ≥ 0.01 才计入方向分母。'
            '结果为真时上调、为假时下调，记为方向正确。各组分母不同。原文匹配不代表推理可靠。','']
    by_stock = []
    for code, meta in C.UNIVERSE.items():
        data = [ev.stats([r for r in group if r['code']==code]) for group in shared]
        if data[0]['n']:
            by_stock.append([meta['name']+' '+code,data[0]['n']]+[number(x['brier']) for x in data])
    table('4. 分公司最终 Brier（共同样本）',['公司','共同 N',*names],by_stock)
    if sweep is not None:
        table('5. 同一独立重估序列上的敏感性试验', ['正式财报 / 其他权重','任务数','最终 Brier','翻转次数','平均绝对变动'],
              [(pct(r['正式财报权重'])+' / '+pct(r['其他披露权重']),r['任务数'],number(r['最终Brier']),r['翻转次数'],
                number(r['平均变动幅度'])) for r in sweep.to_dict('records')])
        out += ['0% 锁定每项任务首次独立概率，不等于静态组；100% 复现独立重估。权重未在独立样本上选择或验证。','']
        audit = frames['disclosure_audit.csv']; outcomes = frames['outcomes.csv']
        out += ['## 6. 样本与可复核明细','',
                f"原始模型：{scores[0]['model']}，三批共 {len(frames['history.csv'])} 次判断。"
                f"从 {len(frames['announcements.csv'])} 份公告回查 {len(audit)} 期报表，其中 {audit['披露日期不同'].sum()} 期的披露日期与原数据不同。"
                f"按首次披露口径重算，{len(outcomes)} 项中有 {(outcomes['历史标签']!=outcomes['首次披露口径标签']).sum()} 项标签改变。"
                '这不是用新数据重跑原模型，不保证其概率不变。','',
                '表格均为 UTF-8 CSV；证券代码请按文本导入。评分表的 458 行包含四组对同一命题的重复评分，不能视为 458 个独立样本。','']
        for file, label in [('companies','公司与数据区间'),('announcements','公告编号与原文'),('disclosure_audit','新旧报表对照'),
                            ('outcomes','两种口径的结果'),('history','三组历史判断原文'),('scores','逐项评分'),('sensitivity','更新权重试验')]:
            out.append(f"- [{label}](明细/{file}.csv) · {len(frames[file+'.csv'])} 行")
        out += ['', '## 7. 正式图表',''] + [f'- [{title}](fig_{key}.png)' for key,title in FIGURES.items()]
        out += ['', '面向 2027 年的前瞻任务另行登记，不含在以上任何样本和分数中。']
    return '\n'.join(out)+'\n'


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('runs',nargs='+')
    names=parser.parse_args().runs
    if names==['pro-static','pro-stateless','pro-full','sim-adaptive']:
        from refresh_results import refresh
        refresh()
        return
    if len(names)!=len(set(names)):
        parser.error('批次不可重复')
    groups=[]; records={}
    for name in names:
        stocks=ev.load_run(name)
        rows,counts=ev.collect(stocks)
        groups.append((name,stocks,rows,counts)); records[name]=rows
    scores=ev.align(groups,False)
    output=C.RUNS/'custom_figures'
    charts.make_charts(scores,records,output)
    (output/'summary_tables.md').write_text(summary(scores,records),encoding='utf8')
    print('自选批次图表与汇总：',output)


if __name__=='__main__':
    main()
