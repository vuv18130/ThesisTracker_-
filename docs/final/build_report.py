"""Render research report HTML using the frozen analysis JSON (no API)."""
from pathlib import Path
import html,json
ROOT=Path(__file__).resolve().parents[2]
D=json.loads((ROOT/'evaluation/research_insights.json').read_text())
H=D['cohorts']['历史全量']; V=D['cohorts']['V4受控试跑']
A={'static':'静态预测','stateless':'独立重估','full':'完整记忆','gated':'证据门控','adaptive':'权重策略'}
N={'002230':'科大讯飞','002371':'北方华创','300308':'中际旭创','601138':'工业富联','688008':'澜起科技','688041':'海光信息','688256':'寒武纪','688981':'中芯国际'}
def table(headers,rows):
    return '<table><thead><tr>'+''.join(f'<th>{x}</th>' for x in headers)+'</tr></thead><tbody>'+''.join('<tr>'+''.join(f'<td>{x}</td>' for x in r)+'</tr>' for r in rows)+'</tbody></table>'
def score_rows(group):
    return [[A[a],m['n'],f"{m['brier']:.4f}",f"{m['accuracy']:.1%}"] for a,m in group['scores'].items() if m]
def bar(group,maxv=.30):
    return ''.join(f'<div class="barrow"><span>{A[a]}</span><div class="track"><i style="width:{m["brier"]/maxv*100:.2f}%;background:{"#007e78" if a=="stateless" else "#718295"}"></i></div><b>{m["brier"]:.4f}</b></div>' for a,m in group['scores'].items() if m)
def page(num,kicker,title,body):
    return f'<section class="page"><header><span>ThesisTracker</span><span>生成式人工智能及编程实践 · 2026 秋季</span></header><div class="kicker">{kicker}</div><h1>{title}</h1>{body}<footer><span>课程研究报告　|　冻结实验数据 2026-12-26</span><span>{num:02d} / 06</span></footer></section>'
p=[]
p.append(page(1,'01　研究问题与主要发现','证据可核查的持续投研智能体',
'''<p class="deck">ThesisTracker：从一次性判断转向可证伪、可追踪、可结算的研究假说</p>
<div class="big"><div><b>8</b><span>研究公司</span></div><div><b>126</b><span>历史预测任务</span></div><div><b>100</b><span>原始公告 PDF</span></div></div>
<h2>摘要</h2><p>金融研究的困难不只是从公告中找到信息，而是随着公开披露持续修正判断，并在结果公布后追溯预测质量。本项目构建基于大语言模型的本地投研工作台，将公告证据关联到结构化、可检验的财务与市场假说，记录概率、理由、时点与最终结算。</p>
<p>以8家AI产业链公司为样本，历史档案包含三种真实模型策略与两种复用独立重估提案的离线策略。80个共同任务上，独立重估 Brier 为0.1115，较静态0.2682降低58.4%；财务72项任务提前30日评分为0.1279。进一步的寒武纪受控真实试跑在共享初始状态下得到约25%的相对误差下降。完整记忆降低历史概率方向翻转，但未取得最低总体误差；市场发行时预测的优势有限。</p>
<div class="callout"><strong>核心贡献</strong><p>将投研过程组织为可复查的概率预测账本，并通过已有真实数据发现：持续更新有效，记忆的稳定价值与预测准确性并不等价，财务推断比短期市场方向判断更适合当前证据输入。</p></div>
<h2>项目定位</h2><p>以课程 P2 金融投研智能体为应用主体，结合 R1 垂直领域评测与 R3 长期记忆分析。研究对象是模型的判断更新质量，而不是交易收益或投资建议。</p>
<p class="small">关键词：生成式人工智能、财务公告、时点约束、概率预测、智能体记忆、Brier Score。</p>'''))
p.append(page(2,'02　系统与数据','从公告证据到预测结算',
'''<div class="chain"><div>冻结公告<br><small>原件 / 页码 / 披露日</small></div><em>→</em><div>模型推理<br><small>假说 / 概率 / 理由</small></div><em>→</em><div>判断账本<br><small>更新 / 引用 / 版本</small></div><em>→</em><div>结算评测<br><small>财报 / 行情 / Brier</small></div></div>
<h2>数据与任务</h2><p>纳入寒武纪、海光信息、中芯国际、北方华创、澜起科技、中际旭创、工业富联、科大讯飞。冻结100份公告原件，64期首发财报中核验320项字段。历史研究包含72项财务任务（营收同比、毛利率、净利润同比各24项）及54项市场任务。静态策略不能预测尚未发行的后续市场任务，因此五组共同样本为80项，动态四组全量为126项。</p>
<h2>五种策略</h2>''' +table(['策略','过程与来源'],[
['Static','一次性生成初始判断，后续不更新。'],['Stateless','新事件到来时独立重估，不引入之前的模型推理。'],['Full','结合已有观点与历史推理，结合新证据更新。'],['Gated','复用 Stateless 提案，以披露冲击决定是否释放或混合概率。'],['Adaptive / 权重','历史固定权重模拟；V4为正式披露自适应权重，均复用提案。']])+'''
<h2>评价指标与协议</h2><p>Brier = (1/N) Σ(pᵢ − yᵢ)²，其中 p 为预测概率，y 为二元结算结果，越低越好；恒定0.5概率得分0.25。准确率以 p≥0.5 作为正类判断。翻转统计是相邻概率跨越0.5阈值的次数，更新方向正确率仅在非零更新中计算。</p>
<p>历史档案忠实保留其原始任务、提示和时间口径，不与V4修订后的数据混算。受控试跑固定模型、初始判断、任务、温度0.1、seed 42，分离模型生成和离线后处理；市场任务只按发行时评分。两个批次均按各自结算定义保留原始结果。</p>
<p class="small">来源：data/manifest_v2.json；evaluation/legacy_v4_combined；evaluation/v4-bailian-pilot01-r01；agent.py；memory_policy.py。</p>'''))
p.append(page(3,'03　全量实验','持续更新降低样本内概率误差',
'''<h2>历史80项共同任务</h2><p>独立重估在Brier上优于其余策略，误差下降58.4%；准确率86.25%，对照静态52.5%，正类比例55%。</p>'''+bar(H['groups']['共同任务'])+table(['策略','N','Brier','准确率'],score_rows(H['groups']['共同任务']))+'''
<h2>8家公司均改善静态预测</h2>'''+table(['公司','静态','独立重估','完整记忆'],[[N[k],*(f"{g['scores'][a]['brier']:.4f}" for a in ('static','stateless','full'))] for k,g in H['companies'].items()])+'''
<p>公司级共同任务每家10项；5家公司独立重估优于完整记忆，3家完整记忆更优。这里比较的是描述性历史结果；静态初始判断的平均提前期197.4日，动态最终预测52.7日，改善包含新信息到达的价值，不能单独归因于架构。</p>
<p class="small">来源：evaluation/legacy_v4_combined/scores.csv，analyze_frozen.py；各任务概率及标签独立复算。</p>'''))
p.append(page(4,'04　结果的适用范围','财务任务的更新价值更突出',
'''<h2>不同财务命题：24项 / 指标</h2>'''+table(['命题','静态 Brier','独立重估','完整记忆'],[[{'REV':'营收增速','GM':'毛利率','NP':'净利润增速'}[k],*(f"{g['scores'][a]['brier']:.4f}" for a in ('static','stateless','full'))] for k,g in H['financial_metrics'].items()])+'''
<p>三类财务目标均改善；营收增速最容易建模，利润增速相对困难。财务全量72项上，独立重估Brier 0.0996、准确率88.89%，静态Brier 0.2690。提前30天时独立重估仍达到0.1279，较静态降低52.5%。</p>
<h2>提前期（财务72项）</h2>'''+table(['评分时点','静态','独立重估','完整记忆'],[[{'first':'首次','lead90':'≥90日','lead60':'≥60日','lead30':'≥30日','lead20':'≥20日','lead7':'≥7日','final':'最终'}[h],*(f"{g['scores'][a]['brier']:.4f}" for a in ('static','stateless','full'))] for h,g in H['lead'].items()])+'''
<h2>市场发行时：较弱的可预测性</h2>'''+table(['历史动态54项','Brier','准确率'],[[A[a],f"{m['brier']:.4f}",f"{m['accuracy']:.1%}"] for a,m in H['groups']['市场发行时']['scores'].items()])+'''
<p>历史市场发行时独立重估Brier 0.2434，接近0.25中性值，准确率53.7%，低于该样本正类比例63.0%。因此系统的优势宜聚焦基本面研究，不宣称能稳定预测短期股价；历史市场最终预测包含窗口内新信息，不用作本结论。</p>
<p class="small">来源：同一冻结历史scores.csv，财务按末端指标分组、市场按issued时点，而非旧市场最终概率。</p>'''))
p.append(page(5,'05　机制与案例','记忆稳定性不等于预测质量',
'''<h2>历史动态任务更新过程</h2>'''+table(['策略','非零/机会','翻转','方向正确率','最终Brier'],[[A[a],f"{v['n_nonzero']}/{v['n_updates']}",v['flips'],f"{v['direction_accuracy']:.1%}",f"{H['groups']['动态全量']['scores'][a]['brier']:.4f}"] for a,v in H['updates'].items() if a!='static'])+'''
<p>完整记忆将方向翻转从75降至28，非零更新的正确率由69.6%升至81.0%，但动态全量Brier由0.1513升至0.1701。说明更少、更谨慎的更新可提高稳定性，但并不保证有效吸收信息。权重与门控是相同提案的后处理，不是额外独立模型。</p>
<h2>V4寒武纪受控真实试跑 · 10项共同任务</h2>'''+bar(V['groups']['共同任务'])+'''
<p>五臂共享相同10项初始预测。四个动态策略覆盖16项结算任务；一次请求失败后重试完成。真实模型13次成功调用，总计219,407 Token；后处理没有新增调用。</p>
<div class="pair"><div><h3>成功：财务营收假说</h3><b class="case">58% → 90%</b><p>2026H1营收增速高于80%。一季报公布后模型反推Q2需约23亿元，提升概率；实际同比108.13%，假说成立。</p></div><div><h3>失败：财务毛利率假说</h3><b class="case">28% → 15%</b><p>2026前三季毛利率高于56%。模型依据H1毛利率与历史区间下调概率；实际56.527%，假说成立，预测更新方向错误。</p></div></div>
<p class="small">来源：V4寒武纪 stateless/result.json 及 settlements.json；历史更新数据 updates.csv；原始引用可定位，不代表模型语义一定正确。</p>'''))
p.append(page(6,'06　产品、复现与结论','以可复查研究工作流完成闭环',
'''<h2>工作台的实际功能</h2>'''+table(['模块','价值'],[['研究首页 / 预测任务','按标的组织公开公告及独立统计前瞻登记。'],['观点回放 / 投研对话','回看历史判断与引用，支持日期切换、情景和原文。'],['研究成果（本次新增）','按档案选择比较，展示公司、财务指标、提前期、稳定性、校准和典型案例；可下载统计JSON。'],['受控研究 / 证据跟踪','保留正式五组实验设置与独立的证据驱动前瞻账本。']])+'''
<h2>复现方法</h2><p>解压项目后运行 <code>python analyze_frozen.py</code>，该脚本仅使用既有冻结评分CSV，核对概率、标签、Brier、样本键和汇总指标，生成 <code>evaluation/research_insights.json</code>；不连接任何模型服务。工作台可运行 <code>python 03_代码与数据/start_dashboard.py</code>，已完成的研究结果不依赖 API。若需课堂离线演示可打开研究成果HTML。</p>
<p>V4合并阶段保留141项自动测试通过记录；用户已在Windows成功启动工作台并提交真实模型试跑记录。本版新增分析脚本复算两个档案，未再运行付费实验；新界面依赖已安装的Streamlit。</p>
<h2>结论</h2><p>本项目完成了从提取证据、结构化假说、持续更新到结算评测的闭环。现有历史数据和受控试跑一致支持动态更新的价值；对样本中的财务预测，应优先采用独立重估作为评测基准，完整记忆与门控保留为可切换的研究方案；市场预测仅作为辅助研究，不作为已证实的短线信号。</p>
<p>历史三臂初始状态和提示不同；V4受控试跑仅一公司，未开展训练数据匿名化验证或独立语义盲评。真实前瞻登记与回放预测不等同，未结算任务不计入实证。上述范围不会影响本项目已经完成的产品闭环和已有结果的描述性价值。</p>
<div class="callout"><strong>收束方案</strong><p>冻结预测引擎及数据协议，以现有数据、代码和研究成果作为课程交付。报告与展示聚焦可验证价值，继续扩大实验不属于本次课程完成条件。</p></div>
<p class="small">参考：课程《大作业选题指南-v7》（P2、R1、R3）；《期末大作业汇报指南与评分规则》；项目自身冻结数据、原公告及代码。未经额外核验的参考文献不列为直接证据。</p>'''))
css="""@page {size:A4;margin:0} *{box-sizing:border-box} body{margin:0;background:#eef2f4;color:#182b38;font-family:'Noto Sans CJK SC',sans-serif;font-size:10.3pt;line-height:1.59} .page{width:210mm;height:297mm;padding:15mm 17mm 16mm;background:white;position:relative;page-break-after:always;overflow:hidden} .page:last-child{page-break-after:auto} header{display:flex;justify-content:space-between;font-size:9pt;border-bottom:1px solid #c8d8de;padding-bottom:3mm;color:#4b6270} header span:first-child{font-size:11pt;font-weight:700;color:#007e78} .kicker{font-size:10pt;font-weight:700;color:#007e78;margin-top:6mm} h1{font-size:23pt;line-height:1.25;margin:2mm 0 4mm;color:#173b4a} h2{font-size:13pt;line-height:1.3;margin:4mm 0 2mm;color:#173b4a} h3{font-size:11pt;margin:0 0 2mm} p{margin:1.6mm 0 2.9mm} .deck{font-size:12pt;color:#4b6270} .big{display:flex;gap:11mm;background:#e9f4f2;padding:5mm;margin:5mm 0 6mm}.big>div{flex:1}.big b{display:block;color:#007e78;font-size:29pt;line-height:1.2}.big span{font-size:10pt}.callout{border-left:3px solid #007e78;background:#edf5f4;padding:3mm 4mm;margin:4mm 0}.callout p{margin:1mm 0 0} table{border-collapse:collapse;width:100%;font-size:9.4pt;line-height:1.45;margin:2mm 0 3mm} th{background:#e3edf0;text-align:left;color:#1c3d4b;font-weight:700} th,td{padding:1.7mm 2mm;border-bottom:1px solid #d8e2e5} td:nth-child(n+2){font-variant-numeric:tabular-nums} .small{font-size:8.5pt;color:#586d78;line-height:1.45} .chain{display:flex;justify-content:space-between;align-items:center;margin:6mm 0 5mm}.chain>div{border:1px solid #bad0d2;padding:3mm;flex:1;text-align:center;font-weight:700;line-height:1.35;color:#007e78}.chain small{font-size:8pt;font-weight:400;color:#536875}.chain em{padding:1mm;color:#007e78;font-style:normal}.barrow{display:flex;gap:3mm;align-items:center;margin:1.8mm 0;font-size:10pt}.barrow span{width:28mm}.track{flex:1;height:4.8mm;background:#edf1f3}.track i{display:block;height:100%}.barrow b{width:17mm;text-align:right;font-variant-numeric:tabular-nums}.pair{display:flex;gap:4mm;margin-top:3mm}.pair>div{width:50%;padding:3mm;background:#edf4f5}.case{font-size:18pt;color:#007e78}.pair p{margin:1mm 0;font-size:9.5pt} code{font-size:9pt;overflow-wrap:anywhere} footer{position:absolute;bottom:9mm;left:17mm;right:17mm;display:flex;justify-content:space-between;border-top:1px solid #c8d8de;padding-top:2.5mm;color:#5b707d;font-size:8pt} @media screen{.page{height:auto;min-height:297mm;overflow:visible;margin:10px auto;padding-bottom:18mm;max-width:100%}footer{position:relative;bottom:auto;left:auto;right:auto;margin-top:12mm}} @media print{body{background:white;-webkit-print-color-adjust:exact;print-color-adjust:exact}}"""
out=ROOT/'docs/final/ThesisTracker_课程研究报告.html'
out.write_text('<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>ThesisTracker 课程研究报告</title><style>'+css+'</style><body>'+''.join(p)+'</body></html>',encoding='utf-8')
print(out)
