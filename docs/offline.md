# 内网部署

已验证的离线环境为 Ubuntu 22.04 x86_64、CPython 3.10 和 JDK 11，依赖包可能含在该系统构建的本地扩展。准备机联网下载，内网机只读取搬运文件。

## 推荐：获取已发布的完整离线包

```bash
python -m pip install -e '.[download]'
python scripts/fetch_offline_kit.py --asset-root /data/agentic-rl-assets --parts /data/transfer
```

此命令恢复并校验三套主要资源、Python/JDK、三个依赖包，以及已登记的 WebShop 特征/旧检查点。需要代理时加 `--proxy http://127.0.0.1:2080`；此地址只适用于代理运行在当前准备机的情况。

将代码仓库、恢复后的 `agentic-rl-assets` 目录搬到内网即可。原始分片可另外保留。内网无需访问 GitHub、Hugging Face 或 PyPI。

搬运后，在仓库目录重新运行 `python -m workbench sources` 和 `python -m workbench verify --profile all --asset-root /data/agentic-rl-assets`。从仓库外调用已安装的 `arw` 命令时，可设置 `ARW_REPO_ROOT` 指向代码仓库。

```bash
bash scripts/install_linux_offline.sh /data/agentic-rl-assets alfworld
bash scripts/install_linux_offline.sh /data/agentic-rl-assets webshop
bash scripts/install_linux_offline.sh /data/agentic-rl-assets retriever
```

默认环境位于 `$HOME/.cache/agentic-rl-workbench/envs/`，独立 Python/JDK 位于相邻的 `runtime/`。可用 `ARW_ENV_ROOT`、`ARW_RUNTIME_ROOT` 覆盖。安装器从包内离线安装所有固定依赖，并从已搬运源码构建 workbench 包。

## 也可自行从上游打包

```bash
python -m workbench fetch --profile all --asset-root /data/agentic-rl-assets
python -m workbench verify --profile all --asset-root /data/agentic-rl-assets
python -m workbench pack --profile all --asset-root /data/agentic-rl-assets \
  --output /data/transfer --prefix benchmarks-v1
```

将 Git 仓库、分片及对应 manifest 一起搬运，然后离线解包：

```bash
python -m workbench unpack /data/transfer/benchmarks-v1.bundle.json \
  --destination /data/agentic-rl-assets
python -m workbench verify --profile all --asset-root /data/agentic-rl-assets
```

此方式打包已登记的 benchmark 主资源，不自动包含 Python/JDK、环境 wheel 或额外资源包；完整准备优先使用上面的一键入口。打包工具要求资源全部通过 SHA-256 验证；缺失文件和未知哈希都会失败。默认每片 1,900 MiB，保留原始文件，不依赖 Git LFS。

Releases 中的 `payload.*` 是原始字节分片，由 `release-index.json` 描述：

```bash
python scripts/restore_release.py --index /data/transfer/release-index.json \
  --parts /data/transfer --destination /data/agentic-rl-assets
```

`wheelhouse-*.bundle.json`、`webshop-optional-upstream-extras.bundle.json` 则是 tar 分片，用 `python -m workbench unpack` 恢复。依赖包目标目录为 `/data/agentic-rl-assets/offline`，额外资源包目标目录为 `/data/agentic-rl-assets`。一键入口已自动完成这些步骤。

## 运行目录

```bash
python scripts/materialize.py alfworld --asset-root /data/agentic-rl-assets --include-extras
python scripts/materialize.py webshop --asset-root /data/agentic-rl-assets --include-extras
python scripts/materialize.py search-qa --asset-root /data/agentic-rl-assets --assemble-index
```

原始数据位于 `downloads/`，解包/索引/运行副本位于 `runtime/`。`third_party/` 保持固定上游字节。WebShop 运行副本的默认路径会切换为全量商品文件，预览模式需明确指定。

## WebShop 全量索引与交互

```bash
export JAVA_HOME="$HOME/.cache/agentic-rl-workbench/runtime/java11"
export PATH="$JAVA_HOME/bin:$PATH"
PY="$HOME/.cache/agentic-rl-workbench/envs/webshop/bin/python"
"$PY" scripts/build_webshop_index.py --asset-root /data/agentic-rl-assets --catalog full
```

该构建器逐个读取完整商品数组，避免一次读入 5.5 GB JSON。其商品过滤和 `id/contents` 与上游索引转换代码一致，已逐项比较真实 1,000 商品样例；不存储搜索时未使用的冗余 `product` 副本。全量 Lucene 索引按此入口在目标机生成。

```python
from workbench.environments import make_webshop
env = make_webshop('/data/agentic-rl-assets')  # 默认 full，使用人工指令
observation = env.reset()
observation, reward, done, info = env.step('search[desk lamp]')
```

ALFWorld 对应 `make_alfworld(asset_root, split='train', batch_size=1)`，可选划分 `train`、`valid_seen`、`valid_unseen`。预览、全量 WebShop 使用不同进程，避免 Python 模块缓存混用。

## Search-QA 检索服务与数据

```bash
PY="$HOME/.cache/agentic-rl-workbench/envs/retriever/bin/python"
export HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1
"$PY" scripts/prepare_search_qa.py --asset-root /data/agentic-rl-assets
"$PY" -m workbench.retrieval_server --asset-root /data/agentic-rl-assets --device cpu
```

Parquet 转换为七个数据集分别保留每个原始划分，使用固定的 Search-R1 提示词与 reward 结构。检索接口为 `POST http://127.0.0.1:8000/retrieve`，请求格式兼容上游。

本仓库默认检索服务使用 CPU/FP32，便于离线运行与调试；正式复现 Search-R1 CUDA/FP16 设置时使用原始 `third_party/search-r1` 脚本并单独冻结 GPU 环境。适配器保留本地模型加载、同一官方索引及原始 EM 评分。

```python
from workbench.search_qa import LocalRetriever, SearchQAEnv
env = SearchQAEnv(LocalRetriever(), max_searches=4)
state = env.reset({'question': 'What is the capital of France?', 'golden_answers': ['Paris']})
state = env.step('<search>capital of France</search>')
state = env.step('<answer>Paris</answer>')
```

## 容量与环境

原始三套主要资源合计约 78 GB，额外还需 Python/JDK、依赖 wheel、解压语料、重组索引和 WebShop Lucene 索引的空间。建议准备至少 **250 GB 可用空间**；若保留下载分片、原始文件和多个搬运包，建议 350 GB 以上。

官方 E5 Flat 索引约 64.6 GB，加载时占用显著内存；完整服务建议在 128 GB 或更多 RAM 的 Linux 服务器上部署。官方 Search-R1 编码器调用 CUDA，需合适的 PyTorch/CUDA 环境。ALFWorld 文字环境和 WebShop 预览可以使用 CPU；全量 WebShop 的上游加载器将整个 JSON 读入内存，需要独立评估主机容量。

固定的 Linux Python 3.10 与 JDK 11 归档记录在 `manifests/runtime-assets.lock.json`：

```bash
bash scripts/prepare_linux_runtime.sh /data/agentic-rl-assets
```

三个依赖版本锁位于 `environments/locks/`；对应 wheel 校验和在 Release 的 bundle 清单中。训练 LLM 权重、GPU 驱动、RL 框架的 GPU 扩展和集群通信栈取决于后续研究选择；当前提供环境侧 CPU 运行包和完整上游训练代码。
