# 验证记录

本文件记录工程准备状态，不报告模型性能或 benchmark 得分。

| 检查 | 当前证据 |
| --- | --- |
| 上游源码 | 三份快照共 843 个文件，大小/SHA-256、Git blob 与 14 个可执行位均通过；无缺失与 LFS 指针 |
| 主资源 | 53 个 benchmark 文件和 2 个 Python/JDK 文件，78,396,752,127 字节；92 个原始字节分片全部发布 |
| 大文件整体验证 | WebShop 全量商品、Wiki-18 语料、E5 索引 part_aa/part_ab 均在上传后逐字节回读，分片哈希与原始整文件 SHA-256 全部通过 |
| ALFWorld | 官方 downloader 六项资源已校验；三份任务归档 CRC/解包通过；环境列出 train 3,553、valid_seen 140、valid_unseen 134 个游戏，各完成一次真实 reset/step |
| Search-QA | 七类固定 FlashRAG 数据，14 个 JSONL 划分、352,645 条记录，全部哈希/解析/schema 通过；E5 + FAISS + HTTP + 原始 EM 链路在 3 条诊断语料通过，并核验 Bamboogle 125 条 |
| WebShop | 全量商品/属性/人工指令已校验；1,000 商品预览完成真实 Lucene 搜索、点击和购买。预览有 13 个人工目标；未将预览统计作为全量结果 |
| WebShop 索引构建 | 真实 1,000 商品的流式 id/contents 投影与执行固定上游代码的结果逐项一致；完整索引由提供的脚本在目标机生成 |
| 额外资源 | 两份 ResNet 特征、两份旧 baseline 检查点全部收录，共 7,149,771,170 字节；50 条示例浏览日志原链接无法匿名获取，缺口已登记 |
| 离线安装 | 三个环境使用打包 CPython 3.10/JDK 11，在禁止外网的独立网络命名空间内通过安装、pip check 与真实交互；Search-QA HTTP 测试仅启用本地 loopback |
| 工具测试 | 15 项测试通过，另有真实 GitHub 39.5 MB 传输与 32 MiB 中断后续传 fixture；覆盖 HTTP Range、恢复、损坏、已有文件保护、TAR/PAX 大文件与原始 QA 评分 |
| 统一离线总包 | 86,554,910,720 字节；44 卷发布后完整回读，69 个成员及各卷 SHA-256 全部通过，随后发布下载入口；原始总清单见 `manifests/unified-release.json`，完成证据见 `evidence/preparation/unified-published.json` |

原始 JSON 位于 `evidence/preparation/` 和 `evidence/published-audit/`。公开执行版本、状态及链接位于 `evidence/preparation/actions-runs.json`，完整事实记录见 `experiments/preparation/record.md`。失败尝试保留，修正后的成功运行单独登记。

这些检查验证数据传输和环境基本可运行性；未运行正式全量模型训练或性能评测。ALFWorld 的 Unity/视觉运行、训练 LLM 和目标 GPU/CUDA 栈需按后续实验配置单独准备。


## 完整资料库 v2

[Actions 47107654460](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47107654460) 对 596,434,411,520 字节的最终 TAR 完成逐段、逐成员 SHA-256 回读，并核验 789 个图片 TAR 内的 6,453,887 个图像文件及全部 6,456,155 条来源收据。2,268 个 404 结果记录在包内。全部 1,599 个外层成员守恒，原 v1 的 66 个数据/依赖成员原样保留。原始最终结果为 manifests/full-kit-release-v2.json；控制文件真实匿名下载、标准库校验及审计摘要见 evidence/preparation/full-kit-audit-v2.json。新增视觉/原始资源只证明采集与完整性，不把它们记为已执行的视觉训练或模型评测。
