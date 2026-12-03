# Agentic RL Workbench

面向内网 Agentic RL 研究的公开工作仓库：**ALFWorld + Search-QA（Search-R1）+ WebShop**。

这里同时保存完整上游源码快照、固定版本的数据/模型清单、离线搬运工具和环境验证脚本。以后自己的算法、数据处理和实验入口也放在这个仓库中。大文件通过本仓库 [Releases](https://github.com/24kchengYe/agentic-rl-workbench/releases) 分发。

三套主要数据及模型已发布，三个环境均已通过**禁止外网访问的 Linux 安装与交互验证**。原始资源、版本锁、校验和及证据均保留，见 [验证范围](docs/verification.md)。

| Benchmark | 固定源码 | 资源范围 |
| --- | --- | --- |
| ALFWorld | `third_party/alfworld` | 官方三份任务归档、PDDL/TextWorld 逻辑、训练与验证划分、额外轨迹、预训练 agent、检测器 |
| Search-QA | `third_party/search-r1` | NQ、TriviaQA、HotpotQA、PopQA、2Wiki、MuSiQue、Bamboogle 的所有可用划分，Wikipedia 2018 语料、E5 模型及官方精确检索索引 |
| WebShop | `third_party/webshop` | 全量商品/属性/人工指令、1,000 商品预览、人工示范、spaCy sm/lg，另附 ResNet 特征与原始 baseline 检查点；Lucene 索引在本地构建 |

Search-QA 在本仓库指 Agentic RL 常用的 Search-R1 搜索问答设置。三个源码目录是**完整文件快照**，不是子模块或空壳；原始 README、许可证、训练脚本、测试、配置和附带资源均保留。具体提交和逐文件 SHA-256 见 `manifests/sources.lock.json`。

## 资源获取与检查

推荐使用[统一离线总包](https://github.com/24kchengYe/agentic-rl-workbench/releases/tag/offline-kit-v1)：44 个分卷由下载器自动写成一个约 **86.55 GB** 的 TAR，包含源码、全部已登记数据/模型、Python/JDK、离线依赖和 WebShop 额外资源。支持断点续传，下载器只使用 Python 标准库。

```bash
curl -fL --retry 5 https://github.com/24kchengYe/agentic-rl-workbench/releases/download/offline-kit-v1/download_kit.py -o download_kit.py
python3 download_kit.py --output agentic-rl-offline-kit.tar
```

Windows PowerShell 使用 `curl.exe` 和 `python`；可通过 `--proxy http://127.0.0.1:2080` 指定本机代理。完整命令、解包和离线准备见[单文件总包说明](docs/single-archive.md)。原来的逐文件资源发布保留作为可追溯来源，也可以继续使用下列入口。

```bash
git clone --config core.autocrlf=false --config core.eol=lf https://github.com/24kchengYe/agentic-rl-workbench.git
cd agentic-rl-workbench
python -m pip install -e '.[download]'
python -m workbench sources
python scripts/fetch_offline_kit.py --asset-root /data/agentic-rl-assets --parts /data/transfer
python -m workbench verify --profile all --asset-root /data/agentic-rl-assets
```

一键准备会从本仓库 Releases 获取主要资源、Python/JDK、三个已测试依赖包和单独登记的 WebShop 额外资源。主要资源约 **78.40 GB**，WebShop 特征/旧检查点约 **7.15 GB**，依赖包约 **0.97 GB**。完整搬运约 87 GB，解包与索引需要额外空间。

也可从上游按固定版本重建：`python -m workbench fetch --profile all --asset-root /data/agentic-rl-assets`。逐项 profile 包括 `alfworld-all`、`webshop-all`、`search-qa-full`；`all` 包括官方完整 E5 索引。资源使用断点续传和 SHA-256 校验；已有内容冲突时保留文件并报错。

离线依赖包已验证目标为 **Ubuntu 22.04 x86_64 + CPython 3.10**。Windows 可下载、校验和搬运，实际环境建议在 Linux/WSL2 运行。离线安装、启动和硬件说明见 [内网部署](docs/offline.md)。视觉资源范围见 [范围清单](docs/coverage.md)。

上游另有 50 条示例浏览日志的 Drive 链接，目前无法匿名获取，已在范围清单中明确登记；全量任务数据、单独的人工示范归档、图像特征和旧 baseline 权重均已收录。

完整原始/视觉资料库采用 [offline-kit-v2](https://github.com/24kchengYe/agentic-rl-workbench/releases/tag/offline-kit-v2) 入口，约 596 GB；收录原始 QA、ALFRED、完整商品图片及补充语料。图片有效 URL 均已逐项处理，404 和原站缺口保留记录。已完成 1,599 个成员及 6,453,887 个图片文件的 SHA-256 回读，下载器自动写成一个可续传 TAR，详见[完整资料库说明](docs/full-library.md)。

常规文字配置与原始资料储备分开使用：当前 `all` profile 和上述 v1 总包对应已验证的文字环境；原始 QA、ALFRED 视觉、完整商品图片及补充语料见[完整资料库说明](docs/full-library.md)。扩充采集与审计进度保存在 [准备记录](experiments/preparation/record.md)。

## 后续代码与数据

- `src/`：自己的 agent、训练器、reward 与集成代码。
- `configs/`：实验配置；数据路径用参数或环境变量指定。
- `scripts/`：下载、准备、评估与导出入口。
- `experiments/`：实验协议和结果索引；大型日志/权重保存在外部目录。
- `data/README.md`：数据登记和共享说明，数据本体默认不入 Git。
- `manifests/`：来源、版本、划分、大小与校验和。

Git 仓库保存可审阅代码与小型公开样例；较大的公开数据/模型用 Releases。后续传输与升级方法见 [持续使用这个项目](docs/contributing.md)。修改上游集成时，优先在 `src/` 或独立补丁中实现，保留快照可校验。

## 许可证

本项目新增代码采用 MIT。`third_party/`、下载数据、模型、Python 和 JDK 保留各自许可证与署名，根目录 MIT 不改变其条款。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
