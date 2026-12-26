"""Bounded, read-only public market requests. No writes to data/raw or the experiment."""
from datetime import date,datetime
from html import unescape
from math import isfinite
import re
import requests
import config as C

HEADERS={'User-Agent':'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130.0 Safari/537.36'}
SOURCES={'quotes':'腾讯行情','daily':'腾讯日线','ann':'东方财富公告','news':'新浪财经个股资讯','fund':'东方财富业绩报表',
         'verify':'本地规则验证'}
REPORT=re.compile(r'20\d{2}年(?:度|半年度|第[一三]季度|[一三]季度)(?:报告|财务报表)(?:全文)?$')
RISK=('立案','处罚','诉讼','减持','亏损','下滑','预减','违约','监管函','风险提示','终止','问询','停牌','更正','调查')
POSITIVE=('增持','回购','中标','预增','扭亏','增长','突破','签约','投产','获批')
MAJOR=('重大','业绩','订单','重组','收购','合同','分红','快报','担保','股份变动','股权激励','并购','复牌','经营情况')


def get(url,**params):
    response=requests.get(url,params=params or None,headers=HEADERS,timeout=(4,9))
    response.raise_for_status()
    return response


def symbol(code):
    if code in C.BENCHMARKS:return code
    if code not in C.UNIVERSE:raise ValueError('未知证券')
    return ('sh' if code.startswith('6') else 'sz')+code


def number(value,positive=False):
    n=float(value)
    if not isfinite(n) or (positive and n<=0):raise ValueError('无有效数值')
    return n


def calendar(day):
    month=day[:7]
    rows=get('https://www.szse.cn/api/report/exchange/onepersistenthour/monthList',month=month).json()['data']
    result={r['jyrq']:str(r['jybz'])=='1' for r in rows if r['jyrq'].startswith(month) and str(r['jybz']) in ('0','1')}
    if day not in result:raise ValueError('交易日历未覆盖当日')
    return result


def quote(code,now):
    raw=get('https://qt.gtimg.cn/q='+symbol(code)).content.decode('gb18030')
    parts=raw.split('~')
    if len(parts)<33 or parts[2]!=code:raise ValueError('报价代码不匹配')
    timestamp=datetime.strptime(parts[30],'%Y%m%d%H%M%S')
    if timestamp.date()>now.date():raise ValueError('报价日期晚于本机')
    return dict(time=timestamp.isoformat(' '),price=number(parts[3],True),change=number(parts[32]))


def daily(code,now):
    sym=symbol(code)
    data=get('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get',param=sym+',day,,,640,qfq').json()['data'][sym]
    rows=data.get('qfqday') or data['day']
    today=now.date().isoformat()
    values={date.fromisoformat(row[0]).isoformat():number(row[2],True) for row in rows
            if row[0]<today or (row[0]==today and now.hour>=15)}
    if len(values)<21:raise ValueError('有效日线不足')
    return dict(sorted(values.items()))


def classify(title,news=False,code=None):
    if news and not (code in title or C.UNIVERSE[code]['name'] in title):return '行业相关',False
    risk=any(k in title for k in RISK); good=any(k in title for k in POSITIVE)
    label='多空混合' if risk and good else '风险词' if risk else '积极词' if good else '中性'
    return label,bool(risk or good or REPORT.search(title) or any(k in title for k in MAJOR))


def announcement(code,now):
    raw=get('https://np-anotice-stock.eastmoney.com/api/security/ann',sr=-1,page_size=50,page_index=1,
            ann_type='A',stock_list=code).json()['data']['list']
    if not raw:raise ValueError('公告列表为空')
    result=[]
    for r in raw:
        if not any(x.get('stock_code')==code for x in r['codes']):continue
        aid=r['art_code'];title=unescape(re.sub('<[^>]*>','',r['title'])).strip()[:250]
        if not re.fullmatch(r'AN\d+',aid) or not title:continue
        # display_time is the first publication timestamp, not the cover date of a PDF.
        stamp=datetime.fromisoformat((r.get('display_time') or r['notice_date'])[:19])
        if stamp>now.replace(tzinfo=None):continue
        label,major=classify(title)
        result.append(dict(id=aid,title=title,time=stamp.isoformat(' '),major=major,label=label,
                 report=bool(REPORT.search(title)),url=f'https://data.eastmoney.com/notices/detail/{code}/{aid}.html'))
    if not result:raise ValueError('未找到该公司可用公告')
    return result


def news(code,now):
    url='https://vip.stock.finance.sina.com.cn/corp/go.php/vCB_AllNewsStock/symbol/'+symbol(code)+'.phtml'
    html=unescape(get(url).content.decode('gb18030','replace'))
    if code not in html[:3500]:raise ValueError('资讯页代码不符')
    pattern=r'''(\d{4}-\d\d-\d\d)\s+(\d\d:\d\d)\s*<a\b[^>]*?href=['"]https?://([\w.-]+\.sina\.com\.cn/[^'"\s<>]+)['"][^>]*>(.*?)</a>'''
    results=[]
    for day,clock,link,text in re.findall(pattern,html,re.I|re.S):
        stamp=datetime.fromisoformat(day+' '+clock)
        if stamp>now.replace(tzinfo=None):continue
        title=re.sub('<[^>]*>','',text).strip()[:250]
        if not title:continue
        label,major=classify(title,True,code)
        results.append(dict(time=stamp.isoformat(' '),id=link,title=title,url='https://'+link,label=label,major=major))
    if not results:raise ValueError('无可解析的新浪资讯')
    return results[:40]


def financials(code,now):
    data=get('https://datacenter-web.eastmoney.com/api/data/v1/get',reportName='RPT_LICO_FN_CPD',columns='ALL',
             pageSize=12,sortColumns='REPORTDATE',sortTypes=-1,filter=f'(SECURITY_CODE="{code}")').json()['result']['data']
    rows=[]
    for row in data:
        if row['SECURITY_CODE']!=code:raise ValueError('财报证券代码不匹配')
        period=date.fromisoformat(row['REPORTDATE'][:10]); announced=date.fromisoformat(row['NOTICE_DATE'][:10])
        if not period<announced<=now.date():continue
        item=dict(period=period.strftime('%Y%m%d'),date=announced.isoformat())
        for key,src in [('revenue_yoy','YSTZ'),('net_profit_yoy','SJLTZ'),('gross_margin','XSMLL'),
                        ('revenue','TOTAL_OPERATE_INCOME'),('net_profit','PARENT_NETPROFIT')]:
            item[key]=number(row[src]) if row.get(src) is not None else None
        if all(item[k] is None for k in ['revenue_yoy','net_profit_yoy','gross_margin']):continue
        rows.append(item)
    if not rows or max(r['period'] for r in rows)<'20260930':raise ValueError('财报源缺少已有报告期')
    return rows


def fetch(job,code,now):
    return {'quotes':quote,'daily':daily,'ann':announcement,'news':news,'fund':financials}[job](code,now)
