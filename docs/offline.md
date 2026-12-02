# 内网部署

Linux x86_64 是实际运行目标。准备机联网下载，内网机只读取已搬运文件。

```bash
python -m workbench fetch --profile all --asset-root /data/agentic-rl-assets
python -m workbench verify --profile all --asset-root /data/agentic-rl-assets
python -m workbench pack --profile all --asset-root /data/agentic-rl-assets \
  --output /data/transfer --prefix benchmarks-v1
```

将 Git 仓库、分片及对应 manifest 一起搬运，然后离线解包：

```bash
python -m workbench unpack /data/transfer/benchmarks-v1.manifest.json \
  --destination /data/agentic-rl-assets
python -m workbench verify --profile all --asset-root /data/agentic-rl-assets
```

打包工具要求资源全部通过 SHA-256 验证；缺失文件和未知哈希都会失败。默认每片 1,900 MiB，保留所有原始文件，不依赖 Git LFS。Releases 也可提供原始字节分片，采用其对应恢复工具。

## 运行目录

```bash
python scripts/materialize.py alfworld --asset-root /data/agentic-rl-assets --include-extras
python scripts/materialize.py webshop --asset-root /data/agentic-rl-assets --include-extras
python scripts/materialize.py search-qa --asset-root /data/agentic-rl-assets --assemble-index
```

原始数据位于 `downloads/`，解包/索引/运行副本位于 `runtime/`。`third_party/` 保持固定上游字节。WebShop 运行副本的默认路径会切换为全量商品文件，预览模式需明确指定。

## 容量与环境

原始三套主要资源合计约 78 GB，额外还需 Python/JDK、依赖 wheel、解压语料、重组索引和 WebShop Lucene 索引的空间。建议准备至少 **250 GB 可用空间**；若保留下载分片、原始文件和多个搬运包，建议 350 GB 以上。

官方 E5 Flat 索引约 64.6 GB，加载时占用显著内存；完整服务建议在 128 GB 或更多 RAM 的 Linux 服务器上部署。官方 Search-R1 编码器调用 CUDA，需合适的 PyTorch/CUDA 环境。ALFWorld 文字环境和 WebShop 预览可以使用 CPU；全量 WebShop 的上游加载器将整个 JSON 读入内存，需要独立评估主机容量。

固定的 Linux Python 3.10 与 JDK 11 归档记录在 `manifests/runtime-assets.lock.json`：

```bash
bash scripts/prepare_linux_runtime.sh /data/agentic-rl-assets
```

各环境依赖与离线安装脚本将在工程验证完成后更新。训练 LLM 权重、GPU 驱动和集群通信栈取决于后续研究选择，不属于 benchmark 原始数据。
