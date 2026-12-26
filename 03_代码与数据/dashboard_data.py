"""File-versioned UI cache. Replay never invokes cross-batch scoring or PDF extraction."""
import os
import streamlit as st
import config as C
import evaluate as ev
import pdf_store as ps
from views import MODES


def stamp(path):
    try:
        s=path.stat()
        return (s.st_mtime_ns,s.st_size)
    except FileNotFoundError:
        return None


def directory_stamp(path,suffix):
    with os.scandir(path) as entries:
        return tuple(sorted((f.name, f.stat().st_mtime_ns, f.stat().st_size) for f in entries if f.name.endswith(suffix)))


@st.cache_data(show_spinner=False,max_entries=128)
def file(path,version):
    return ev.read(path)


def read(path):
    return file(path,stamp(path))


def catalog():
    entries={}; warnings=[]
    preferred=['pro-full','pro-stateless','pro-static','sim-adaptive']
    for path in sorted(C.RUNS.glob('*/meta.json'),key=lambda p:(preferred.index(p.parent.name) if p.parent.name in preferred else 4,p.parent.name)):
        name=path.parent.name
        try:
            m=read(path)
            codes=sorted(p.parent.name for p in path.parent.glob('*/result.json') if p.parent.name in C.UNIVERSE)
            if not codes or (m.get('dataset') and set(codes)!=set(m['codes'])): continue
            if m['mode'] not in MODES:continue
            entries[name]={**m,'codes':codes}
        except (OSError,KeyError,ValueError):warnings.append(name)
    return entries,warnings


def stock(name,code):
    return read(C.RUNS/name/code/'result.json')


def price_stamp():
    return (stamp(C.DATA/'legacy/fundamentals.csv'),stamp(C.DATA/'first_disclosure.csv'),directory_stamp(C.RAW/'prices','.csv'))


@st.cache_data(show_spinner=False,max_entries=96)
def settlement(name,code,version):
    d=stock(name,code)
    ev.group(d)
    return ev.resolved(d)


def outcomes(name,code):
    source = C.event_dir(legacy=not stock(name, code).get('dataset'))
    return settlement(name,code,(stamp(C.RUNS/name/code/'result.json'),price_stamp(),stamp(source/f'{code}.json')))


@st.cache_data(show_spinner=False,max_entries=48)
def report_data(name,version):
    stocks=ev.load_run(name)
    rows,counts=ev.collect(stocks)
    return rows,counts,{k:{field:d.get(field) for field in ['mode','model','anonymize','dataset']} for k,d in stocks.items()}


def reports(names,category,shared):
    version=(price_stamp(), directory_stamp(C.PDF,'.pdf'))
    streams = {}
    data=[]
    for name in names:
        folder=C.RUNS/name
        source = C.event_dir(legacy=not read(folder/'meta.json').get('dataset'))
        if source not in streams:
            streams[source] = directory_stamp(source, '.json')
        run_version=(version,streams[source],stamp(folder/'meta.json'),tuple(sorted((p.parent.name,stamp(p)) for p in folder.glob('*/result.json'))))
        rows,counts,stocks=report_data(name,run_version)
        data.append((name,stocks,[r for r in rows if not category or r['cat']==category],counts))
    return ev.align(data,shared)


def trial_scores(entries, hard, soft):
    from adaptive import simulate
    source = 'pro-stateless'
    if source not in entries:
        raise ValueError('缺少独立重估数据')
    inputs = []
    for name in (source, 'pro-full'):
        if name not in entries or entries[name].get('dataset') != entries[source].get('dataset'):
            continue
        stocks = {code: stock(name, code) for code in entries[name]['codes']}
        settled = {code: outcomes(name, code) for code in stocks}
        rows, counts = ev.collect(stocks, verify=False, settled=settled)
        inputs.append((name, stocks, rows, counts))
        if name == source:
            simulated = {code: simulate(result, hard, soft) for code, result in stocks.items()}
            trial_rows, trial_counts = ev.collect(simulated, verify=False, settled=settled)
    inputs.append(('trial', simulated, trial_rows, trial_counts))
    return ev.align(inputs, common_only=True)


@st.cache_data(show_spinner=False,max_entries=500)
def verify(evidence, version):
    return ps.evidence_status(evidence)


@st.cache_data(show_spinner=False,max_entries=12)
def page_image(aid,number,version):
    import pymupdf as fitz
    with ps.PDF_LOCK, fitz.open(C.PDF/f'{aid}.pdf') as doc:
        return doc[number-1].get_pixmap(matrix=fitz.Matrix(1.5,1.5),alpha=False).tobytes('png')
