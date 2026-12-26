"""Reconstruct the first disclosed consolidated figures for this frozen sample."""
import json, re
import pandas as pd
import config as C
import pdf_store as ps

PERIOD = {'一季报':'0331','半年报':'0630','年报':'1231','三季报':'0930'}
AMOUNT = r'(-?\d{1,3}(?:,\d{3})+(?:\.\d{1,2})?)'


def statement(code, doc):
    pages = ps.load_pages(doc['ann_id'])
    text = '\f'.join(pages)
    scale = 1000 if code in {'601138','688981'} else 1
    def pair(label, start):
        pattern = label + r'[^\d]{0,46}?(?:七、\d{2}\s+)?' + AMOUNT + r'\s+' + AMOUNT
        match = re.compile(pattern).search(text, start)
        if not match:
            raise ValueError((code,doc['title'],label))
        values = [float(n.replace(',','')) * scale for n in match.groups()]
        return *values, match.start(), 1+text.count('\f',0,match.start())
    a,b,i,p = pair('营业总收入',0)
    cost,_,j,q = pair('营业成本',i)
    g,h,k,r = pair(r'归属于母公司(?:股东|所有者)的净利\s*润',j)
    if r-p>3 or a<=0 or not 0<abs(cost)<a:
        raise ValueError((code,doc['title'],p,q,r))
    return dict(code=code,period=re.search(r'20\d\d',doc['title'])[0]+PERIOD[doc['category']],
        revenue=a,revenue_yoy=round(100*(a-b)/abs(b),8),net_profit=g,
        net_profit_yoy=round(100*(g-h)/abs(h),8),gross_margin=round(100*(1-abs(cost)/a),8),
        announce_date=doc['publish_date'],ann_id=doc['ann_id'],statement_pages=f'{p}-{r}',
        revenue_prior=b,net_profit_prior=h,cost=abs(cost))


def extract(source=None):
    """Read original statements without modifying any frozen inputs."""
    source = source or C.EVENTS
    rows=[]
    for code in C.UNIVERSE:
        s=json.loads((source/f'{code}.json').read_text('utf8'))
        docs=s['baseline_docs']+[d for ev in s['events'] for d in ev['docs']]
        first={}
        for d in sorted(docs,key=lambda d:d['publish_date']):
            if d['category'] in PERIOD:
                row=statement(code,d)
                first.setdefault(row['period'],row)
        if len(first)!=8: raise ValueError(f'{code} 期数异常')
        rows.extend(first.values())
    return pd.DataFrame(rows).sort_values(['code','period']).reset_index(drop=True)


def build():
    df=extract()
    ref=pd.read_csv(C.DATA/'legacy/fundamentals.csv',dtype={'code':str,'period':str})
    check=df.merge(ref,on=['code','period'],suffixes=('','_vendor'),validate='one_to_one')
    for k in ('revenue','net_profit','gross_margin','net_profit_yoy','revenue_yoy'):
        diff=check[(check[k]-check[k+'_vendor']).abs()>.06]
        if len(diff):print(diff[['code','period',k,k+'_vendor']].to_string(index=False))
    df.to_csv(C.DATA/'first_disclosure.csv',index=False,encoding='utf-8-sig')
    return df

if __name__=='__main__': build()

