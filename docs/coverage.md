# 资源范围与缺口

主要目标是 Agentic RL 常用的文字交互设置。

| 资源 | 纳入方式 |
| --- | --- |
| 三个上游代码仓库 | 完整固定源码快照，含原始训练、数据处理、测试、配置和许可文件 |
| ALFWorld 官方 downloader | 六项归档/权重全部列入 `alfworld-all`，含 `--extra` |
| ALFWorld 文字任务 | JSON、PDDL、TextWorld 游戏，train/valid_seen/valid_unseen |
| WebShop 全量任务 | 全量商品、属性、人工指令，1000 商品预览不代替全量 |
| WebShop 人工示范 | `il_trajs_finalized_images.zip` |
| Search-QA | 固定 FlashRAG 版本中的七类数据及全部可用划分 |
| Search-QA 检索 | 完整 Wiki-18 gzip、官方两段 E5 Flat 索引、E5 PyTorch 权重与配置/tokenizer |
| E5 ONNX/OpenVINO | 单独登记为替代后端，`all` 默认采用 PyTorch，不重复下载替代格式 |
| ALFWorld Unity/视觉运行 | 独立扩展；Unity 构建、渲染依赖、ALFRED 原始图像不等于文字 benchmark 必需品 |
| WebShop 视觉特征/旧 baseline 权重 | 上游额外链接单独登记，不把未获取资源标为完成 |

Search-QA 使用固定的 Search-R1 提示词和 EM 实现，包装器位于 `workbench/search_qa.py`。本仓库不会混合 train/dev/test，也不将答案标签暴露给检索 agent。

完整性以清单定义的具体资源逐项验证。可运行性以实际环境 smoke test 验证。正式性能复现还需要冻结模型、算法、种子、评估划分和运行配置。
