---
name: zhangyanfa-video-production
description: Manage an end-to-end 障眼法视频 project through its 13-stage state machine, current script/narration/subtitle authority, artifact-bound user approvals, downstream invalidation, final assembly, and delivery seal. Use when starting, resuming, approving, auditing, or sealing a complete video project. Route implementation work to the dedicated script, footage, dubbing, subtitle, track, score, render, and cover skills.
---

# 障眼法视频生产总控

本 Skill 只管理阶段、权威、审批、失效和封存。它不重复定义稿件、配音、字幕、素材索引、选片、BGM、渲染或封面的内部算法。

## 第一步

先读取项目状态：

```bash
python3 scripts/workflow.py status --root PROJECT_ROOT
```

- 已有 `CURRENT.json`：从它指向的当前阶段继续。
- 没有状态文件：从用户要求和既定偏好确定标题、主题、交付规格、剪镜规则、启用轨道、B/C 输出方式和整合工具后运行 `init`；已有答案不重复询问。目标时长只冻结用户给出的范围。默认完整复制 [house_style.v2.json](assets/house_style.v2.json) 到 `request_contract.json`，后续只读这份冻结副本。默认启用 `A,B,BGM`（关键字幕承担解释强调，C 默认关闭），执行[独立分轨交付政策](references/submission-contracts-v2.md#默认交付政策2026-10-24-起唯一维护位置)，无需剪映；只有用户要求合并成片时启用 `integrated` 或 `both`。
- 旧项目：读取 [legacy-migration.md](references/legacy-migration.md)。不得根据文件名猜测当前版本，不得把旧聊天补写成哈希审批。

独立创作者建新项目时，用 `--house-style` 传本人配置。按本期冻结的 `delivery_spec.fixed_signoff`、声线摘要、授权字体和品牌样式执行。配音预检与实际生成都传该作者对应的 `--rule`，不要套用其他系列的个人口头禅、片尾或声音。旧项目不得用独立配置覆盖原审批。用户所说的“字幕 C 轨”如果指剪辑软件可直接叠加的透明字幕，建项时在配置中打开 [透明字幕独立交付](references/submission-contracts-v2.md#选配透明字幕-mov)，保留 SRT，勿重复启用额外 C 解释层。

状态文件、阶段收据和命令参数见 [state-schema.md](references/state-schema.md)。

## 工作路径硬流程

新一期必须通过 `workflow.py init` 建目录，并传稳定的 `--episode-key`（例如 `GI71_EP004`）；默认 v2 模板自动冻结 `workspace_paths.json`。每个模块写文件前读取[统一目录与素材规范](references/workspace-layout.md)，通过 `workspace_layout.py resolve/new-version` 取得阶段与版本路径。禁止在顶层临时创建带日期或 `_v3` 的阶段目录，禁止把模型 attempts、转码块和全量抽帧放进 iCloud 项目或永久原片库。

共用原片在 `~/Documents/视频工作区/02_素材库/00_原始素材库` 登记，临时处理按项目编号进入 `~/Documents/视频工作区/03_制作缓存/<episode_key>`；固定参考仍按原规则使用原件或同 SHA 副本。用户明确指定原片存放位置时登记实际路径，不擅自搬迁。

本地大文件统一归属 `~/Documents/视频工作区`。已配置 `00_管理/storage_roots.json` 时，初始化、路径解析与检查会核验兼容链接及散落目录；失败先修路径，不另建一个 Scratch 绕过。每期写入前运行 `workspace_layout.py doctor`，大范围整理另运行 `audit_storage_layout.py`。迁移后旧绝对路径只作兼容入口，新配置写实际统一路径。已有冻结路径契约保持原字节，不能为了改目录伪造审批或批量重写 SHA。

总控对新项目产物的所属目录与 `vNNN` 层做登记检查，路径契约被修改时阻断继续；状态保存后自动刷新 `00_开始这里.md` 与交付索引。接续时先看这一入口，再核对唯一权威，不能按“最终版”或时间戳猜测。旧期可用 `adopt` 补统一工作台，原状态、审批与文件保持原位；导航不授予迁移、覆盖或清理权限。

新项目必须执行 [v2 提交、审批与交付硬流程](references/submission-contracts-v2.md)。`production_contract_version=2` 的稿件、配音、素材容量和 A 轨提交均须绑定真实审校收据；总控会复算全片复用并核验嵌套证据。旧项目的冻结 v1 规则保持有效；不能为通过新门禁而篡改旧项目，也不能给新项目选择 v1 来规避检查。迁移必须是独立、有明确范围的工作。

## 现有项目的素材与案例检索

进入第七步或第八步时，先按[制作检索与画面复核](references/production-library.md)查现有素材和同类案例。使用已配置的 foxjiu_production 只读 MCP，或等价的 `workflow.py library` 命令。已建库时，本期素材冻结、配画、整合通过后和封存后自动刷新索引。刷新异常单独报告，按需重建。没有本地索引时继续走原有素材与审片流程。

选镜时对关键转场的候选比较运镜、视觉重心和光色。配画时按口播设计合影运镜、设定演示和关系变化。详见[镜头衔接、调色与动态演示](references/cine.md)。

## 十三阶段

1. 项目初始化
2. 研究与素材侦察
3. 稿件制作
4. 稿件审批
5. 配音制作
6. 最终字幕
7. 素材冻结
8. A/B/C 逐字幕配画与 BGM
9. 720p 整合终审
10. 2K60 正式渲染
11. 按交付模式整合或打包独立分轨
12. 六稿封面与多尺寸
13. 交付封存

完整依赖、阶段门禁和失效图见 [workflow-contract.md](references/workflow-contract.md)。

## 工作规则

### 后续狐久项目的固定制作要求（2026-10-14）

- **B/C 默认版式**：新制作采用[简化证据与居中解释规范](../zhangyanfa-track-design/references/foxjiu-evidence-card-style.md)，B 用证据图片＋红框＋必要短说明；关键字幕原句居中并标红，替代独立 C，禁止上下重复字幕，不加附属小字。初始化随 house style 冻结样式引用，旧项目的冻结版式不自动替换。
- **透明分轨**：新项目 B 默认 `alpha`、C 默认 `disabled`；历史或明确启用 C 时才用 `alpha`；交付真实透明独立轨，按[透明交付规则](../zhangyanfa-track-renderer/references/alpha-delivery.md)核对编码、alpha 与实际叠加。不把旧绿幕参数照搬进新计划，不以黑底/棋盘格烘焙视频冒充透明。
- **多曲配乐**：每个 BGM 选项是一整套按章节推进的多曲编排，默认 3–5 首不同作品、至少两处换曲，全部曲目及切换先展示再选。新发现计划采用 `bgm_discovery_v2` 并通过配乐模块的章节检查；选定后制作同一编排的全长母带，不退回单曲循环。
- **首次送审前的语言检查**：稿件必须执行[反欧化逐句改写](../game-lore-script/references/traditional-chinese.md#反欧化逐句改写与首次送审)，保留实际改句记录并复核上下文。不能把用户再次提出“优化措词”当成常规制作步骤。

这些要求约束新制作与后续返修，不改写已封存项目的文件、SHA 或审批。用户本次明确指定不同交付或编排时按其要求登记，不自行用“兼容性”“主曲合适”取消上述要求。

第七、八步按[按本期需求补源](../game-footage-ingest-index/references/demand-driven-production.md)共用选镜草案与需求队列，提前处理开头、关键原文和稀缺镜头；容量证书是当前草案的派生检查，不另造一套仅凑时长的分配。保存实际工具/分项耗时，不以多轮进度报告代替完成已授权工作。该改进不改已冻结切镜、配音、字幕或审批要求。

每个模块开始前读取当前 `authority_bundle.json`。模块完成后生成实际文件和一份可注册产物；总控重新计算文件 SHA-256，不接受模块自报哈希。

只可向当前阶段注册产物：

```bash
python3 scripts/workflow.py register --root PROJECT_ROOT \
  --stage 08_track_design --role a_review --path PATH \
  --meta-json '{"cue_count":260,"identity_error_count":0,"semantic_coverage_pass":true,"unexplained_boundary_reuse_count":0,"selected_segments_sha256":"ACTUAL_SHA","submission_review":{"path":"08_配画与BGM/v001/A/submission_review.json","sha256":"ACTUAL_REPORT_SHA"}}'
```

需要人工判断的产物必须在真实展示后按角色记录决定；同一回复可以批准多个已经展示的产物，使用 `approve-batch` 一次登记，不拆成多轮问答。v2 单项登记示例：

```bash
python3 scripts/workflow.py approve --root PROJECT_ROOT \
  --role a_review --shown-at ISO_TIME --presentation approvals/presentations/a_v001.json \
  --quote 'A通过' --scope '当前A轨'
```

A、B、C、BGM 分别绑定审批对象；任何一项通过都不能替代其他项。v2 第八步批准 `bgm_review` 试听，第九步登记由该选择派生的 `bgm_master` 并放入全长整合代理，不额外要求一次同内容选曲审批。全长代理、实际交付、六稿选择与各画幅同样绑定已展示文件；字节完全相同的交付副本可沿用真实展示证据，新画幅不能预批准。

720p 整合代理通过后，将正式渲染授权绑定同一 proxy SHA、当前权威和交付规格。若展示时已明确下一步是按冻结规格正式渲染，用户回复“审核通过，进入下一步”可以同时作为该上下文的授权；使用原展示收据登记，不能逼用户重复说“2K60”。明确授权也可直接登记：

```bash
python3 scripts/workflow.py authorize-render --root PROJECT_ROOT \
  --shown-at ISO_TIME --presentation approvals/presentations/proxy_v001.json \
  --quote '现在可以进入2K60正式渲染' \
  --scope '当前720整合代理对应的正式分轨渲染'
```

没有明确审批对象和已展示下一步的“继续”或“开始”，不能生成审批记录。

当前阶段满足门禁后才能推进：

```bash
python3 scripts/workflow.py advance --root PROJECT_ROOT
```

没有 `--force`。`开始制作`、`继续`、`开始渲染`等工作授权，以及`不通过`、`未批准`、`还没确认`等否定决定，都不能登记为审批；审批原话必须明确表示通过、批准、确认最终版、选定候选或给出明确的 BGM 选择。warning 可在用户看片后接受；hard blocker 不可豁免。仍绑定相同输入的旧母版可以复用，但仍要经过阶段检查，不能直接跳过阶段。

## 唯一权威

每期只有一份当前脚本、一份独立口播母带和一份最终 SRT。它们只记录在 `authority_bundle.json`。

狐久的字幕默认以用户交来的“初版字幕”定轴：先由 `subtitle-timeline` 保存独立 `user_timing_lock.json`，再只修字幕词面。时间锁不冒充最终字幕或配音发布审批。后续最终 SRT、A/B/C、BGM、审核代理与渲染均须继承该锁并校验所有 cue 时间，不能只比较总时长；文件名“最终版”不自动替换时间权威。只有用户明确改用新版时间或删段才建立有原话、旧锁引用的新时间锁。执行方法见 [初版字幕时间轴锁定](../subtitle-timeline/references/authority.md#初版字幕时间轴锁定)。

`CURRENT.json` 只指出当前阶段及请求契约、权威、审批账和交付清单的位置，不保存第二套产物详情。当前下游文件只记录在 `deliverables.json`。人工决定只追加到 `approvals/approval_ledger.jsonl`。

脚本、口播、字幕或其他上游文件发生变化时，先运行 `invalidate`，再注册新版。不得直接覆盖已批准文件后继续生产：

```bash
python3 scripts/workflow.py invalidate --root PROJECT_ROOT \
  --role bgm_master --reason '用户改选BGM'
```

总控按照真实依赖传播失效。例如仅更换 BGM 时，A/B/C 正式母版仍可复用，但整合代理和最终成片必须重做。

用户批准剪掉整段时，先由字幕模块保存剪辑决定表和唯一有效时钟，再让所有下游读取同一结果。不得让配音、BGM、A/B/C 各自计算删段。完成一次修改后先列实际受影响对象与范围；保留未变产物的既有批准，不扩大重审。每次用户回复可连续推进所有已满足门禁的步骤，遇到新的、尚未展示且必须由用户判断的产物才停止。

流程可按研究/稿件、配音、最终字幕、A/B/C与选曲、整片审看、封面与交付组织展示，十三阶段仍保留。不能承诺固定六次回复，也不能把后续尚未生成的文件预先记成通过。监控、低内存与增量检查按 [v2 硬流程](references/submission-contracts-v2.md) 执行。

## 模块路由

- 研究、论证、传统中文和口播稿：`game-lore-script`
- 素材获取、OCR/ASR 和镜头库：`game-footage-ingest-index`
- 配音生成与母带：`voxcpm-batch-dubbing`；狐久声线必须遵守该模块的「固定声线参考」及启动校验，不得自行从往期母带挑选参考。完整配音整合后必须执行该模块的[停顿检查与修复](../voxcpm-batch-dubbing/references/pause-repair.md)，再做最终QA、整篇试听与字幕交接；拼接完成不等于此步完成。
- 最终字幕与整数帧时钟：`subtitle-timeline`
- A/B/C 设计、逐字幕选片和身份核验：`zhangyanfa-track-design`
- BGM 候选、避让和混音：`zhangyanfa-score-and-mix`
- 720p、2K60、安全渲染和最终整合：`zhangyanfa-track-renderer`
- 六稿封面、选稿和多尺寸：`zhangyanfa-cover-production`

只有进入对应阶段时才加载对应模块。

## 封存

第十三阶段运行：

```bash
python3 scripts/workflow.py seal --root PROJECT_ROOT
```

只有前十二阶段仍有效、要求的实际文件和审批仍匹配 SHA，才能变为 `sealed`。`integrated` 要求 `final_video`；`independent_tracks` 要求 `split_delivery` 与其 QA，不强求不存在的整合成片；`both` 要求两者。独立分轨打包后可先制作封面，封存前将已展示的交付包确认与各封面决定一起登记。用户说“这期结束了”时核对实际展示范围后执行合法封存，不再靠项目私有 adapter 跳过门禁。

封存不自动删除任何文件。需要整理缓存或旧代理时再读取 [storage-lifecycle.md](references/storage-lifecycle.md)。
