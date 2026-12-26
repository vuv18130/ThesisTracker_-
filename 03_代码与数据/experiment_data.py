"""Read-only reconstruction of the fixed classroom sample. No network or model calls."""
import hashlib
from pathlib import Path

import pandas as pd

import adaptive
import build_pit
import config as C
import evaluate as ev
import events
import resolver
from views import MODES

ORIGINAL = ('pro-static', 'pro-stateless', 'pro-full')
SIMULATION = 'sim-adaptive'
CASE = '688256-F-20260930-REV'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def read_batches():
    batches = {name: ev.load_run(name) for name in ORIGINAL}
    full = batches['pro-full']
    for name, stocks in batches.items():
        require(set(stocks) == set(C.UNIVERSE), f'{name} 公司不完整')
        for code, stock in stocks.items():
            require(stock['mode'] == name.removeprefix('pro-') and not stock.get('dataset')
                    and stock['model'] == full[code]['model'] and not stock['anonymize'], f'{name}/{code} 不是同一口径的历史批次')
            require(stock['tasks'] == full[code]['tasks'], f'{code} 的任务定义不一致')
    batches[SIMULATION] = {code: adaptive.simulate(stock) for code, stock in batches['pro-stateless'].items()}
    return batches


def score(batches):
    # Identical task definitions were checked above. Resolve real outcomes only once per company.
    labels = {code: ev.resolved(stock) for code, stock in batches['pro-full'].items()}
    for code, outcomes in labels.items():
        require(all(r['resolved'] and r['resolve_date'] <= C.RESOLVE_END for r in outcomes.values()),
                f'{code} 有无法验证或超出回放窗口的任务')
    groups, records = [], {}
    for name, stocks in batches.items():
        rows, counts = ev.collect(stocks, settled=labels)
        require(counts.get('verified', 0) > 0 and set(counts) == {'verified'}, f'{name} PDF 回查异常：{counts}')
        expected = 80 if name == 'pro-static' else 126
        require(len(rows) == expected, f'{name} 应有 {expected} 条任务，实际 {len(rows)}')
        groups.append((name, stocks, rows, counts))
        records[name] = rows
    scores = ev.align(groups, False)
    require(all(x['common']['n'] == 80 for x in scores), '四组共同任务数异常')
    return scores, records, labels


def details(batches, records, labels):
    shared = set.intersection(*[{r['key'] for r in rows} for rows in records.values()])
    scored, history = [], []
    for name, stocks in batches.items():
        for code, stock in stocks.items():
            common = {'批次': name, '模式': MODES[stock['mode']], '证券代码': code, '公司': C.UNIVERSE[code]['name']}
            tasks = {t['task_id']: t for t in stock['tasks']}
            sequences = ev.group(stock)
            for row in records[name]:
                if row['code'] != code:
                    continue
                tid = row['task_id']
                task, actual, seq = tasks[tid], labels[code][tid], sequences[tid]
                identity = dict(common, 任务编号=tid, 类别='财报' if row['cat']=='fundamental' else '行情', 命题=task['claim'])
                scored.append(dict(identity, 四组共同=int(row['key'] in shared), 首次判断日=seq[0]['as_of'],
                                   末次判断日=seq[-1]['as_of'], 首次概率=row['first'], 最终概率=row['p'],
                                   验证日=actual['resolve_date'], 实际值=actual['actual'], 单位='%' if row['cat']=='fundamental' else '百分点',
                                   真实标签=row['y'], 最终方向正确=int((row['p']>=.5)==row['y']),
                                   首次Brier=round((row['first']-row['y'])**2,8), 最终Brier=round((row['p']-row['y'])**2,8),
                                   翻转次数=row['flips'], 判断次数=len(seq)))
                if name == SIMULATION:
                    continue
                for h in seq:
                    refs = [stock['cited_evidence'][eid] for eid in h['evidence']]
                    history.append(dict(identity, 判断日=h['as_of'], 事件=h['event_id'], 上次概率=h['prev_prob'],
                                        本次概率=h['prob'], 理由原文=h['reason'], 引用编号=' | '.join(h['evidence']),
                                        公告定位=' | '.join(f"{a['publish_date']} · {a['ann_id']}.pdf 第{a['page']}页" for a in refs)))
    return pd.DataFrame(scored), pd.DataFrame(history)


def sensitivity(stocks, labels):
    # Outcomes are used only for scoring, never by the recursive probability update.
    rows = []
    for hard, soft in [(0,0),(.25,.25),(.5,.5),(.75,.75),(1,1),(.8,.6)]:
        trial = {code: adaptive.simulate(d,hard,soft) for code,d in stocks.items()}
        data, counts = ev.collect(trial, verify=False, settled=labels)
        score = ev.summarize('trial',trial,data,counts)
        rows.append(dict(更新规则='固定权重' if hard==soft else '按材料分配', 正式财报权重=hard, 其他披露权重=soft,
                         任务数=score['final']['n'], 最终Brier=score['final']['brier'], 最终准确率=score['final']['acc'],
                         翻转次数=score['flips'], 平均变动幅度=score['mean_abs_shift'], 有效更新=score['n_nonzero_updates'],
                         方向正确数=score['n_correct_updates'], 更新方向正确率=score['update_dir_acc']))
    return pd.DataFrame(rows)


def verify_streams(folder: Path):
    manifest = {filename: digest for digest,filename in (line.split() for line in (folder/'sha256.txt').read_text('utf8').splitlines() if line)}
    for code in C.UNIVERSE:
        path = folder / f'{code}.json'
        require(hashlib.sha256(path.read_bytes()).hexdigest() == manifest.get(path.name), f'事件快照校验不符：{path}')


def reextract():
    """Re-extract from local PDFs. Detect rather than silently replace a changed experimental input."""
    verify_streams(C.event_dir(True))
    verify_streams(C.EVENTS)
    fresh = build_pit.extract(C.event_dir(True))
    published = pd.read_csv(C.DATA/'first_disclosure.csv', dtype={'code':str,'period':str,'ann_id':str})
    pd.testing.assert_frame_equal(fresh, published, check_dtype=False, atol=.000001, rtol=0)
    for code in C.UNIVERSE:
        rebuilt = events.build_stock_stream(code, frozen_only=True, statements=fresh)
        require(rebuilt == ev.read(C.EVENTS/f'{code}.json'), f'{code} 首次披露事件快照与原文件不符，请人工核查')
    return fresh


def audit(stocks, labels):
    fresh = reextract()
    legacy = pd.read_csv(C.DATA/'legacy/fundamentals.csv', dtype={'code':str,'period':str})
    joined = fresh.merge(legacy,on=['code','period'],suffixes=('','_legacy'),validate='one_to_one')
    require(len(joined)==len(legacy)==len(fresh)==64, '首次披露报表与历史报表期数不一致')
    financial = pd.DataFrame({'证券代码':joined.code, '公司':joined.code.map(lambda c:C.UNIVERSE[c]['name']),
        '报告期':joined.period, '首次披露日':joined.announce_date, '原数据日期':joined.announce_date_legacy,
        '披露日期不同':(joined.announce_date!=joined.announce_date_legacy).astype(int),
        '公告编号':joined.ann_id, '合并报表页码':joined.statement_pages})
    for field, label in [('revenue','营收_元'),('net_profit','归母净利_元'),('revenue_yoy','营收同比_pct'),
                         ('net_profit_yoy','归母净利同比_pct'),('gross_margin','毛利率_pct')]:
        financial['首次披露_'+label]=joined[field]
        financial['原数据_'+label]=joined[field+'_legacy']
    companies, docs, outcomes = [], [], []
    for code, meta in C.UNIVERSE.items():
        stock = stocks[code]
        stream = ev.read(C.EVENTS/f'{code}.json')
        points = stream['events']
        all_docs = [('BASE',d) for d in stream['baseline_docs']] + [(e['event_id'],d) for e in points for d in e['docs']]
        for event, doc in all_docs:
            path = C.PDF/(doc['ann_id']+'.pdf')
            require(path.is_file() and path.stat().st_size > 0, f'缺少公告：{path.name}')
            docs.append(dict(证券代码=code, 公司=meta['name'], 事件=event, 披露日=doc['publish_date'],
                             分类=doc['category'], 公告编号=doc['ann_id'], 标题=doc['title'],
                             文件名=path.name, 原文地址=doc['url']))
        price = pd.read_csv(C.RAW/'prices'/f'{code}.csv')
        require(price.date.is_monotonic_increasing and price.date.is_unique and (price.close>0).all(),f'{code} 日线异常')
        latest = price[price.date<=C.RESOLVE_END].iloc[-1]
        companies.append(dict(证券代码=code, 公司=meta['name'], 环节=meta['segment'], 比较基准=stream['benchmark_name'],
                              公告数=len(all_docs), 披露节点数=len(points), 最近披露日=points[-1]['date'],
                              行情起始日=price.date.iloc[0], 行情截止日=latest.date, 收盘价_元=latest.close,
                              历史判断数=len(stock['history']), 任务数=len(labels[code]),
                              最后验证日=max(x['resolve_date'] for x in labels[code].values())))
        rebuilt_tasks = {t['task_id']:t for t in resolver.build_tasks(code)}
        current = resolver.resolve_all_for_stock(code,tasks=list(rebuilt_tasks.values()))
        for task in stock['tasks']:
            tid = task['task_id']
            require(tid in rebuilt_tasks and task == rebuilt_tasks[tid],f'{tid} 两种数据的定义不同，不能并列验证')
            old,new = labels[code][tid],current[tid]
            require(new['resolved'], f'{tid} 新口径未取得结果')
            outcomes.append(dict(证券代码=code,公司=meta['name'],任务编号=tid,命题=task['claim'],指标=task['metric'],
                                 门槛=task['threshold'],验证日=old['resolve_date'],历史实际值=old['actual'],
                                 首次披露口径实际值=new['actual'],历史标签=old['outcome'],首次披露口径标签=new['outcome']))
    require(len(docs)==len({d['公告编号'] for d in docs})==100,'公告清单重复或不完整')
    return {'companies.csv':pd.DataFrame(companies), 'announcements.csv':pd.DataFrame(docs),
            'disclosure_audit.csv':financial,'outcomes.csv':pd.DataFrame(outcomes)}
