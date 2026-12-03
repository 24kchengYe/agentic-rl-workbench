# 完整离线资料库

常规文字 Agentic RL 实验使用既有 `offline-kit-v1`：完整 WebShop 商品/指令、ALFWorld 文字游戏、Search-R1 七类 QA 导出、Wiki-2018/E5 检索资源，以及三个已离线验证的 Linux 环境。

`offline-kit-v2` 在此基础上增加公开原始资料和视觉资源。它用于内网资料储备；训练时只加载对应实验配置需要的数据。新增资源不会自动改变既有 benchmark 的版本、划分或评分方法。

| 扩展 | 内容与用途 |
| --- | --- |
| ALFRED / ALFWorld 视觉 | 原始 full、JSON/特征更新、原始 baseline；AI2-THOR 2.1.0 的 Linux/macOS Unity 构建及 Python 包。用于后续视觉实验 |
| 原始 QA | NQ 原始 HTML/标注字段，TriviaQA 所有公开配置，HotpotQA distractor/fullwiki，PopQA TSV，2Wiki 三个原始版本与超链接语料、Parquet，MuSiQue 官方 ZIP/JSONL，Bamboogle 作者表格及完整源码 |
| 补充语料 | Wiki-2017 抽取语料镜像、独立 XML 存档、HotpotQA 原脚本指定的 GloVe。与 Search-R1 的 Wiki-2018 主检索库分开放置 |
| WebShop 原始图片 | 全量商品中的图库、颜色选项缩略图及嵌入图片 URL。URL 去重不代表内容去重；每个下载和失败结果均有记录 |
| 离线工具 | Linux/macOS/Windows 7-Zip 工具及源码；固定 E5 仓库其他序列化格式与原始数据卡 |

本地大文件约定放 `J:\agentic-rl-workbench-assets`。镜像资源先保存在 GitHub Releases；发布镜像完成不等于 Wolf 已下载全部文件。最终下载器以有界缓冲写单个 TAR，断点日志保留在输出旁边，重复原命令即可续传。

## 解压和准备

解压最终 `agentic-rl-offline-kit-v2.tar` 后，进入 `agentic-rl-offline-kit-v2`，执行：

```bash
python prepare.py
# Ubuntu 22.04 x86_64 上可同时安装三个文字环境：
python prepare.py --install-environments
```

入口从包内 Git bundle 恢复精确源码，解开原样 wheel / WebShop extras 包。新增原始资料位于 `assets/downloads/original-qa/`、`assets/downloads/visual/`，图片包位于 `assets/downloads/webshop/images/archives/`；具体路径以 `metadata/expanded-assets.lock.json` 为准。

ALFRED 的大 7z、原始 QA ZIP、XML 压缩包和图片 TAR 默认保留压缩形式。仅在对应实验需要时解压，避免无谓增加磁盘占用。7-Zip 工具及其许可位于扩展工具目录。旧 Unity 视觉运行还需匹配操作系统和图形依赖；当前已通过的交互测试范围是三个文字环境。

## 图片内容和失败记录

每个图片 TAR 内含原始图片字节、`.image-receipts.jsonl.gz` 和 `.image-summary.json`。收据记录原 URL、规范化 URL 的 SHA-256 键、图像文件路径、字节数、SHA-256、HTTP 状态和重试经过。图像内容无法解码时保留原始响应字节并标记 unusable。永久 HTTP 失败、非图片响应和重试耗尽分别登记。

可以直接使用 Python `tarfile` 读取指定图片，无需在文件系统中展开几百万个文件。若自行展开多个图包，应按每个包分别保存收据，避免同名收据互相覆盖。所有产品与图像内容保留原有第三方权利，仓库 MIT 许可仅适用于 workbench 原创代码。

## 版本和缺口

完整性以固定输入清单及逐项结果核对。`expanded-assets.lock.json` 冻结所有已纳入对象，`webshop-image-acquisition-v2.json` 核对每个有效 URL 的最终状态，`expanded-exclusions-v2.json` 区分权限限制、旧站连接失败、未公开标签及版本差异。

NQ/TriviaQA/HotpotQA 的完整公开镜像保留原字段及各公开配置；它们不是旧站原归档的字节副本。Wiki-2017 XML 存档与 Stanford 文档的 MD5 不同，作为独立版本保留。无法匿名列出的 WebShop 50 条示例浏览日志仍是明确缺口；独立的人类示范 ZIP 已纳入。

研究协议需要在实验中另行冻结。ReAct 使用 134 个 ALFWorld unseen 游戏和 500 条 WebShop 测试指令；Search-R1 用 NQ/HotpotQA 训练，在七类 QA 验证/测试集评测。商品全集是环境的搜索空间，图片资料全集不是需要逐条运行的实验任务。来源：[ReAct](https://arxiv.org/pdf/2210.03629)、[Search-R1](https://arxiv.org/html/2503.09516v5)。

补充语料镜像的原文件名虽然以 `.tsv` 结尾，实测内容是 JSONL，字段包括 `id/url/title/text/charoffset/text_with_links/charoffset_with_links`；保留原名与原字节，读取时使用 JSONL。TriviaQA 数据卡另列四个没有发布文件或行数的旧配置，已单独登记；这不算成丢失下载文件，也不虚构空数据代替。

数据结构核验工具为 `scripts/audit_expanded_parquet.py`（PyArrow 20.0.0）和 `scripts/audit_expanded_qa_zips.py`（ijson 3.3.0），接受 `--output-folder`、可选 `--proxy`。输出保存完整文件/划分分母及 schema；结构检查和整文件 SHA-256 回读各自保留证据。

ALFRED 的 `full_2.1.0.7z` 本身为 116.07 GB，目录头登记 2,144,217 个文件，解压后的声明体积为 262.02 GB；另两份 JSON/特征包解压后分别约 37.42 GB 和 1.40 GB。目录头已解析，内容字节另经整文件回读 SHA-256 验证；不把目录解析冒充全部内容解压测试。

本次固定图片输入为 6,456,155 个有效 URL，成功保存并可解码 6,453,887 个，另 2,268 个为 HTTP 404；没有其余网络重试失败项。原始图片字节约 222.73 GB，含逐链接收据的 789 份图片 TAR 约 228.39 GB。整个资料载荷约 596.39 GB，源码和总包元数据另计。固定清单为 manifests/expanded-assets.lock.json；正式总包下载器以最终回读清单为发布门槛。

workbench CLI 的默认数据目录由 ARW_ASSET_ROOT 指定，显式 --asset-root 参数优先；独立总包下载器用 --output 指定 TAR 文件。Wolf 已将前者配置到 J 盘，最终总包命令也显式使用 J 盘路径。


完整资料库最终归档为 **596,434,411,520 字节（约 596.43 GB）**，
1,599 个成员和全部 6,453,887 个下载图像文件均经发布后 SHA-256 回读。
原采集索引的 Pending 字段是阶段快照，最终完成状态以
[总包清单](https://github.com/24kchengYe/agentic-rl-workbench/releases/download/offline-kit-v2/manifest.json)
和 `evidence/preparation/full-kit-audit-v2.json` 为准。

在 wolf 的 PowerShell 中，下载器已保存到 J 盘，可直接运行：

```powershell
python J:\agentic-rl-workbench-assets\download_full_kit_v2.py --output J:\agentic-rl-workbench-assets\agentic-rl-offline-kit-v2.tar --proxy http://127.0.0.1:2080
```

在其他联网机器上先获取独立下载器（仅需 Python 标准库）：

```bash
curl -fL --retry 5 https://github.com/24kchengYe/agentic-rl-workbench/releases/download/offline-kit-v2/download_kit.py -o download_full_kit_v2.py
python3 download_full_kit_v2.py --output agentic-rl-offline-kit-v2.tar
```

中断后重复同一命令；已有不同文件会被保留。下载完成后可用普通 TAR
工具解压，根目录为 `agentic-rl-offline-kit-v2/`。代码和依赖准备仍由
`python prepare.py` 完成。常规文字实验的 v1 总包继续保留。
