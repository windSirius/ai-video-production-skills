---
name: game-footage-ingest-index
description: 获取、校验并索引游戏视频素材，建立可检索的镜头、OCR/ASR、人物身份、来源权限和P0素材覆盖。用于剧情录屏梳理、素材下载、镜头库、人物库或素材缺口判断；不负责写稿、逐字幕选镜或正式渲染。
---

# 游戏素材摄入与索引

把用户给出的原始素材整理成可追溯、可检索、可复用的素材库。原文件保持只读；全量抽帧、OCR缓存和代理放在项目声明的本地非 iCloud 缓存中，项目目录只保留清单、索引、联系表与最终证明帧。

## 按使用位置复核原片

- 把“找到原句”“可读原帧”“连续录屏”“本期可用于成片”分开记。注明版本、说话人、分支、作者、链接或原件、源入出点、尺寸、帧率和实际授权范围。对话需看前后一句与人物反应，界面需确认栏目名及末行。遮挡严重、滚动停不稳或只见上半页时继续找同页其他录屏。
- 优先找官方、自录或本期确认可用的高清原片，关键 CG 尽量达到 1080p 以上。记录实际分辨率和裁切后有效像素。开头、换源、原片角标出现与消失处都要解码检查。代理只用于定位和审片，回原片时按对应时间码、版本、首末帧复核。原片不可得要列出受影响区间，低清替代须得到本期认可。
- 按字幕范围区分直接动作、对应原句和背景。说到地名时给当地地标，两方观点分别取本人的原话。镜头量按能完成叙事的独立连续镜头算，不按网址、下载段数、字幕数或抽帧数算。缺口和回扣在制作前一起核清。

## 工作路径

先读取本期 `workspace_paths.json`，遵守[统一目录与素材规范](../zhangyanfa-video-production/references/workspace-layout.md)。原片按来源 ID 登记到共用原始素材库，当前项目在 `sources/vNNN` 保存索引与冻结清单；代理、全量抽帧、OCR/ASR放 `cache:ingest`。已有用户指定原片位置优先，登记引用，不强行搬迁。新下载前先查已有 source ID、URL 与 SHA。 所有新版本先分配目录，再写文件；不自行发明另一套阶段路径。旧期 `legacy_indexed` 工作台用于导航，不视作新生产目录或新的审批权威。

## 查找已有素材

在下载或重新索引前，先用[制作检索](../zhangyanfa-video-production/references/production-library.md)的 `search_footage` 分别查动作与对白。用 `preview_frames` 复看最接近的片段，区分原片秒数和截取文件内秒数。候选不足时继续原有补源流程。索引中的旧期权限、他期回扣和文字命中都不代替当前审看与本期许可。

同一桥段有多份可用录屏时，可用[镜头运动与连续性分析](../zhangyanfa-video-production/references/cine.md)对比上镜末段与候选首段，切点仍按原片核实。

## 模式

- `reconnaissance`：写稿前梳理完整剧情、可见台词、人物、事件、证据与素材缺口。
- `final_source_freeze`：最终 SRT 冻结后，逐章核验 P0 画面是否齐全，并冻结供配画使用的素材清单。

## 必要输入

- 原始录屏、官方素材、用户链接或图片；
- 来源与授权信息；
- 可选的章节表、证据矩阵或最终 SRT；
- 项目 `request_contract.json` 中冻结的素材与画幅要求。

## 标准输出

```text
sources/source_manifest.jsonl
sources/rights_ledger.tsv
sources/identity_registry.json
sources/shot_index.tsv
sources/ocr_asr_index.tsv
sources/coverage_receipts.jsonl
sources/p0_coverage.tsv
sources/contact_sheets/
sources/proof_frames/
sources/ingest_qa.json
```

允许以 SQLite 或 Parquet 代替大型 TSV，但必须在 manifest 中登记格式、路径与 SHA。完整录屏分析时读取 [recording-and-indexing.md](references/recording-and-indexing.md)；外部下载或权限判断时读取 [source-and-rights.md](references/source-and-rights.md)。

狐久项目包含文学、神话、历史文本的原型论证时，按[原文截图优先规则](../zhangyanfa-track-design/references/foxjiu-primary-text-evidence.md)在素材阶段补齐原著原句的书页/可靠全文截屏，绑定版本、段落定位、完整上下文及展示局部。将其列为 B 轨证据需求，不能用作者头像、封面或纯转述代替原句；确实不可得时记录检索和可靠转录替代，原句未核则保留缺口。此类静态证据登记图片尺寸与来源/SHA，不套用视频 duration/probe。

## 硬门

- 每个源都有稳定 `source_id`、绝对路径、SHA-256、含正数 `duration_s` 的 probe、来源和权限状态。
- 完整录屏的索引覆盖首帧至尾帧；加载、菜单、失败重试和 UI 先分类，不能静默删除。
- `ocr_asr_index.tsv` 必须覆盖每个 `shot_id`；`coverage_receipts.jsonl` 逐源绑定 source SHA，并用分类区间无缝覆盖 `[0,duration_s]`。
- 人物库保存 canonical 证明帧、可见特征和易混淆对象；OCR 或对白出现名字不能证明画面人物身份。
- `p0_coverage.tsv` 必须逐项写 `available | acquire | card | remove`，同时写目标轨道。狐久已授权确实找不到的剧情画面统一转 B 轨，按[缺画面转 B 规则](references/foxjiu-missing-footage-fallback.md)记录检索、原文与转轨决定，纯文字仅限确实无画面且需要解释的条目，不逐条重复申请同种替代许可。B 卡可承接直接证据，不能伪装成 A 镜头或掩盖文字证据缺失；另核验 A 上下文画面的覆盖。删句仍需走稿件/时间轴变更。
- 新素材加入后重新探测并增量索引；文件名和缩略图不能代替实际检查。
- `permission_needed` 或 `unknown` 的素材不得进入正式轨道；只有权利已经查明，或用户确认自己拥有该素材并有权用于成片时，才能改写权限状态后使用。

## 成本与存储

冻结字幕后开始补源或返修时，先执行[按本期需求补源](references/demand-driven-production.md)：原生证据、直接镜头和上下文分队列，开头及稀缺任务优先；容量与配画共用有叙事职责的草案，合格任务退出搜索，疑难改路线，计时区分计算、审看与等待。使用该页的调度/计时工具，不另写本期私有框架。

遇到跨期查找、语义错配或索引复用时，执行[剧情定位、双路检索与核实复用](references/semantic-retrieval-and-reuse.md)：文本与画面分别检索，疑难处向相邻区间回看，证明帧绑定实际源 PTS，长期缓存已核实的来源事实而非本期审批。模型输出不能直接升级为核实记录。重复审核成本较高时，按[按需留证与变化补查](../zhangyanfa-track-design/references/incremental-review-reuse.md)在首次实际审看中保存必要事实，不强制整库预审；身份纠错与证据变化使相关复用记录失效。

第七步还必须做素材容量检查：按人物、地点、事件/行动与章节统计预计镜头槽位、可用的不同物理镜头、计划回扣和缺口。同一素材文件可有多个镜头，同一镜头的裁切或跨文件摘录不能充数。总时长够、候选多、P0 项目存在，都不代表整片能避免复用。开头 CG 和高频主角优先补足。容量不足围绕实际缺口补源或调整经批准的方案，不为扩大库存无界补源；不能留到第八步用重复镜头或 A 轨文字卡补齐。

保存 `source_capacity_v2`，绑定当前 SRT、冻结素材清单、独立镜头组与实际审看证据；缺口必须为零，计划回扣不得超过本期冻结上限。字段见 [v2 提交契约](../zhangyanfa-video-production/references/submission-contracts-v2.md)。这是 `final_source_freeze` 的提交前门禁，不新增用户确认次数。

- 粗索引覆盖全片，密索引只围绕人物、台词、短暂卡面、动作与场景变化展开。
- 不把数万张中间帧同步到 iCloud；缓存键至少包含源 SHA、抽帧/OCR配置和工具版本。
- 保留精选联系表与身份/P0证明帧；可再生的全量帧只保留缓存收据。

## 交接

向 `game-lore-script` 提供事实、原文、未决项和画面可行性；向 `zhangyanfa-track-design` 提供冻结的 source manifest、镜头索引、人物库、权限表与 P0 覆盖。此模块不决定 A/B/C，不移动字幕时间，也不生成母版。

## 脚本

- `scripts/build_shot_index.py`：对素材做粗采样与联系表。
- `scripts/audit_ingest.py`：核对来源、probe、OCR/ASR、逐源全时长 coverage receipt、索引和 P0 覆盖；五个索引/账本输入都不可省略。
- `scripts/vision_mission_analyzer.swift`、`scripts/vision_ocr.swift`：在 macOS 使用 Apple Vision 提取 OCR 与视觉线索。
