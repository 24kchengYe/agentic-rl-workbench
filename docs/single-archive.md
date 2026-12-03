# 下载一个可搬入内网的总包

统一包包含三套原始 benchmark 资源、固定源码 Git bundle、Python/JDK、三个经过离线验证的依赖包，以及已收录的 WebShop 特征和旧 baseline 权重。数据版本和内容保持不变。

GitHub 保存一套顺序分卷和一份总清单。标准库 Python 下载器支持断点续传，直接将分卷写入一个 `.tar` 文件，不额外保存一套 87 GB 分卷文件。下载完成后检查每卷以及整个归档的 SHA-256。

发布完整性闸门：只有所有分卷上传成功，且发布后完整回读、逐个原始文件校验通过，才发布 `manifest.json` 和 `download_kit.py`。尚未通过时不将下载入口标为可用。

发布完成后的入口位于本仓库 `offline-kit-v1` Release。下载器使用 Python 3.10+，无第三方 Python 依赖。可选 `--proxy http://127.0.0.1:2080` 使用准备机自己的 HTTP 代理。

下载目标需要约 87 GB 空间；解包和环境准备另外需要空间。小型 `.resume.jsonl` 和 `.lock` 文件用于恢复与并发保护；中断后重复相同命令即可续传，已有不同输出不会被覆盖。

搬到内网后：

```bash
tar -xf agentic-rl-offline-kit.tar
cd agentic-rl-offline-kit
python prepare.py
```

`prepare.py` 从包内 Git bundle 恢复完整代码和历史，校验并展开 wheel 与额外资源归档，全程离线。需要预装 Git 和 Python 3.10+。在 Ubuntu 22.04 x86_64 上可加 `--install-environments` 自动安装三个环境，然后按代码仓库的 `docs/offline.md` 解包任务、语料和官方索引，生成 WebShop 全量索引。

上游独立链接的 50 份示例浏览日志仍不可匿名获取，沿用原资源清单中的缺口说明。Unity 视觉运行和训练用 LLM/GPU 栈仍按研究目标单独配置。
