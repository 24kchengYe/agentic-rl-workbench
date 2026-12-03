# 后续代码与数据传输

这个公开仓库可以持续用作内网研究的代码与公开数据中转站。

## 代码

在 `src/`、`configs/`、`scripts/` 中添加自己的实现，然后正常提交：

```bash
git add src configs scripts
git commit -m "Add agent training implementation"
git push origin main
```

内网无法访问 GitHub 时，将某个提交打成 Git bundle：

```bash
git bundle create agentic-rl-workbench.bundle HEAD main
# 搬到内网后
git clone --config core.autocrlf=false --config core.eol=lf --branch main agentic-rl-workbench.bundle agentic-rl-workbench
```

完整 bundle 可独立 clone，后续增量 bundle 可以只带上次同步后的提交。保留代码提交号，便于将结果定位到具体版本。

## 较大的公开文件

原始数据、权重、轨迹和中间产物默认不进入普通 Git 历史。为新资源创建清单，至少记录来源、许可、版本、用途、划分、字节数和 SHA-256，然后使用 `workbench.bundle.pack` 分片，上传到本仓库新的 Release。已有包保持可复现，更新时使用新名称或版本。

`python -m workbench pack` 适用于已经登记在资源 profile 中的文件，`unpack` 在内网校验后恢复。每片保持小于 GitHub 的 2 GiB 上限。小型公开样例可以单独提交到 Git。

内网专有数据保留在内网；公开仓库仅放可公开的代码、配置与数据。账号密钥使用运行环境配置。

## 上游升级

`third_party/` 是完整、可校验的上游快照。默认在独立适配层修改行为，升级快照时同步提交号、所有文件哈希、原始许可、资源版本与验证记录。上游 `.gitignore` 可能忽略其实际已跟踪文件，因此更新时要按 `sources.lock.json` 精确纳入文件，并运行：

```bash
python -m workbench sources
python scripts/verify_git_snapshot.py
python -m unittest discover -s tests -v
```
