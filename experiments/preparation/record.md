# PREP-20261202：三套文字交互 benchmark 的内网准备

本记录是工程准备事实，不是模型性能实验或论文结果。目标是将 ALFWorld、Search-QA（Search-R1）与 WebShop 的代码和研究所需资源收集到一个可持续使用的公开仓库，提供可校验、可搬运、可离线安装的入口。

## 固定来源与产物

- 代码身份：`manifests/sources.lock.json` 中的三个上游提交、原始归档哈希、全部 843 个文件哈希与可执行位。快照保持上游字节。
- 主资源身份：`manifests/assets.lock.json` 与 `runtime-assets.lock.json`。53 个 benchmark 文件及 2 个 Python/JDK 文件，合计 78,396,752,127 字节，以 92 个原始字节分片发布。
- 额外资源：`manifests/upstream-extras.json` 及对应原始 Drive 清单。WebShop 两个 ResNet 特征文件和两个 baseline 检查点，共 7,149,771,170 字节。
- 依赖：三个 `environments/locks/` 版本锁，以及 Release 中的 wheel bundle 清单与逐文件哈希。测试目标为 Ubuntu 22.04 x86_64、CPython 3.10、JDK 11；检索包采用 CPU PyTorch。
- 资源发布：`assets-2026-12-02`。其自动源码压缩包指向初始镜像提交；完整部署工具使用当前仓库或单独的代码版本发布。数据身份由固定清单和整文件哈希确定。

## 执行与失败账本

| Attempt / Run | 版本与证据 | 结果及解释 |
| --- | --- | --- |
| 完整源码获取与 Git 核验 | 三个固定上游提交；`verify_git_snapshot.py` | 843 个文件均进入 Git，内容哈希与原始归档一致；保留 14 个上游可执行文件 |
| 主资源镜像 | [Actions 46903980614](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/46903980614)，提交 `077bcba` | 成功；全部 92 个数据分片及清单发布，单片小于 2 GiB |
| 环境依赖构建与交互 | [Actions 46905029389](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/46905029389)，提交 `32da14c` | 三个环境均成功；从本地 wheel 安装新 venv 后进行真实交互 |
| WebShop 额外资源 | [Actions 46905732654](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/46905732654)，提交 `544fc4d` | 图像特征和原始检查点全部获取并校验；50 条示例浏览日志文件夹无法匿名列出 |
| 首次独立离线回放 | [Actions 47003405989](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47003405989)，提交 `d3cf4ae` | 失败于准备阶段的 editable build hook，尚未进入离线安装或环境执行；不计为通过 |
| 修正后离线回放 | [Actions 47003877905](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47003877905)，提交 `6ceb6a7` | 三个环境全部成功；使用打包 CPython/JDK，在独立无外网网络命名空间完成安装、pip check 和真实交互，仅为 HTTP 检索测试启用本地 loopback |
| 示例日志补查 | [Actions 47005049439](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47005049439)，提交 `2911cb5` | 使用上游 `remaining_ok=True` 仍无法匿名列出；保留缺口，未将另一份示范归档冒充这 50 个文件 |
| 已发布大文件回读 | [Actions 47003563309](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47003563309)，提交 `d3cf4ae` | 四个多片大文件全部成功，按发布顺序回读后逐片及整文件 SHA-256 均匹配；原始结果保存于 `evidence/published-audit/` |

WebShop 原始主要 Drive 数据链接无法匿名下载，因此采用两个固定 Hugging Face 镜像并比较 Git blob/LFS 身份，保留原始 Drive ID、镜像提交与原始许可；不将镜像改写为新的原始来源。本地下载遇到网络中断时保留部分数据并记录失败，实际发布通过独立公开 runner 完成。

初版 wheel bundle 的版本锁包含当前工作仓库的 distribution 名称。离线安装器先从包内安装固定构建工具，再从已搬运源码离线构建 workbench，从而满足该锁；后续构建脚本同时将 workbench wheel 纳入新包，并按 venv 的 site-packages 生成锁。

独立 Windows 克隆测试发现上游嵌套 `.gitattributes` 的 `text=auto` 会使部分文件采用本地换行。根规则因此明确指定第三方文件 `eol=lf`，保持上游属性文件本身不变；同时将 Git bundle 的 HEAD 与 main 一并导出，并在克隆示例中指定 main，避免默认分支未检出。

## Claim–evidence map

| 可支持的结论 | 直接证据与边界 |
| --- | --- |
| 三套源码没有漏掉上游已跟踪文件 | 工作树逐文件哈希、Git blob 身份、可执行位检查；不是仅统计文件数 |
| 发布资源可以检查缺失和损坏 | 固定资源清单、92 个分片收据、整文件上游 SHA-256、断点获取、恢复/损坏/路径安全测试 |
| QA 七类导出数据的所有登记划分都存在 | 14 个 JSONL 文件逐个解析、校验问题/答案 schema 和哈希，共 352,645 条；采用固定 FlashRAG 导出版本 |
| 环境能离线安装并产生真实交互 | 三个 `offline-*.json` 及对应公开 Actions；无外网命名空间内执行，使用打包 Python/JDK 与依赖 |
| 全量 WebShop 索引转换保留搜索字段语义 | `webshop-index-projection.json`：真实 1,000 商品的 id/contents 与执行固定上游加载/转换代码的结果逐项相等 |

## 验证范围

ALFWorld 在 train、valid_seen、valid_unseen 各 reset 并执行一次真实 `look` 动作，环境列出 3,553 / 140 / 134 个游戏。WebShop 在明确的 1,000 商品预览中执行真实 Lucene 搜索、点击商品和终止购买；预览匹配 13 个人工目标。Search-QA 使用真实本地 E5、FAISS 与 HTTP 接口，在 3 条诊断语料上完成搜索和原始 EM 评分，并检查原始 Bamboogle 的 125 条记录。

完整 WebShop 商品库和完整 Wiki/E5 索引均作为原始资源提供；没有在这些诊断测试中执行全量模型评测。正式 Agentic RL 实验仍需选择并冻结 LLM、算法、GPU/CUDA 栈、种子、数据划分和评估协议。当前不建立研究 Guide 或出版叙事，工程准备不产生模型性能结论。

## 追加：统一总包发布

用户要求将零散附件整合，并提供下载命令。新增统一 TAR 布局：55 个已登记原始文件逐字节保留，加入固定源码 Git bundle、三个原样 wheel bundle、WebShop 原样额外资源 bundle 和离线准备入口。原资源发布保留，不删除既有文件。

程序状态：preparing。证据结果：技术 fixture 通过；完整公开归档尚待生成和回读。主张资格：diagnostic，仅涉及传输与打包，不产生模型性能结论。Guide: no material change。

技术闸门新增五项：真实 HTTP Range 下载、任意分卷/源文件交界上的标准 TAR 解析、超过 8 GiB 索引的 PAX 大文件头、中断续传与已有用户文件保护、损坏分卷恢复。与既有十项测试合计十五项通过。另以实际 GitHub Release 的源 bundle 验证了首尾 Range 读取。

冻结入口为 `scripts/build_unified_plan.py`，输出 `manifests/unified-plan.json`。各分卷独立按相同冻结布局生成，上传后须回读整个归档、核对全部原始文件及每个分卷的 SHA-256，才能发布总清单与下载器。客户端直接写一个 TAR 并维护只追加的续传日志，保留已有不同文件。

冻结布局的原始文件守恒检查通过：55 个原始文件合计 78,396,752,127 字节，均保持原哈希；加入源码和原样嵌套依赖/额外资源包后，共 69 个 TAR 成员、86,554,910,720 字节，分为 44 卷。计划 SHA-256 为 `0d9f6c994d7e6f726a07194dd91289f96d8bfc06db715950b74b468bc7795ce1`。布局证据为 `evidence/preparation/unified-layout.json`。

源码输入固定为 `753506611085c0b6b21a0a8d71fac78d3a8fb971`，Git bundle 已经独立 Windows 克隆并核验全部 843 个上游文件；发布执行代码为 `75b66b9cbab68a8aaa7f1249c72048820beb53de`，运行 [Actions 47029933192](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47029933192)。

Windows 真实网络 fixture 通过：从本仓库公开 Release 获取 39,523,766 字节的实际源码 bundle，在已写入 32 MiB 后人为中断，重复调用后续传并通过整文件 SHA-256。此测试仅验证真实 GitHub 传输与恢复，不替代完整 87 GB 归档的发布后回读。初次 fixture 包装器在网络调用前因缺少脚本搜索路径终止，补充包装器路径后完成验证；生产下载器未因此改变。


统一发布完成：程序状态 completed；证据结果 passed；主张资格 engineering artifact verification，Guide: no material change。公开执行成功后对完整 86,554,910,720 字节重新读取，69 个 TAR 成员与 44 个分卷的 SHA-256 全部通过，随后才发布总清单和下载器。整个归档 SHA-256 为 `7f28d9867d98d7634efab43b604b976c75440d0d1e97c3306d286b4f86095c88`。原始冻结布局证据保持不变；完成证据另存 `evidence/preparation/unified-published.json`，发布后的原始总清单逐字节保存在 `manifests/unified-release.json`。wolf 只执行了上文真实 39.5 MB 续传 fixture，未声称在 wolf 又下载了一遍整个归档。


## 追加：原始全集与视觉资源扩充 v2

用户明确要求收集全部可匿名访问的原始公开数据和视觉资源，无法匿名访问的资源除外。现有固定源码、FlashRAG 数据、Releases 和 v1 总包保持不可变。新增版本独立登记，保留原始划分，不将新增原版数据自动混入既有训练或验证配置。

程序状态 preparing；证据结果 not_analyzed；主张资格 engineering artifact preparation。Guide: no material change；未开展正式训练或性能评测。来源首先固定作者仓库提交、下载 URL、字节数及上游 ETag/校验和。每个登记资源必须有成功哈希与发布位置，或明确的不可匿名访问证据。临时网络失败不能自动算作访问权限限制；保留全部失败尝试并按技术重试策略恢复。

首批冻结清单 `manifests/expanded-raw-v2a.json` 共 8 项、138,130,155,123 字节，包含 ALFRED 完整视觉包、JSON/特征版本、官方 baseline，以及 2Wiki 的原版、实体 ID、句子修正版和超链接语料。上传按固定顺序分片，发布后回读逐片及整文件，有官方 SHA-256/MD5 时同时核验；否则将实测 SHA-256 明确标记为采集观察值。


扩充发现阶段输入冻结为 manifests/expanded-probe-v2.json：78 个公开 URL 候选、8 个作者源码提交及完整 Git tree、18 个官方 Drive 文件。WebShop 图片登记从原始全量商品库流式扫描，校验完整商品文件后，覆盖图库、颜色选项缩略图和嵌入的 Amazon 图片 URL；按 URL 去重并保留无效引用。扫描仅登记候选，不代表图片已经下载。


第二批扩充清单冻结为 `manifests/expanded-raw-v2b.json`，完整 Hugging Face 仓库身份、文件与原始数据卡保存在 `manifests/expanded-hf-snapshots-v2.json`。纳入 NQ 原始 HTML/标注字段、TriviaQA 全部公开配置、HotpotQA 全部公开配置、PopQA 原始 TSV、作者的 2Wiki Parquet 版本，另补齐固定 E5 仓库其他序列化后端、AI2-THOR 2.1.0 官方 Linux/macOS Unity 构建和 Python 包，以及离线 7-Zip 工具与源码。共 486 个文件、96,245,325,863 字节。已在 v1 总包里的同路径 E5 文件不重复登记；原版/Parquet/FlashRAG 的格式与划分分别保留，不声称字节相同。


扩充批次 A、B 均完成发布后全字节回读：分别为 [Actions 47075485033](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47075485033) 与 [Actions 47079600283](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47079600283)，共 494 个登记原始文件、234,375,480,986 字节。逐片及整文件 SHA-256 通过，官方提供校验和的文件另核验官方值。完整原始发布索引分别保存为 `manifests/expanded-raw-v2a.release.json` 和 `expanded-raw-v2b.release.json`。

发现阶段 [Actions 47078076750](https://github.com/24kchengYe/agentic-rl-workbench/actions/runs/47078076750) 成功，8 份作者源码归档全部逐 Git blob 验证；MuSiQue 官方数据包、预测包和另 16 份 JSONL 全部获取并经 ZIP CRC/JSONL 检查，26 个额外产物共 5,104,605,218 字节。Google 原始 NQ bucket 返回匿名 403；CMU/Stanford/TriviaQA 旧服务器连接失败，这两类状态分别记录，不能将临时连接失败改称访问权限限制。已收录公开固定版本的完整 NQ/TriviaQA/HotpotQA 镜像格式，继续查找旧原始语料的公开镜像。

WebShop 全量商品原文件 SHA-256 再次核验通过；扫描 1,181,436 件商品、10,425,203 次图像引用，记录 663,309 次无效引用；按规范化 URL 去重得到 6,456,155 个候选、198 个固定输入分片。清单 `manifests/webshop-image-inputs-v2.json` 的状态是枚举完成，不能当作图片下载完成。完整采集计划为 `manifests/expanded-images-v2.json`，先以独立 64 链接公共网络 fixture 检查传输。成功图像不重下；中断恢复只处理未完成 URL，最多三轮、每轮至多三次技术请求，永久 HTTP 状态与网络重试结果分开。每个图包内保存逐图 SHA-256、来源和排除记录，最终统一包必须验证这些嵌套图包。

本机图像校验依赖准备首次使用 python -m pip 因 venv 未含 pip 而终止，未触及数据；随后用 uv 在该项目 venv 安装固定 Pillow 12.0.0。图像归档的真实本地 HTTP、损坏拒绝、中断后仅恢复未完成 URL 三项闸门通过。Guide: no material change。


补充作者原始 Bamboogle 工作表：匿名导出 CSV 与完整 XLSX，CSV 有 125 条非空问题；XLSX ZIP CRC 通过。字节、哈希、原链接及公开发布地址见 `evidence/preparation/bamboogle-author-exports-v2.json`，原始导出不改写。第三批补充语料冻结为 `manifests/expanded-raw-v2c.json`，收录可访问的 Wiki-2017 抽取语料镜像、独立 Wikimedia XML 存档及 HotpotQA 原始 download.sh 指定的 GloVe 840B 文件。存档 XML 的 MD5 与 Stanford 文档列值不同，不能冒充逐字节相同的原副本；版本差异和原始数据许可分别保留。

校验和血缘元数据修正：B 批次初版发布索引把固定提交小型 Git 文件的实测 SHA-256 统一标为了 publisher，原冻结输入已明确这些为 observed。保留原发布索引，另用 `expanded-checksum-provenance-amendment-v2.json` 指明受影响 ID，并修正后续生成器；数据字节、哈希数值和传输核验结论均不变。

研究范围澄清：核对 ReAct（https://arxiv.org/pdf/2210.03629）、Search-R1（https://arxiv.org/html/2503.09516v5）与 GiGPO（https://papers.neurips.cc/paper_files/paper/2025/file/420c9f777c0b4f78d515e53cf74d58b2-Paper-Conference.pdf）。ReAct 在 ALFWorld 的 134 个 unseen 游戏及 WebShop 的 500 条测试指令评测；Search-R1 合并 NQ/HotpotQA 训练，在七类 QA 的验证/测试集评测，以 Wiki-2018/E5 检索。完整资料库不等于标准文字实验的必需输入，因此新增原始/视觉资源保留为扩展，不自动改写既有文字实验的数据版本或划分。用户仍授权继续收全可访问资源，并指定本地大文件放数据盘；未启动正式训练。Guide: no material change。


本地存储约定核验：大型下载及后续统一 TAR 目标统一为 J 盘；当前大型新镜像位于公开 Release，不能记成已在 Wolf 本地下载。原有缓存目录 J:/agentic-rl-workbench-assets 测得 25,904,104,482 字节，C 盘代码及技术 fixture 目录测得 548,756,488 字节。

新增 v2 单 TAR 传输格式：复用已发布的完整源对象，嵌入确定性 TAR 文件头，客户端直接拼成单个 TAR，保留逐段、整包校验与断点续传。发布前必须流式回读所有成员及嵌套逐图收据；fixture 与全量分母分别冻结，原 v1 清单与下载器不修改。新增真实 HTTP、嵌套图像损坏拒绝及发布分母闸门，26 项唯一测试通过；843 个上游已跟踪文件核验通过。Guide: no material change。


第三批补充语料在 Actions 47091810330（执行代码 45568eec5d7637fddcb94dea23d15608352ef753）完成发布后全字节回读，7 个文件、41,681,777,932 字节，逐片/整文件 SHA-256 通过，XML 同时核验存档公布的 MD5 与 SHA1。原始发布索引保存为 manifests/expanded-raw-v2c.release.json。

公开 v2 单 TAR fixture 在 Actions 47094806616 完成，使用与最终方案相同的对象复用和嵌套图片审计路径。Wolf 随后匿名下载实际发布的下载器/清单，32 MiB 后受控中断并成功续传；42,496,000 字节归档、27 个成员、64 张嵌套图像均核验，证据为 evidence/preparation/v2-public-client-fixture.json。fixture 不能代替全量发布审计。Guide: no material change。


扩充数据结构审计：451 个公开 Parquet 文件全部读取 footer，核对 schema/行组/行数及 47 个配置划分记录；其中 12 条为 TriviaQA 数据卡残留、没有发布文件或行数的旧配置，单独标注，余下按作者卡或原始 2Wiki 分母比较。原始 2Wiki 三份 ZIP 和 MuSiQue 官方数据 ZIP 共四份，整文件 SHA-256、全部 ZIP CRC 与 QA 划分流式解析通过。2Wiki 三版各为 train=167454/dev=12576/test=12576，test 的答案原样为空；MuSiQue ans 为 19938/2417/2459，full 为 39876/4834/4918，full 同 ID 两条均保留，不执行去重。证据为 hf-parquet-structure.json、original-qa-zip-structure.json。

审计技术失败保留：首轮 Parquet footer 因网络请求失败中止，后续加入逐文件身份检查点续读；早期检查器将 Mac AppleDouble 资源叉误当 JSON，及将 MuSiQue full 的同 ID 样本误判为异常；均修正检查器解释，不改写原始数据。数据卡缺少行数的旧条目未按零行伪造，而独立标记无已发布文件。原始日志保留于本地 .audit/expanded-*-audit*.log；复核脚本公开为 scripts/audit_expanded_parquet.py 与 audit_expanded_qa_zips.py。另经实际字节探测确认 Wiki-2017 镜像为 JSONL 而非文件名所示 TSV，字段及输入身份见 wiki2017-mirror-format.json。Guide: no material change。


ALFRED 三份 7z 目录头经 py7zr 1.0.0 和公开 Release Range 读取解析。full 归档含 2,144,217 个文件、声明解压字节 262,021,996,732；json/features 为 15,131 个文件、37,421,064,953 字节；JSON 为 8,051 个文件、1,401,308,505 字节。均无重复文件路径。记录完整目录分组、扩展名计数及顺序路径/尺寸摘要，证据为 evidence/preparation/alfred-7z-headers.json。该步骤不解压内容，完整归档内容身份以已完成的 A 批次整文件 SHA-256 回读为依据。Guide: no material change。


元数据输入血缘核对发现 HF 快照登记文件的 Windows 工作副本为 CRLF，Git 正常化为 LF；两者 JSON 对象完全相等。Parquet 审计报告保留当时物理输入文件的实测 SHA-256，不追溯修改；metadata-input-lineage-v2.json 对照物理字节、Git blob 内容和规范 JSON 哈希。最终 TAR 的 metadata/expanded-hf-snapshots-v2.json 嵌入原观察字节。数据/模型文件、Parquet 行数及 schema 均不变；后续审计器同时记录规范 JSON 哈希。Guide: no material change。


按用户指定的数据盘偏好，将 Windows 用户级 ARW_ASSET_ROOT 配置为 J:/agentic-rl-workbench-assets；当前进程注入该值后，以项目 asset_root() 实际解析验证通过。该变量作用于 workbench 数据目录，不修改其他应用下载位置；最终单 TAR 命令仍显式指定 J 盘。代码目录保留原位置。


全量 WebShop 图片采集 Actions 47086310607 成功，执行代码 96232c3df424b2bfac11d6c2a55a5f4ab8402862。固定有效 URL 分母 6456155 全部产生最终结果；保存响应 6453887，其中可解码图像 6453887；状态分布 {"downloaded": 6453887, "unavailable_http": 2268}。图片原始字节 222733216891，含收据 TAR 789 份、228394997760 字节。原始发布清单不改写，保存为 manifests/webshop-image-acquisition-v2.json；公开清单实际匿名下载并与服务端 SHA-256 核对。该阶段完成 URL 核算与服务器对象摘要，逐图及完整总包的发布后字节回读仍待 v2 finalizer，不能提前记为通过。Guide: no material change。


全资料载荷冻结为 manifests/expanded-assets.lock.json，规范哈希 ae18484f837a1abaf5d647bf3e0a04c156385109566e46e981dbfb0258523e80，1583 个成员、596385802325 字节。逐字段比对确认旧 v1 的 66 个数据/依赖成员完全守恒，替换项仅为总包入口说明、准备脚本与源码 bundle；新增对象逐路径去重且原始版本分开放置。完整守恒审计见 evidence/preparation/full-library-inventory-v2.json。此时尚未完成最终 TAR 的整包回读。Guide: no material change。


统一完整库源码固定为 e3e261aaed789489cb85da905b163afb1c3cdba5，Git bundle 为 41214036 字节、SHA-256 29ee59306bbc3eb33f2823f3011982e4f14d1f7490d26abc6f580539bf987a43；独立 Windows 克隆与 843 个上游文件/模式核验通过。原包发布于 kit-code-v2，保留 v1。最终布局冻结为 manifests/full-kit-plan-v2.json，规范哈希 09a9b33638d8b030594613e6166af1db64eb6d9c30c6a8e8859abd6fd56c489e，1599 个成员、596434411520 字节、3290 个拼装段。全部待回读的源对象已有 SHA-256，TAR 头与小型元数据嵌入清单，用户下载无需重新上传第二份全部大文件。完整发布后回读尚待执行。Guide: no material change。


统一完整库最终审计通过：Actions 47107654460，执行代码 a25ee311a8243ecb5b0b5d7851cbe2b5a86dddf6。发布对象实际流式回读 596434411520 字节，1599 个外层成员、3290 个拼装段全部 SHA-256 通过；789 份嵌套图片包逐张核对 6453887 个图像文件及 6456155 条收据，2268 个 HTTP 404 结果保留。整包 SHA-256 1945eae406570848727d30f088248bd1cfd672e158aba2648675a2dea0eaf757。原始最终清单逐字节保存为 manifests/full-kit-release-v2.json，简要证据为 evidence/preparation/full-kit-audit-v2.json。

Wolf 匿名下载了实际发布的清单和独立下载器，均与服务端 SHA-256 一致；以 Python -S（禁用 site-packages）验证下载器 --help 和完整清单校验。控制文件保存到 J 盘，本机未下载完整 596.43 GB 数据负载。此前真实 42.496 MB 公共 fixture 已验证中断续传和逐成员/逐图校验。源采集清单中的 Pending 字段保留原采集阶段事实，当前完成状态以本次最终审计为准。程序状态：complete（已登记可获取资源与声明排除）；证据结果：工程传输/完整性通过；主张资格：技术准备，不产生模型训练或性能结论。Guide: no material change。


## 2026-12-05：原论文与后续 Agentic RL 论文的观测模态核对

用户要求确认扩充图片是否为常规 Search Agent/三类 benchmark 的必需输入。按 exp-log 与 citation-management 逐项核对主要论文，证据登记为 evidence/preparation/benchmark-modalities-2026-12-05.json。本次为定向协议核查，不是全领域论文使用比例统计，不执行训练或新的模型性能实验。

ALFWorld 原论文同时含 TextWorld 学习和 ALFRED 视觉具身迁移，不能统称原论文不使用图像。WebShop 原论文 simple 界面仍配合 ResNet 图像特征；其 C.4/表 10 在 500 测试指令、3 个种子上报告 IL 成功率 29.0%，无图像 28.4%，作者说明当前指令及奖励使用文本信息。官方 README 将图像特征列为按模型需要的可选资源。ReAct 的 ALFWorld/WebShop 使用文字接口；ArCHer 附录说明网页历史以文字描述，且其快速评估子集与原 500 指令协议不同。Search-R1 使用 Wiki-2018/E5 文本检索。GiGPO 主实验使用 Qwen2.5-Instruct；E.3 的 Qwen2.5-VL 视觉实验另为 Sokoban/EZPoints。不能因环境附带图片，就推断论文的 agent 使用了图片。

对当前文字 Agentic RL 范围的建议仍是采用 v1 文字实验资源；新增全量原始图片主要作为可选视觉研究资料。若要复现原 ALFWorld 的视觉迁移或 WebShop 含图像特征的旧模型，必须单独匹配对应观测、视觉组件及协议。另以 MMSearch 作为专门多模态搜索基准的实例，不将其冒充已收录资源或声称统计上最常用。程序状态：complete（资料核对）；证据结果：支持所核对协议下的模态区别；主张资格：diagnostic/工程范围说明。数据、发布包与评分规则均不修改。Guide: no material change。
