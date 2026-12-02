# Agentic RL Workbench

面向内网 Agentic RL 研究的公开工作仓库：**ALFWorld + Search-QA（Search-R1）+ WebShop**。

这里同时保存完整上游源码快照、固定版本的数据/模型清单、离线搬运工具和环境验证脚本。以后自己的算法、数据处理和实验入口也放在这个仓库中。大文件通过本仓库 [Releases](https://github.com/24kchengYe/agentic-rl-workbench/releases) 分发。

> 初次打包与环境验证正在进行。只有校验命令成功，才表示本地资源齐全；下载清单或成功解包本身不代表环境已经运行通过。最新结果见 `docs/verification.md`。

| Benchmark | 固定源码 | 资源范围 |
| --- | --- | --- |
| ALFWorld | `third_party/alfworld` | 官方三份任务归档、PDDL/TextWorld 逻辑、训练与验证划分、额外轨迹、预训练 agent、检测器 |
| Search-QA | `third_party/search-r1` | NQ、TriviaQA、HotpotQA、PopQA、2Wiki、MuSiQue、Bamboogle 的所有可用划分，Wikipedia 2018 语料、E5 模型及官方精确检索索引 |
| WebShop | `third_party/webshop` | 全量商品/属性/人工指令、1,000 商品预览、人工示范、spaCy sm/lg；Lucene 索引在本地构建 |

Search-QA 在本仓库指 Agentic RL 常用的 Search-R1 搜索问答设置。三个源码目录是**完整文件快照**，不是子模块或空壳；原始 README、许可证、训练脚本、测试、配置和附带资源均保留。具体提交和逐文件 SHA-256 见 `manifests/sources.lock.json`。

## 资源获取与检查

```bash
git clone https://github.com/24kchengYe/agentic-rl-workbench.git
cd agentic-rl-workbench
python -m pip install -e '.[download]'
python -m workbench sources
python -m workbench list
python -m workbench fetch --profile all --asset-root /data/agentic-rl-assets
python -m workbench verify --profile all --asset-root /data/agentic-rl-assets
```

`all` 包括全量官方 E5 索引。若只需要逐项准备，可使用 `alfworld-all`、`webshop-all` 或 `search-qa-full`。资源使用固定提交、断点续传及 SHA-256 校验；已有内容冲突时保留文件并报错。

运行环境目标为 **Linux x86_64 + Python 3.10**，Windows 可用于下载、校验和搬运，实际环境建议在 Linux/WSL2 运行。离线安装、启动和硬件说明见 [内网部署](docs/offline.md)。视觉版 ALFWorld、WebShop 图片特征和旧 baseline 检查点的额外资源状态见 [范围清单](docs/coverage.md)。

## 后续代码与数据

- `src/`：自己的 agent、训练器、reward 与集成代码。
- `configs/`：实验配置；数据路径用参数或环境变量指定。
- `scripts/`：下载、准备、评估与导出入口。
- `experiments/`：实验协议和结果索引；大型日志/权重保存在外部目录。
- `data/README.md`：数据登记和共享说明，数据本体默认不入 Git。
- `manifests/`：来源、版本、划分、大小与校验和。

Git 仓库保存可审阅代码与小型公开样例；较大的公开数据/模型用 Releases。内网数据、账号信息、访问令牌和未获授权公开的数据请保存在内网。修改上游集成时，优先在 `src/` 或独立补丁中实现，保留快照可校验。

## 许可证

本项目新增代码采用 MIT。`third_party/`、下载数据、模型、Python 和 JDK 保留各自许可证与署名，根目录 MIT 不改变其条款。详见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。
