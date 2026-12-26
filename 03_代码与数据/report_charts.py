"""Projectable 16:9 report figures. The comparison tab uses Plotly; this module is offline only."""
from pathlib import Path

import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from matplotlib.colors import LinearSegmentedColormap
from matplotlib.ticker import PercentFormatter, MaxNLocator
from matplotlib.lines import Line2D
import numpy as np

import config as C
from evaluate import stats
from views import COLORS, MODES, pct

INK, MUTED, LINE, TEAL = '#142e44','#526a80','#dce5eb','#08796e'
SOFT, GOLD, PURPLE = '#a6b8c8','#bd5c21','#7552bf'
plt.rcParams.update({'font.sans-serif':['Microsoft YaHei','SimHei','Noto Sans CJK SC','DejaVu Sans'],
    'axes.unicode_minus':False,'text.color':INK,'axes.labelcolor':MUTED,'xtick.color':MUTED,
    'ytick.color':MUTED,'font.size':11,'axes.spines.top':False,'axes.spines.right':False,
    'axes.spines.left':False,'axes.spines.bottom':False,'xtick.major.size':0,'ytick.major.size':0,
    'xtick.major.pad':9,'ytick.major.pad':8,'legend.frameon':False})


def page(tag, title, subtitle, note, *, stamp=None):
    fig = plt.figure(figsize=(12,6.75),dpi=160,facecolor='white')
    fig.text(.052,.92,'ThesisTracker    /    '+tag,color=TEAL,fontsize=11,weight='bold')
    fig.text(.947,.92,stamp or '研究样本   ·   验证截至 '+C.RESOLVE_END,ha='right',color=MUTED,fontsize=10)
    fig.text(.05,.819,title,weight='bold',fontsize=21)
    fig.text(.052,.756,subtitle,color=MUTED,fontsize=11)
    fig.add_artist(Line2D([.052,.948],[.103,.103],color=LINE,lw=1,transform=fig.transFigure))
    fig.text(.052,.045,note,fontsize=9.6,color=MUTED)
    return fig


def axis(fig, rect, grid='y'):
    ax=fig.add_axes(rect)
    ax.set_axisbelow(True)
    ax.grid(axis=grid,color=LINE,linewidth=.85)
    return ax


def finish(fig, folder, name):
    path=Path(folder)/('fig_'+name+'.png')
    fig.savefig(path,metadata={'Software':'ThesisTracker'})
    plt.close(fig)


def bars(ax,x,values,col,fmt='.4f',width=.55):
    patches=ax.bar(x,values,color=col,width=width,zorder=3)
    ax.bar_label(patches,labels=[format(n,fmt) if np.isfinite(n) else '—' for n in values],
                 fontsize=10.5,padding=5,color=INK)
    return patches


def legend(ax, titles, colors, columns=2, **kwargs):
    keys=[Line2D([],[],color=c,lw=6,solid_capstyle='round') for c in colors]
    ax.legend(keys,titles,ncols=columns,fontsize=10,handlelength=1.3,**kwargs)


def shared_rows(scores, records):
    if len({s['dataset'] for s in scores})!=1:
        raise ValueError('数据版本不一致，不能生成同口径图表')
    common=set.intersection(*[{r['key'] for r in records[s['run_name']]} for s in scores])
    if not common:
        raise ValueError('没有可比较的共同命题')
    return [[x for x in records[s['run_name']] if x['key'] in common] for s in scores]


def make_charts(scores, records, folder):
    folder.mkdir(parents=True,exist_ok=True)
    groups=shared_rows(scores,records)
    n=len(groups[0]); nf=sum(x['cat']=='fundamental' for x in groups[0])
    names=[MODES[s['mode']] for s in scores]
    if len(names)!=len(set(names)):
        names=[s['run_name'] for s in scores]
    colors=[COLORS[s['mode']] for s in scores]
    scope=f'共同样本：{n} 个命题，其中财报 {nf} 个、行情 {n-nf} 个。'
    fig=page('预测质量','首次与最终预测的概率误差',scope+'Brier 越低越好。',
             '每个命题等权计一次。静态基线不再更新；自适应模拟使用独立重估的历史概率，不是一次新模型实验。')
    ax=axis(fig,[.105,.20,.835,.49]); x=np.arange(len(names))
    first=[stats(rows,'first')['brier'] for rows in groups]; final=[stats(rows)['brier'] for rows in groups]
    bars(ax,x-.163,first,SOFT,width=.298); bars(ax,x+.163,final,TEAL,width=.298)
    ax.set_xticks(x,names,fontsize=11.5);ax.set_ylim(0,max(first+final)*1.30 or 1)
    ax.yaxis.set_major_locator(MaxNLocator(5));legend(ax,['首次判断','最后一次判断'],[SOFT,TEAL],loc='upper right',borderaxespad=0)
    finish(fig,folder,'brier_compare')

    dyn=[(s,label,c) for s,label,c in zip(scores,names,colors) if s['mode']!='static']
    if dyn:
        ds,labels,cols=zip(*dyn); x=np.arange(len(ds))
        totals={s['final']['n'] for s in ds}
        text=f'每组 {next(iter(totals))} 个命题' if len(totals)==1 else '不同组的任务数不一定相同'
        fig=page('判断更新','判断稳定性与更新方向','动态组全量，'+text+'。翻转指预测概率跨过 50% 分界。',
                 '平均幅度含维持判断的记录。方向正确率只统计变动至少 1 个百分点的更新，分母因组而异，不是最终预测准确率。')
        for i,(key,title,fmt) in enumerate([('flips','翻转次数','d'),('mean_abs_shift','平均概率变动幅度','.4f'),
                                             ('update_dir_acc','更新方向正确率','.1%')]):
            ax=axis(fig,[.055+i*.309,.24,.266,.36]); vals=[s[key] if s[key] is not None else np.nan for s in ds]
            ax.set_title(title,pad=26,fontsize=13.5,weight='bold',loc='left',color=INK)
            bars(ax,x,vals,cols,fmt=fmt,width=.58)
            top=max([v for v in vals if np.isfinite(v)] or [1])
            ax.set_ylim(0,max(1.,top*1.17) if i==2 else (top*1.25 or 1))
            ax.set_xticks(x,labels,fontsize=9.5)
            ax.set_yticks([]);ax.axhline(0,color=LINE,lw=2)
        finish(fig,folder,'stability_tradeoff')

        fig=page('分组分析','按命题最终是否成立，比较概率变动幅度',
                 '动态组全量，'+text+'。对同一命题相邻两次判断取概率差的绝对值，再按最终结果分组求均值。',
                 '分组依据是事后结果，并非公告发布时的利好或利空。两组差异不能直接解释为模型对新闻情绪的反应。')
        ax=axis(fig,[.105,.205,.835,.48]); maximum=0
        for category,col,offset in [(1,TEAL,-.16),(0,GOLD,.16)]:
            vals=[]
            for s in ds:
                shifts=[abs(v) for row in records[s['run_name']] if row['y']==category for v in row['changes']]
                vals.append(np.mean(shifts) if shifts else np.nan)
            bars(ax,x+offset,vals,col,width=.295)
            maximum=max([maximum]+[v for v in vals if np.isfinite(v)])
        ax.set_xticks(x,labels);ax.set_ylim(0,maximum*1.35 or 1)
        legend(ax,['命题成立','命题不成立'],[TEAL,GOLD],loc='upper right',borderaxespad=0)
        finish(fig,folder,'asymmetry')

    fig=page('概率校准','预测概率和实际发生频率是否一致？',scope+'越接近虚线，预测概率与实际频率越接近。',
             '按概率等宽分成 5 箱，区间左闭右开，最后一箱含 100%。每箱至少有 3 条记录才在图中标点；折线只连接有数据的分箱。')
    ax=axis(fig,[.112,.235,.437,.465],grid='both');ax.plot([0,1],[0,1],ls='--',color='#8594a2',lw=1.4)
    bins=np.array([0,.2,.4,.6,.8,1.]);fig.text(.62,.64,'各预测区间的命题数',weight='bold',fontsize=13)
    for j,txt in enumerate(['0–20','20–40','40–60','60–80','80–100']):
        fig.text(.725+j*.051,.565,txt,ha='center',color=MUTED,fontsize=8.7)
    for i,(rows,title,c) in enumerate(zip(groups,names,colors)):
        p=np.array([r['p'] for r in rows]); y=np.array([r['y'] for r in rows]); px=[];py=[]
        ym=.482-.08*i
        fig.text(.59,ym,title,color=c,fontsize=10.5,weight='bold')
        for j,(a,b) in enumerate(zip(bins[:-1],bins[1:])):
            valid=(p>=a)&(p<b if b<1 else p<=1)
            fig.text(.725+j*.051,ym,str(valid.sum()),ha='center',fontsize=11)
            if valid.sum()>=3:
                px.append(p[valid].mean()); py.append(y[valid].mean())
        ax.plot(px,py,color=c,marker=['o','s','D','^'][i%4],ms=6,lw=2,mec='white',mew=.6)
    ax.set_xticks(bins);ax.set_yticks(bins);ax.set_xlim(-.02,1.02);ax.set_ylim(-.025,1.025)
    ax.xaxis.set_major_formatter(PercentFormatter(1,0));ax.yaxis.set_major_formatter(PercentFormatter(1,0))
    ax.set_xlabel('预测概率（箱内平均）',labelpad=7);ax.set_ylabel('实际发生频率',labelpad=5)
    finish(fig,folder,'calibration')

    codes=[code for code in C.UNIVERSE if any(r['code']==code for r in groups[0])]
    fig=page('公司比较','分公司最终 Brier 分数',scope+'每一行使用该公司在所有组都出现的命题。',
             '颜色越深，概率误差越小。每家公司样本有限，分公司结果用于定位差异，不代表可交易的收益或投资排名。')
    ax=fig.add_axes([.25,.143,.695,.493])
    grid=np.array([[stats([r for r in rows if r['code']==code])['brier'] for rows in groups] for code in codes])
    cmap=LinearSegmentedColormap.from_list('scores',['#9dd8cc','#deefec','#f4f7f9'])
    ax.imshow(grid,cmap=cmap,aspect='auto',interpolation='nearest')
    for y0,code in enumerate(codes):
        for j,val in enumerate(grid[y0]):
            ax.text(j,y0,f'{val:.4f}',ha='center',va='center',fontsize=11.2,weight='bold' if val==grid[y0].min() else 'normal')
        ax.text(-.57,y0, C.UNIVERSE[code]['name']+'    '+code,ha='right',va='center',fontsize=10.8)
    ax.set_yticks([]);ax.set_xticks(range(len(names)),names);ax.xaxis.tick_top()
    for v in np.arange(.5,len(codes)-.5,1): ax.axhline(v,lw=2,color='white')
    for v in np.arange(.5,len(names)-.5,1): ax.axvline(v,lw=2,color='white')
    finish(fig,folder,'per_stock')


def sweep_chart(frame, folder):
    n=frame['任务数'].iloc[0]
    fig=page('离线试验','给新判断多大权重，误差和翻转会怎样变化？',
             f'用同一组独立重估概率回放 {n} 个命题。前五组固定权重，最右一组按材料类型设置权重。',
             '首次判断均直接采用独立概率。80/60 表示正式财报权重 80%、其他披露权重 60%。同一样本内的敏感性分析，未作样本外选优。')
    x=np.arange(len(frame));colors=[SOFT,SOFT,SOFT,SOFT,TEAL,PURPLE]
    for i,(key,title,fmt) in enumerate([('最终Brier','最终 Brier（越低越好）','.4f'),('翻转次数','翻转次数（越少越稳）','d')]):
        ax=axis(fig,[.055+i*.47,.215,.415,.397]);ax.set_yticks([])
        values=frame[key].to_list();bars(ax,x,values,colors,fmt=fmt,width=.68)
        ax.set_title(title,pad=22,fontsize=13.5,weight='bold',loc='left',color=INK)
        ax.set_ylim(0,max(values)*1.17);ax.set_xticks(x,['0%','25%','50%','75%','100%','80/60'],fontsize=10)
        ax.axvline(4.5,color=LINE,ls='--');ax.axhline(0,color=LINE,lw=2)
    finish(fig,folder,'weight_sensitivity')


def replay_chart(batches, labels, folder):
    from experiment_data import CASE, ORIGINAL
    code=CASE[:6]; outcome=labels[code][CASE]
    seqs={name:[h for h in batches[name][code]['history'] if h['task_id']==CASE] for name in ORIGINAL}
    days=sorted({h['as_of'] for seq in seqs.values() for h in seq}); last=seqs['pro-full'][-1]
    fig=page('案例回放','寒武纪：前三季度累计营收同比能否超过 80%？',
             '按披露节点展示命题成立的预测概率。右侧是后来实际公布的指标，不能作为当时预测的输入。',
             '核查：半年累计同比 108.13%，二季度单季同比 75.83%。单季并未超过 80%，不能把模型原文中的比较错误当作支持证据。')
    ax=axis(fig,[.106,.225,.535,.39]); x=np.arange(len(days));colors=[];titles=[]
    for name,seq in seqs.items():
        mode=batches[name][code]['mode']; col=COLORS[mode];colors.append(col);titles.append(MODES[mode])
        xx=[days.index(h['as_of']) for h in seq];yy=[h['prob'] for h in seq]
        if mode=='static':
            ax.plot([0,len(days)-1],[yy[0]]*2,ls='--',lw=2.0,color=col)
        ax.plot(xx,yy,marker='o',lw=2.8,ms=8,mec='white',mew=1.3,color=col)
        ax.text(len(days)-.83,yy[-1],pct(yy[-1]),color=col,va='center',weight='bold',fontsize=12)
    ax.set_xlim(-.1,len(days)-.12);ax.set_xticks(x,[d[5:].replace('-','/') for d in days],fontsize=10)
    ax.set_yticks([.2,.4,.6,.8]);ax.set_ylim(.15,.91);ax.yaxis.set_major_formatter(PercentFormatter(1,0))
    legend(ax,titles,colors,columns=3,loc='lower left',bbox_to_anchor=(0,1.025),borderaxespad=0)
    ax.text(len(days)-2,seqs['pro-full'][-2]['prob']-.075,pct(last['prev_prob']),ha='center',color=TEAL,weight='bold')
    right=fig.add_axes([.689,.185,.259,.50]);right.set_facecolor('#ecf6f3');right.set_xticks([]);right.set_yticks([])
    for x0,y0,text,sz,col in [(.085,.85,outcome['resolve_date']+'   /   三季报验证',10,TEAL),
        (.085,.60,f"{outcome['actual']:.2f}%",26,INK),(.085,.455,'实际累计营收同比增速',10,MUTED),
        (.085,.272,'命题成立，记忆组预测正确',11,TEAL),(.085,.115,'来源：三季报第 8–10 页',9,MUTED)]:
        right.text(x0,y0,text,fontsize=sz,color=col,weight='bold' if sz>=11 else 'normal',transform=right.transAxes)
    finish(fig,folder,'case_replay')


def prospective_chart(tasks, folder):
    import forward as f
    rows={(r['code'],r['period']):r for r in tasks if r['metric']=='revenue_yoy'}
    periods=list(f.PERIODS)[:-1];codes=list(C.UNIVERSE)
    fig=page('前瞻登记','2027 年跟踪：累计营收同比能否超过门槛？',
             '每行沿用该公司的固定门槛。数值为命题成立的初始概率，不是营收增速或股价涨幅。',
             '按最近四期与同报告期最近两次的并集统计，远期估计向 50% 收缩。未校准的频率基线，不纳入历史实验或投资排名。',
             stamp='前瞻样本   ·   登记于 '+f.ISSUED)
    ax=fig.add_axes([.277,.146,.67,.49]);grid=np.array([[rows[c,p]['p'] for p in periods] for c in codes])
    colors=LinearSegmentedColormap.from_list('p',['#f5c9ad','#f6f8fb','#7accbe'])
    ax.imshow(grid,vmin=.1,vmax=.9,cmap=colors,interpolation='nearest',aspect='auto')
    ax.set_yticks([]);ax.xaxis.tick_top();ax.set_xticks(range(len(periods)),['2026 年报','2027 一季报','2027 半年报','2027 前三季度','2027 年报'],fontsize=10.5)
    for i,c in enumerate(codes):
        ax.text(-2.17,i,C.UNIVERSE[c]['name'],ha='left',va='center',fontsize=11.5)
        ax.text(-.67,i,f"> {rows[c,periods[0]]['threshold']:g}%",ha='right',va='center',color=MUTED)
        for j,p in enumerate(grid[i]):ax.text(j,i,pct(p),fontsize=11.5,weight='bold',ha='center',va='center')
    for i in np.arange(.5,len(codes)-.5,1):ax.axhline(i,color='white',lw=2)
    for j in np.arange(.5,len(periods)-.5,1):ax.axvline(j,color='white',lw=2)
    fig.text(.053,.658,'公司',color=MUTED,fontsize=10.5);fig.text(.254,.658,'同比门槛',ha='right',color=MUTED,fontsize=10.5)
    finish(fig,folder,'forward_2027')
