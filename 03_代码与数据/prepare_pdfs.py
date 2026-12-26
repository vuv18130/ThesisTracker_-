"""Download public PDFs listed in frozen streams without refreshing datasets."""
import json
import argparse
from concurrent.futures import ThreadPoolExecutor
import requests
import config as C
import time


def prepare(doc):
    aid = doc['ann_id']
    path = C.PDF / f'{aid}.pdf'
    if path.exists() and path.stat().st_size > 1000:
        return True
    url = doc['url'].replace('http://', 'https://')
    if not url.startswith('https://static.cninfo.com.cn/finalpage/'):
        return False
    for i in range(3):
        try:
            time.sleep(.45 + i)
            r = requests.get(url, timeout=35)
            if r.ok and r.content.startswith(b'%PDF') and b'%%EOF' in r.content[-2048:]:
                tmp = path.with_suffix('.part')
                tmp.write_bytes(r.content)
                tmp.replace(path)
                return True
        except requests.RequestException:
            pass
    print('下载失败',aid,flush=True)
    return False


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--codes', nargs='+', default=list(C.UNIVERSE), choices=list(C.UNIVERSE))
    docs = {}
    for code in parser.parse_args().codes:
        stream = json.loads((C.EVENTS / f'{code}.json').read_text('utf8'))
        for d in stream['baseline_docs'] + [d for e in stream['events'] for d in e['docs']]:
            docs[d['ann_id']] = d
    with ThreadPoolExecutor(3) as pool:
        count = sum(pool.map(prepare, docs.values()))
    print('PDF', count, '/', len(docs))
    if count < len(docs):
        raise SystemExit(1)
