---
name: zhangyanfa-track-design
description: 在最终 SRT 和整数帧时钟冻结后，为每条字幕设计并审核 A/B/C 轨画面，执行本期约定的换镜节奏、语义匹配、人物身份核验、复用控制和分轨审批。用于 A轨逐句配画、B轨证据图片、关键字幕居中标红、历史C轨或画面返修；不负责下载素材、选BGM或正式渲染。
---

# 障眼法 A/B/C 轨设计

本模块只做编辑决定和可见审核，不把候选数量当成质量，也不在字幕、素材与配音尚未冻结时提前制作正式轨道。

## 工作路径

先读取本期 `workspace_paths.json`，遵守[统一目录与素材规范](../zhangyanfa-video-production/references/workspace-layout.md)。计划、A/B/C决定、BGM引用和固定WebUI的数据放 `tracks/vNNN`，其内按 A/B/C/BGM 分区；不要在顶层创建 `08_逐字幕配画_v3`。大代理走本期缓存，通过的审片文件放 `review/vNNN`。 所有新版本先分配目录，再写文件；不自行发明另一套阶段路径。旧期 `legacy_indexed` 工作台用于导航，不视作新生产目录或新的审批权威。

## 前提

- `authority_bundle.json` 指向唯一最终配音和最终 SRT；
- `timing_contract.json` 已冻结整数帧时钟；
- 采用用户初版字幕时间基线时还须核验 `user_timing_lock.json`：最终 SRT 逐条继承用户初版字幕的时间基线，先运行 `subtitle-timeline/scripts/user_timing_lock.py check`。A/B/C 计划引用同一锁与帧契约，不因选镜、证据卡停留或跨字幕镜头而移动字幕边界；经用户明确批准的换轴须有 supersedes 记录。
- source manifest、镜头索引、人物库、权限表与 P0 覆盖有效；
- 总控已把 house style 快照写入本期 request contract。

缺少上述任一项时，只能继续素材侦察，不能标记轨道完成。

## 配画前查案例，送审前查实帧

按[制作检索与画面复核](../zhangyanfa-video-production/references/production-library.md)，先用 `search_cases` 查同类已核案例和返修原因，结合当前口播决定构图。对选镜用 `preview_frames` 核关键动作；在真实合成预览上用 `inspect_visual` 检查四角、人物、字幕描边和原文红框。把逐句口播与各自停留时刻的原文配对，切换前后分开检查。已绑定的旧期有聚焦表时可用 `check_focus_sequence`。机器存疑处回看原画，辅助检查不更改门禁、时钟或审批。

在语义匹配的候选中用 analyze_sequence 检查关键切镜。需要看懂动作顺序、数量、分支或关系变化时，先按口播做[运镜与动态演示分镜](../zhangyanfa-video-production/references/cine.md)，再与原始证据和字幕叠看。

## 轨道职责

- **A轨**：全屏游戏画面、官方 PV/CG 或剧情过场，承担人物、行动、地点与情绪；禁止用制作方文字卡代替画面。默认不烧口播字幕，保留原生游戏/PV/UI 文字；水印、黑场和遮挡先实际检查，优先换成干净来源，不用裁切破坏叙事主体。
- **B轨**：简化的证据图片＋源图定位红框＋短说明；需要对读时并排两张证据图。
- **关键字幕**：新项目默认用当前字幕原句的居中与关键词标红承担解释强调，同句只显示一次；不启用独立 C 轨。B 仍独立透明交付，历史启用 C 的工程按原契约保留。

读取 [matching-and-cut-policy.md](references/matching-and-cut-policy.md) 设计 A 轨；需要 B/C、证据卡、绿幕或 alpha 时读取 [auxiliary-track-grammar.md](references/auxiliary-track-grammar.md)。

狐久新制作默认采用[简化证据与居中解释规范](references/foxjiu-evidence-card-style.md)：取消卡片底板、装饰外框和附加小字，B 轨突出证据与红框，关键字幕直接居中并标红原句关键词，不叠加独立 C 主句。后续开头关键句全部居中，重点问句优先居中；关键词标红、略放大，整句缓慢渐显。短句优先单行、长句合理两行，B 出场时协调字幕回到底部；按该规范内已批准参数保留清晰阅读时间，不改原音频和字幕时钟。制作方文字仍用简体文悦新青年体 J W8；来源保存在审核记录，推测语气融入主句。该规范替代旧考据卡默认值，不追改已冻结工程。

涉及《哈姆雷特》等文学、神话、历史原文证据时，必须读取并执行[原文截图优先规则](references/foxjiu-primary-text-evidence.md)：B 轨尽可能展示可核对的原文原句截图，配关键句红框、简体译文或解释，出处保存在证据记录；不能只给作者转述或人物配图。确实不可得时记录检索与降级理由，使用来源可查、主说明写明转录性质的可靠原文转录，不新增同类许可询问。送审前逐项核对原句、来源、截图真实性及在实际 A 上的可读性。

## 视觉增强与论证呈现

用户要求提升画面表达，或采用动态证据、对读、推导图、景别变化、物件跟踪时，读取[视觉增强与证据边界](references/visual-enhancement-evidence.md)。让形式服务具体论证，保持原文真实性、推断等级和实际目标位置；这些增强不替代本 skill 的固定审核、轨道职责及复用检查。

动态事件双窗、原文接续对读及 B 出场时的 A 轻度模糊，沿用上述样式规范的已批准方法；避免抽象“条件变化图解”。 布局按内容选择，按[共同版式要求](references/foxjiu-evidence-card-style.md#共同版式与交付)统一同组元素的可见尺寸、对齐线、间距和动态图文归属；已通过样例不是唯一模板。

## 换镜节奏与回扣

按本期冻结约定执行。明确选用 `semantic_hold` 后，允许在读原文、完整动作时延续背景，遇到论点、人物行动或视角变化再换镜。保留逐 cue 计划及逐句证据焦点。仅此模式可给 `scripts/audit_track_plan.py` 加 `--cut-policy semantic_hold`，给 `scripts/audit_global_reuse.py` 加 `--allow-contiguous-holds`，将连续时间线上同母源、同镜头组向前播放的片段计作一次展示。后续再出现仍计回扣。例外只绑定本期实际选镜。

按[原文对读与动效检查](references/overlay-checks.md)核对人脸、红框、连线、字幕和透明交付。

默认 `cut_policy=per_caption_refresh`：

- 每个 cue 起点必须开始新的 `shot_id`，切点等于该 cue 的 `start_frame`；
- 可以继续使用同一 source，但必须是不同且不重叠的真实镜头、反应、动作或景别；
- 仅缩放、裁切、调色或回放同一画面不算换镜；
- 连续表演确实不能切时，写 `continuity_override`，列出边界、理由、连续 source range 与用户审批 ID。未经审批的 override 为阻断项。

计划统一为 TSV；唯一键是 `(track, cue_id)`，因此同一 cue 可以同时有 A/B/C 行。每轨独立检查输出时序，跨轨重叠合法；A 轨必须覆盖最终 SRT 的每个 cue，在逐条模式下还必须在每个字幕边界刷新。A 行的 `shot_id`、`source_id`、`source_in/out` 与 `visual_family_id` 必须和冻结 shot index 一致；同一 `visual_family_id` 换 ID、裁切或缩放仍视为复用。

## 人物身份硬门

字幕点名人物、人物组合、武器或关键证物时，承担该直接展示任务的所选范围必须有独立 proof；同一镜头组内另有明确标注的动作类比或环境任务时，按实际出镜身份核对，不要求每个子镜头都包含整句点名的主体：

```text
cue_id track canonical_identity candidate_id source_id source_in source_out
head_frame head_sha256 head_source_time mid_frame mid_sha256 mid_source_time
tail_frame tail_sha256 tail_source_time identity_basis visible_features
confusables_checked identity_verdict reviewer review_status
```

头/中/尾证明帧都要绑定 SHA 与所选 source range 内的时间；`candidate_id`、source 与范围必须和计划精确一致，`identity_basis=visible_character_features`，且 reviewer/status 通过。画面中的字幕、OCR、对白或名字文字不能证明镜头里的人是谁。象征替代必须写 `symbolic_not_identity`，不能计入人物命中。

## 候选策略

先接续素材阶段的同一选镜草案，按[按本期需求补源](../game-footage-ingest-index/references/demand-driven-production.md)检查真实叙事职责与未决项；容量分配不可只是章节/时长占位，也不在本阶段另建一套全量分配。沿用父版本 SHA，只对变动项补核和再取帧；最终全片审核照常执行。

新 A 轨或语义返修先执行[先约束、再共同选镜](references/constraint-first-sequence-selection.md)：把整句拆成可由一组镜头共同承担的语义任务，按任务分配时长后筛选候选；优先用语意转折和完整动作组织节奏，对明确的动作突变核对配音关键词与源视频 PTS。象征用途与直接展示分开核对，不默认给每句制作只有微小切点差别的多版送审。检索可按叙事单元合并，输出仍遵守本期逐 cue 时钟与切镜授权。辅助规划器仅产出提案和待核队列，不替代实际审看或审批。

- 普通且身份明确的 cue 保留已选镜头和必要 fallback，不再固定建立 8–12 个候选。
- 人物、P0、直接引文、高风险、低置信或用户点名行才要求 A/B/C 比较与头/中/尾证明。
- 狐久明确指定用 B 卡，或按[缺画面转 B 规则](../game-footage-ingest-index/references/foxjiu-missing-footage-fallback.md)确认原画面找不到时，将直接证据责任转 B，纯文字仅限确实无画面且需要解释的条目，无需重复申请同种替代许可。A 使用相关游戏环境或反应镜头并注明上下文用途；身份核验只检查 A 实际宣称出现的人物，不把已转 B 的原生事件当成未解决的 A 身份命中任务。保留 A 全时长、切镜与复用检查，卡片不烘进 A；文字未核或上下文无关的真实缺口仍须解决。

## 分轨审核

新生成或返修 A 轨按[逐段语义收据](references/semantic-review-receipts.md)把当前旁白、选用区间和实际审看证据绑定，再运行 `audit_semantic_receipts.py` 派生汇总结论。未核实明细不得被总表 PASS 掩盖；原始观察可跨期复用，新旁白的用途判断不能继承；对反复审核或中断续跑，按[按需留证与变化补查](references/incremental-review-reuse.md)检查精确依赖，恢复完全未变的内部记录并只补查变化项，不生成新的用户审批。连续镜头共同表达事件时核对动作阶段完整性，仍遵守本期字幕时间锁与切镜审批。

首次送审前必须完成两轮内部检查，返修后对实际新版重跑：

1. 逐句检查人物/地点/事件/动作、画面与口播因果、头中尾黑场、水印遮挡、证明帧和字幕边界。B/C 需在实际 A 画面上检查可读性和遮挡，不能只看孤立卡片。
2. 在全部选镜完成后检查全片：按物理镜头、原片区间和近似构图归组；裁切、缩放、调色、改 ID、另存文件不产生新镜头。运行 `audit_global_reuse.py --max-groups 4 --max-occurrences 2`，通常最多 4 组有叙事理由的回扣，每组首次使用加一次回扣。相邻不重复不能代替整片合格；真实近似画面仍须联系表和片段审看，不能只靠不同 source ID。

开头前 10 秒全用 CG/PV/剧情过场，以冻结旁白联播审看。安排多个有新信息的不同镜头，每次切换写清“推进哪条信息、为何在此时切”；不得用单张站桩、连续无关炫技镜头或机械固定镜头数量交差。第三期的 13 镜头不是以后固定配额。

通过后生成 `a_submission_v2`，绑定实际选中镜头表、时钟、冻结旁白、全片近似画面检查、开头叙事审看、B/C 叠加审看及固定 WebUI 文件。按 [v2 契约](../zhangyanfa-video-production/references/submission-contracts-v2.md) 登记；缺收据、复用超标或新版仍沿用旧审核命名空间均不能首次提交为通过。

狐久项目沿用 [固定 WebUI 与整片复用约定](references/foxjiu-review-contract.md)。所有选镜完成后必须审计实际画面的整片复用，最多保留 4 组有意义回扣；审核页沿用 `assets/review-ui-v1` 的布局和交互，只替换项目数据。

只为本期启用的轨道生成审核包；新默认 A/B，关键字幕样式随整合代理审核，不创建空 C 审批。历史或明确启用 C 的项目仍可分别写入：

```text
a_track_review
b_track_review
c_track_review
```

每条审批绑定实际展示文件、SHA、时间和用户原话。一轨资产变化只使该轨审批失效。机器检查不能代替用户对人物、语义、节奏或证据可读性的判断。

## 输出与完成条件

```text
tracks/track_plan.tsv
tracks/A/match_sheet.tsv
tracks/B/plan.tsv
tracks/subtitles/emphasis.json
tracks/C/plan.tsv  # 仅明确启用 C 时
tracks/identity_proof.jsonl
tracks/reuse_qa.json
tracks/review/A/
tracks/review/B/
tracks/review/C/  # 仅明确启用 C 时
```

完成时每个 cue 均有画面决定、刷新决定与匹配理由；所有 P0/人物 proof 通过；无未授权素材、未解释重叠或未批准 continuity override；A/B/C 所需审核均已绑定当前 SHA。

## 脚本

- `scripts/srt_to_track_plan.py`：从最终 SRT 建立逐 cue 模板。
- `scripts/audit_track_plan.py`：以 `(track,cue_id)` 审核 TSV；reviewed 阶段同时读取 shot index、rights ledger、逐轨审核清单/审批账和最终 cue 数。

- `scripts/audit_global_reuse.py`：在全部选镜完成后统计整片物理镜头复用，合并跨文件原片区间与已核验别名；近似画面仍须视觉复核。
- `scripts/render_evidence_cards.py`：仅用于冻结的旧版考据卡返修，仍输出 v1 底板、出处小字和兼容绿幕预览，不用于新默认样式。新版按样式规范构建透明图片/图形/文字层，不能把 v2 样式参数直接交给旧 renderer。
