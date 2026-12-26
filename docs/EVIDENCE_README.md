# 公告证据：可离线回查，语义支持另评

| 证据层 | 路径 | 能核验什么 |
|---|---|---|
| 公告原件 | `data/pdf/{ann_id}.pdf` | 公开巨潮 PDF 源文件，直接核对原页 |
| 独立分页档案 | `data/raw/pdf_text/{ann_id}.json` | 由同一 PDF 独立提取的整页文本与页哈希；没有 PDF 时仍可核验文本 |
| 来源索引 | `data/evidence_manifest.json` | 公告链接、披露日（仅日期精度）、PDF SHA-256、页 SHA-256、提取器版本 |
| 运行结果中的引文 | 各 `result.json` | 模型输入与复盘记录；仅凭该字段不能原文自证 |

- **V1 引文**核验为页面内标准化字符串命中，不宣称旧偏移量逐字节精确。**V2 引文**额外校验 PDF 版本、整页文本指纹、原始字符区间及引文指纹。
- `verified` 是原页定位，`mismatch` 是取得源材料但不相符，`unverified` 是缺源、版本不匹配或档案完整性检查失败，`invalid` 是引用结构无效。页缓存标为 `pinned_page_archive`；原始 PDF 在本地标为 `local_pdf`。两者都不评估引文是否支持模型推论。
- 来源索引的哈希锁定下载的版本和包内完整性，不是公告机构的数字签名；披露日取冻结的公告索引，不能据此推断盘中发布时间。

## 用法

```bash
# 核查已有历史日志：把路径指到包含 pro-static/ 等的目录
python verify_evidence_bundle.py --runs <legacy-runs> --output evidence_audit.json
# 使用包内现存的 PDF 更新离线索引：不访问网络
python restore_evidence.py --scope all --runs <legacy-runs>
# 仅在确有缺件且可正常联网时，显式恢复巨潮公开原件
python restore_evidence.py --scope cited --runs <legacy-runs> --download
# 独立离线单元测试
python -m unittest test_evidence -v
```

原件另包时，请把解压所得的 `data/pdf/` 目录和代码包中的同名目录合并。下载程序不重抓已存在文件，不跟随跳转，不使用账号，访问受限或限流时会停止。更换 PDF 或换提取器不应覆盖原有固定版本。

`evidence_review/` 提供 20 条历史理由的独立证据支持复核材料，评审结果为空，需组员独立标注。不要用字符串匹配率替代证据支持度或投资判断质量。
