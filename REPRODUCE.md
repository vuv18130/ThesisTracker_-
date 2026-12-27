# ThesisTracker 复现与在线演示

在线工作台见 [Streamlit](https://ubyrxytownqc9g6jdzfdjj.streamlit.app/)。页面版本和问答缓存可能随部署而变动。复核课程报告时以固定提交的本地档案为准。

## 只看演示、复算分数

在项目根目录运行。第一和第三条只用 Python 3.12 标准库，无需密钥。第二条需 Node.js。analyze_frozen.py 会重建 evaluation/research_insights.json，其余两条只读。

```sh
python check_report.py
node check_demo.cjs
python analyze_frozen.py
```

第一条核对 24 份历史结果及两批评分，期望看到共同任务 80 和 10、翻转 71 和 26、Report checks passed。第二条检查内嵌回放逻辑，期望看到 0.0100 与 0.7225。也可直接打开 ThesisTracker_寒武纪离线证据回放.html。

## 两类测试分开运行

建议使用 Python 3.12 虚拟环境、Node.js 24、PyMuPDF 1.26.6。先按 requirements.txt 安装项目依赖，依赖版本可参考 requirements-verified.txt。测试不调用在线模型。

```sh
python -m unittest discover -s tests -v
python verify_live_demo.py --download
```

1. 第一条为离线回归。默认使用临时构造的基准页测试动态任务逻辑，档案缺失或改动时必须拒绝建题。旧版历史评测优先读 legacy_v1 或 legacy_snapshot，否则使用 02 的三组记录、03 的 legacy 财务数据与事件及行情，在临时目录还原布局。预期 80 项通过，未安装 Node.js 时前端测试可能跳过。
2. 第二条为独立的真实档案核验。仅在缺少原件时从清单中指定的巨潮资讯地址下载 1225007336.pdf，校验 PDF 和 219 页文本指纹，核对第 102、103 页的三项基准，固定在 2026-12-25 23:00 北京时间重建 3 项未预测任务。随后用真实档案运行动态引擎测试，其中模型为模拟调用。13 项与前面的套件重叠，不相加。
3. 不能联网时，将组内同一版本原件放到 data/pdf/1225007336.pdf，运行 python verify_live_demo.py。只有匹配的全文缓存时仅做页验证和引擎回归，不重提取原件。缺少两者或校验失败时命令返回非零。检查原件版本及 PyMuPDF 版本，不要改清单或用模拟数据填充生产环境。完整核验其他公告需要对应的原件或已固定的缓存。

## 在线与本地

- 在“投研问答”选择动态跟踪，确认开启 AI 自由问答。示例问题为“请用两句话说明寒武纪2026年前三季度累计营收同比和销售毛利率，并说明这两个指标各自的含义。”核查数值约 106.76% 和 56.53%，并记录模型标记和取数时间。在线模型可能产生费用，同题措辞可能变化。
- 在“历史回测”核对 80 项共同任务的 0.2682 与 0.1115。该成绩来自冻结档案，与在线答复独立。
- 本地工作台入口为 python 03_代码与数据/start_dashboard.py。新版本动态引擎会在扫描状态中记录 baseline_gaps，后台读取该字段后显示未建题原因。部署时需要同时更新引擎和页面，并重新扫描。未更改在线密钥、模型配置或自动调度设置。
- 不提交 .env、.streamlit/secrets.toml、原件、页缓存、请求日志或实时状态。完整历史模型重跑仍依赖未包含的材料和模型配置。
