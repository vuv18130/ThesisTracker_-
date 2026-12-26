"""Offline, relative-path figure index for projection and printing."""
from analyze import FIGURES


def html():
    chart_list={**FIGURES,'forward_2027':'前瞻登记：八家公司 2027 年营收命题'}
    notes=[
        '80 个共同命题中，独立重估的最终 Brier 最低。动态组后续可以看到更多披露，因此也要比较动态组之间的差异。',
        '126 个命题中，记忆更新比独立重估少翻转 47 次；但有效更新次数也更少。更新方向正确率不等于最终预测准确率。',
        '一条引用可以在原文中找到，推理仍可能出错。二季度单季增速 75.83% 并未超过 80%。',
        '横轴为区间内平均判断，纵轴为实际发生频率。先看右侧样本数，再解释偏离程度。',
        '每行 10 个共同命题，粗体表示该行最低误差。每家公司样本有限，不能据此推断收益。',
        '按最后的实际结果分组，并非对新闻做正负面分类。',
        '0% 表示保留每项任务的首次独立判断；100% 完全采用当次重估。80/60 方案不是新模型。',
        '这是初始登记，不是已验证的预测成绩。新证据、后续更新与实际结果另见本地工作台的「预测任务」。']
    links=''.join(f'<a href="#{key}">{i:02}　{title}</a>' for i,(key,title) in enumerate(chart_list.items(),1))
    sections=''.join(f'<section id="{k}"><a href="fig_{k}.png"><img loading="lazy" alt="{title}" src="fig_{k}.png"></a><footer><b>{i:02}</b><span>{note}</span><a href="#top">目录 ↑</a></footer></section>' for i,((k,title),note) in enumerate(zip(chart_list.items(),notes),1))
    return '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>ThesisTracker · 实验图册与前瞻登记</title>
<style>*{box-sizing:border-box}body{max-width:1220px;margin:auto;padding:3vw;color:#142e44;background:#edf2f5;font:16px/1.75 'Microsoft YaHei',sans-serif}header,section{background:white;border-radius:15px;overflow:hidden;margin-bottom:28px;scroll-margin:1em}header{padding:5%}h1{font-size:clamp(24px,3vw,36px);line-height:1.3;margin:.5em 0}a,b{color:#08796e;text-decoration:none}a:hover{text-decoration:underline}nav{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,400px),1fr));gap:8px 20px;margin-top:22px}img{width:100%;display:block;aspect-ratio:16/9}footer{border-top:1px solid #dbe4e9;padding:18px 5%;display:flex;gap:16px;font-size:14px}footer span{flex:1}small{color:#547080}html{scroll-behavior:smooth}@media print{@page{size:landscape;margin:8mm}body{background:white;padding:0}section,header{break-after:page;break-inside:avoid;margin:0}img{max-height:85vh;object-fit:contain}footer a{display:none}}</style>
<header id="top"><b>ThesisTracker　/　金融投研智能体</b><h1>保留上次判断，能让预测更准吗？</h1><p>在 80 个共同命题上，独立重估的最终 Brier 为 <b>0.1115</b>，记忆更新为 <b>0.1335</b>。记忆组的判断更稳定，但概率误差没有更低。</p><small>01–07　历史实验与离线试验　　08　独立前瞻登记　　点击图片打开原图</small><nav>'''+links+'''</nav></header>'''+sections+'''</html>'''
