"""Merge both teams' V1 archived tapes into one explicitly retrospective evaluator.
Does not request a model, change the original three runs, or score V1 against V3 labels.
"""
from pathlib import Path
import hashlib
import shutil
import json
from evaluate import evaluate_suite, write_outputs

ROOT=Path(__file__).resolve().parent
LEGACY=ROOT/'legacy_v1'
MEMBER=ROOT/'03_代码与数据'/'runs'
ARMS=('pro-static','pro-stateless','pro-full','sim-adaptive','v1-shadow-gated')
read=lambda p: json.loads(p.read_text('utf-8-sig'))
digest=lambda p: hashlib.sha256(p.read_bytes()).hexdigest()


def same_tree(a,b):
    files=lambda p: {f.relative_to(p) for f in p.rglob('*.json')}
    return files(a)==files(b) and all(read(a/p)==read(b/p) for p in files(a))


def prepare():
    for arm in ARMS[:3]:
        a=LEGACY/'runs'/arm; b=MEMBER/arm
        files=sorted(a.glob('*/result.json'))
        if len(files)!=8 or {p.parent.name for p in files}!={p.parent.name for p in b.glob('*/result.json')}:
            raise ValueError(f"Incomplete original archive: {arm}")
        if any(read(p)!=read(b/p.relative_to(a)) for p in files):
            raise ValueError(f"Original model tape mismatch: {arm}")
    source=LEGACY/'runs'/'pro-stateless'
    candidates={'sim-adaptive':MEMBER/'sim-adaptive','v1-shadow-gated':LEGACY/'shadow_runs'/'v1-shadow-gated'}
    for arm,folder in candidates.items():
        paths=sorted(folder.glob('*/result.json'))
        fingerprints=read(folder/'meta.json').get('source_fingerprints',{})
        if len(paths)!=8 or {p.parent.name for p in paths}!={p.parent.name for p in source.glob('*/result.json')}:
            raise ValueError(f"Derived archive incomplete: {arm}")
        for p in paths:
            old_path=source/p.relative_to(folder)
            new=read(p); old=read(old_path)
            if arm=='v1-shadow-gated':
                actual={'forecast_tape_sha256':digest(old_path),'events_sha256':digest(LEGACY/'data'/'events'/(p.parent.name+'.json'))}
                if fingerprints.get(p.parent.name)!=actual:
                    raise ValueError(f"Gate source fingerprint mismatch: {p}")
            if new['tasks']!=old['tasks'] or new.get('usage',{}).get('calls',0):
                raise ValueError(f"Derived tape changed task or contains new calls: {p}")
            base={(h['task_id'],h['as_of'],h['event_id']):h for h in old['history']}
            derived={(h['task_id'],h['as_of'],h['event_id']):h for h in new['history']}
            if len(base)!=len(old['history']) or len(derived)!=len(new['history']) or base.keys()!=derived.keys():
                raise ValueError(f"Derived event or task mismatch: {p}")
            if any(h.get('independent_prob',h.get('blind_prob',h.get('proposal_prob',h.get('raw_prob'))))!=base[key]['prob'] for key,h in derived.items()):
                raise ValueError(f"Derived input probabilities not traceable: {p}")
        target=LEGACY/'runs'/arm
        if target.exists():
            if not same_tree(target,folder):
                raise ValueError(f"Refusing to replace existing derived run: {target}")
        else:
            shutil.copytree(folder,target)
    return True


def main():
    prepare()
    report, byrun, moves, outcomes=evaluate_suite(ARMS,LEGACY,legacy=True)
    out=ROOT/'evaluation'/'legacy_v4_combined'
    if out.exists():
        raise ValueError("Combined evaluation exists; move it before an explicit recomputation.")
    write_outputs(out,report,byrun,moves,outcomes)
    print('24 original stock runs matched; 16 derived stock runs traced to the same independent proposals.')
    for arm in report['runs']:
        print(arm['run_name'], arm['execution_kind'], arm['final']['n'], round(arm['final']['brier'],4))
    return 0


if __name__=='__main__':
    raise SystemExit(main())
