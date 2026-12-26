"""Rebuild the local report without mutating frozen data, runs or manual evaluations."""
import argparse
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import pandas as pd
from PIL import Image

import adaptive
import analyze
import forward
import gallery
import hashlib
import config as C
import evaluate as ev
import experiment_data as exp
import report_charts as charts
import review_sample

REPORT = C.ROOT.parent/'02_实验结果与图表'
FIGURES = C.RUNS/'figures'


def csv_bytes(frame):
    return frame.to_csv(index=False,lineterminator='\r\n').encode('utf-8-sig')


def json_bytes(data):
    return json.dumps(data,ensure_ascii=False,indent=2).encode('utf8')


def guard_review(path, expected):
    if path.is_file() and path.read_text('utf-8-sig') != expected.decode('utf-8-sig').replace('\r\n','\n'):
        raise ValueError(f'发现人工改动，未覆盖。请先另存评审记录并移走该表：{path}')


def publish(files, check=False):
    changed=[p for p,b in files.items() if not p.is_file() or p.read_bytes()!=b]
    if not check:
        staged={}
        try:
            for path in changed:
                path.parent.mkdir(parents=True,exist_ok=True)
                tmp=path.with_suffix('.'+uuid4().hex+'.tmp')
                staged[path]=tmp
                tmp.write_bytes(files[path])
            for path,tmp in staged.items():
                tmp.replace(path)
        finally:
            for tmp in staged.values():
                tmp.unlink(missing_ok=True)
    return changed


def refresh(check=False):
    manifest=C.DATA/'frozen.sha256'
    for line in manifest.read_text('utf8').splitlines():
        digest,name=line.split('  ',1)
        exp.require(hashlib.sha256((C.PDF/Path(name).name if name.startswith("data/pdf/") else C.ROOT/name).read_bytes()).hexdigest()==digest,'冻结文件已改变：'+name)
    seeds=forward.registered()
    exp.require(forward.seeds()==seeds,'登记概率与冻结输入不一致，未覆盖原登记表')
    batches=exp.read_batches()
    scores,records,labels=exp.score(batches)
    frames=exp.audit(batches['pro-full'],labels)
    frames['scores.csv'],frames['history.csv']=exp.details(batches,records,labels)
    sweep=frames['sensitivity.csv']=exp.sensitivity(batches['pro-stateless'],labels)
    exp.require(len(frames['history.csv'])==850 and len(frames['scores.csv'])==458, '判断或评分行数不正确')
    exp.require((frames['outcomes.csv']['历史标签']==frames['outcomes.csv']['首次披露口径标签']).all(), '标签变化，需重审方案')
    sim=batches[exp.SIMULATION]
    files={C.RUNS/exp.SIMULATION/'meta.json': json_bytes(adaptive.metadata(sim))}
    for code,stock in sim.items():
        path=C.RUNS/exp.SIMULATION/code/'result.json'
        if not path.exists() or ev.read(path)!=stock:
            files[path]=json_bytes(stock)
    review=FIGURES/'review_template.csv'
    template=csv_bytes(pd.DataFrame(review_sample.sample(batches['pro-stateless'],batches['pro-full'])))
    guard_review(review,template)
    if not review.exists():
        files[review]=template
    files[C.RUNS/'eval_summary.json']=files[REPORT/'eval_summary.json']=json_bytes(scores)
    shared={'summary_tables.md':analyze.summary(scores,records,sweep,frames).encode('utf8')}
    shared.update({'明细/'+name: csv_bytes(df) for name,df in frames.items()})
    shared['00_图表导览.html']=gallery.html().encode('utf8')
    shared['明细/forward_2027.csv']=csv_bytes(forward.export(seeds))
    shared['明细/recent.csv']=csv_bytes(forward.recent(frames['scores.csv']))
    shared['summary_tables.md']+=('\n**独立前瞻登记**：[2027 初始概率图](fig_forward_2027.png) · [128 个初始命题](明细/forward_2027.csv) · '
                                 '[16 个近期已验证案例](明细/recent.csv) · [打开图册](00_图表导览.html)\n').encode('utf8')
    with TemporaryDirectory(prefix='ThesisTracker_report_') as tmp:
        folder=Path(tmp)
        charts.make_charts(scores,records,folder)
        charts.replay_chart(batches,labels,folder)
        charts.sweep_chart(sweep,folder)
        charts.prospective_chart(seeds,folder)
        for key in (*analyze.FIGURES,'forward_2027'):
            path=folder/f'fig_{key}.png'
            with Image.open(path) as image:
                exp.require(image.format=='PNG' and image.size==(1920,1080), f'画布不正确：{path.name}')
                image.verify()
            shared[path.name]=path.read_bytes()
    for root in (REPORT,FIGURES):
        files.update({root/key:value for key,value in shared.items()})
    changed=publish(files,check)
    if check and changed:
        raise SystemExit('以下文件缺失或与重算结果不一致：\n'+'\n'.join(map(str,changed)))
    print('只读复核通过' if check else f'已同步 {len(changed)} 个文件', '· 7 张历史图 + 1 张前瞻图 · 850 条原判断 · 458 行评分 · 126 项标签一致')
    print('共同样本最终 Brier：', [r['common']['brier'] for r in scores])
    print(REPORT)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check',action='store_true',help='重算并比较，不写入成果目录')
    refresh(parser.parse_args().check)
