"""Pure, date-bounded view logic shared by the replay, review and local Q&A."""
from collections import defaultdict
import re

MODES={'full':'记忆更新','stateless':'独立重估','static':'静态基线','adaptive':'自适应模拟'}
COLORS={'full':'#078477','stateless':'#e18034','static':'#8594ac','adaptive':'#7e60cd'}


def pct(p):
    return f'{p*100:.2f}'.rstrip('0').rstrip('.')+'%'


FILTERS = ['全部观点', '本次变化', '重点变化', '等待结果', '已有结果', '预测正确', '预测错误']


def matches(card, label):
    if label == '全部观点':
        return True
    if label == '本次变化':
        return card['changed'] or card['new']
    if label == '重点变化':
        return card['changed'] and abs(delta(card['h'])) >= .10
    if label == '已有结果':
        return card['hit'] is not None
    if label == '等待结果':
        return card['hit'] is None
    return status(card) == label


def delta(h):
    return round(h['prob']-h['prev_prob'],4) if h['prev_prob'] is not None else 0


def direction(h):
    change=delta(h)
    if h['prev_prob'] is None: return '初始判断'
    if not change: return '维持'
    return ('上调 ' if change>0 else '下调 ')+f'{abs(change)*100:.2f}'.rstrip('0').rstrip('.')+' 个百分点'


def snapshot(result, outcomes, day):
    groups=defaultdict(list)
    tasks={t['task_id']:t for t in result['tasks']}
    for h in result['history']:
        if h['as_of']<=day:
            groups[h['task_id']].append(h)
    cards={}
    for tid,seq in groups.items():
        seq.sort(key=lambda h:h['as_of'])
        r=outcomes.get(tid,{})
        done=r.get('resolved',False) and r['resolve_date']<=day
        h=seq[-1]
        cards[tid]=dict(tid=tid,seq=seq,h=h,mode=result['mode'],task=tasks[tid],claim=tasks[tid]['claim'],category=tasks[tid]['category'],
            outcome=r if done else None,hit=((h['prob']>=.5)==r['outcome']) if done else None,
            changed=h['as_of']==day and bool(delta(h)),new=h['as_of']==day and h['prev_prob'] is None)
    return cards


def status(card):
    if card['hit'] is None:
        return '等待结果公布' if card['category'] == 'fundamental' else '等待行情验证'
    return '预测正确' if card['hit'] else '预测错误'


def review(card):
    if not card['outcome']:
        target = '目标期财报' if card['category'] == 'fundamental' else '满 20 个交易日的行情'
        return f'在所选回放日期，还看不到{target}。可推进时间轴或点击「查看最终结果」核对。'
    r=card['outcome']; y=r['outcome'];seq=card['seq']
    first,last=seq[0]['prob'],seq[-1]['prob']
    diff=round((last-y)**2-(first-y)**2,6)
    unit='%' if card['category']=='fundamental' else ' 个百分点'
    text=f"{r['resolve_date']} 验证 · 实际 {r['actual']:.2f}{unit} · 命题{'成立' if y else '不成立'}，{status(card)}。"
    text+=f" 首次 {pct(first)} → 最终 {pct(last)}，Brier {(first-y)**2:.4f} → {(last-y)**2:.4f}。"
    if len(seq)>1:
        text+=' 更新后误差'+('减小。' if diff<0 else '增大。' if diff>0 else '不变。')
        move=max(seq[1:],key=lambda h:abs(delta(h)))
        if delta(move): text+=f" 最大变动在 {move['as_of']}，{direction(move)}：{move['reason']}"
    return text


def recent_report(stream, cutoff, period=None):
    snapshots = [event for event in stream['events'] if event['date'] <= cutoff]
    rows = max(snapshots, key=lambda item: item['date'])['fundamentals_pit'] if snapshots else stream['baseline_fundamentals']
    visible = [row for row in rows if row['announce_date'] <= cutoff and (not period or row['period'] == period)]
    return max(visible, key=lambda item: item['period'], default=None)


def financial_check(stream, card, cutoff=None, period_filter=None):
    cutoff = cutoff or card['h']['as_of']
    latest = recent_report(stream, cutoff, period_filter)
    if not latest:
        return None
    period = latest['period']
    quarter = int(period[4:6]) // 3
    label = '所查报表' if period_filter else '最近一期首次披露财报'
    details = (f"截至 {cutoff}，{label}为 {period[:4]} 年第 {quarter} 季度末。"
               f"累计营收 {latest['revenue_yi']:.2f} 亿元（同比 {latest['revenue_yoy_pct']:.2f}%），"
               f"累计归母净利润 {latest['net_profit_yi']:.2f} 亿元（同比 {latest['net_profit_yoy_pct']:.2f}%），"
               f"累计毛利率 {latest['gross_margin_pct']:.2f}%。")
    notice = ''
    for metric, label in [('revenue_yoy', '营收'), ('net_profit_yoy', '归母净利润')]:
        single = latest.get('quarter_' + metric + '_pct')
        if single is None:
            continue
        details += f' Q{quarter} 单季{label}同比 {single:.2f}%。'
        if card['task']['metric'] == metric and period[:4] == card['task']['period'][:4]:
            cumulative = latest[metric + '_pct']
            threshold = card['task']['threshold']
            if (single > threshold) != (cumulative > threshold):
                relation = '高于' if single > threshold else '等于' if single == threshold else '低于'
                notice = (f'口径核对 · {period[:4]} 年 Q{quarter} {label}同比：累计 {cumulative:.2f}%，'
                          f'单季 {single:.2f}%（{relation} {threshold:g}%）。任务按目标期累计值验证。')
    details += (f" 来源：{latest['announce_date']} 发布，公告 {latest['source_ann_id']} 第 {latest['source_pages']} 页。"
                '单季数由累计值差分推算。此处单独核对原始报表，不代表当时模型已使用这些数据。')
    return {'notice': notice, 'details': details}


def answer(question,cards,tid,other,bank,check=None):
    q=question.strip(); card=cards[tid]
    if re.search('核对|单季|累计|财报数字|财报数据|财报指标',q):
        return check['details'] if check else '该判断日没有可核对的首次披露报表。'
    if re.search('预测错|误判|失败|错了|哪些错',q):
        misses=[c for c in cards.values() if c['hit'] is False]
        if not misses: return '当前节点没有已验证且预测错误的任务。'
        c=max(misses,key=lambda x:x['outcome']['resolve_date'])
        return f"当前公司有 {len(misses)} 条预测错误。最近一条：{c['claim']}。"+review(c)
    if re.search('最大|影响|波动',q):
        moves=[(c,h) for c in cards.values() for h in c['seq'] if delta(h)]
        if not moves: return '当前还没有概率变动。'
        card,h=max(moves,key=lambda a:abs(delta(a[1])))
    elif re.search('独立|记忆|对比|比较',q):
        if not other: return '当前没有可对齐的其他模式结果。'
        label = MODES[other['mode']]
        return f"同一任务当前为 {pct(card['h']['prob'])}，{label}为 {pct(other['h']['prob'])}。{label}依据：{other['h']['reason']}"
    elif re.search('复盘|结算|正确|实际|结果',q): return review(card)
    elif re.search('为什么|原因|调整|理由|证据|依据|公告|变动|上调|下调|概率|判断',q): h=card['h']
    else: return '这是本地记录查询。可以问「为什么调整」「哪次变动最大」「独立重估是多少」「最近一次误判」或「复盘」。'
    cites='；'.join(f"《{bank[k]['title']}》第 {bank[k]['page']} 页" for k in h['evidence'] if k in bank)
    text = f"{card['claim']} · {h['as_of']} · {direction(h)}，概率 {pct(h['prob'])}。原文：{h['reason']} 来源：{cites}"
    if check and card['tid'] == tid and h == card['h'] and check['notice']:
        text += ' ' + check['notice']
    return text
