# 配乐选择与混音政策

## 章节字段

```text
chapter start_frame end_frame rhetorical_job mood energy instrumentation
candidate_id source_mode vocal_content duck_ranges transition_reason
```

章节边界来自论证与情绪变化，不来自视觉切点数量。

## 可比较候选

默认四套 A–D 多曲候选。使用同一旁白 SHA、同一组试听时间窗和可比较的基准响度，避免把音量差误判成情绪优劣。各套的换曲方式可按音乐差异设计，不能为“条件一致”强迫所有曲子采用同一种淡化。候选应体现真正不同的情绪或配器方向，而不是只换同一首曲子的起点。

四个 audition mix 的文件 SHA 必须互不相同；还要按[曲库与去重规则](library-and-diversity.md)核验原曲作品身份和近几期复用，改变混音 SHA 不等于新曲。章节区间必须首段从 0 开始、相邻首尾相接、末段等于目标帧数，并逐段写所选 `candidate_id`。

## 多曲编排字段与切换审听

新 `bgm_discovery.json` 使用 `schema: bgm_discovery_v2`，顶层 `target_frame_count` 取冻结帧契约。每个候选在原有 `lead_track_id`、`track_ids` 外增加 `score_sections`：

```json
{
  "start_frame": 0,
  "end_frame": 1800,
  "track_id": "catalog_track_id",
  "job": "用稀疏脉冲承接开场疑问",
  "energy": "克制，给旁白留出空间",
  "transition": {"kind": "fade_in", "duration_frames": 30, "reason": "在第一问后进入音乐"}
}
```

示例是一段，不是完整方案。实际各段必须从零连续覆盖到本期目标帧；同一方案所有 `track_ids` 都须在编排中真实使用。原则上每套 3–5 首不同作品、至少两次换曲；按 `composition_id` 统计，版本不增加作品数。换曲处记录 `transition.kind`（crossfade、silence、hard_cut 等）、`duration_frames` 与原因；内部渐变也记录在自动化中。`score_sections` 是不重叠的叙事区间，真正交叉淡化的入出曲重叠另外写在混音计划，不能以章节相接代替实际淡化。

用户本次明确要求单曲或少曲时，可附 `multi_track_exception`，写准确 `user_quote` 和 `reason`。编辑者自己的“无需多曲”不能冒充用户要求。机器仅验证字段与作品身份，不能证明所填原话真实或听感通过。

试听必须让用户听到每首拟用曲及每处换曲前后。用同一组旁白窗口比较各套；若切换点不同，取各套切换窗口的并集，窗口之间标明原时间码。网页保持固定框架，可分段播放，但不能只播放主曲开头就提交整套方案。实际 manifest 的 checkpoints 应覆盖全部源曲；单纯把曲目写进 source_ids 不等于已经展示。

完成后检查：开场、密集引文、论点转折与结尾是否有可听出的变化；两首曲重叠是否冲突；下一首是否抢掉旁白重点；乐句和尾响是否自然。交叉淡化通常可先试 1–3 秒，但不作为固定长度，清晰的节拍断点也可硬切，确需停顿则留白。全长母带仍需按同一时钟完成最终整片审听。

## 来源

- `local_library`：源文件必须存在于用户批准的曲库根目录并记录 SHA。
- `generated_score`：记录服务/模型、提示词或其 SHA、生成时间、原始文件和 SHA。

不得把生成来源伪装成本地曲库，也不得把临时 URL 当长期源文件。

## 歌词

有歌词不自动淘汰，但要记录语言、含义摘要、叙事职责、与旁白重叠范围和混音策略。歌词与结论冲突、暗示未经证实关系、像角色台词或遮蔽关键论证时淘汰。

## 混音与试听

按[开场试听与反馈迭代](opening-preferences.md)辨认值得保留的主音型。比如后入的鼓声盖住问句，可以保留前奏，让鼓声避开问句的重音。开场和正文可以分别选曲，按本期口播与乐句决定入点、留白和衔接。

先保证旁白清楚，再判断音乐丰满度。house style 的 `0 dB` 旁白和 `-20 dB` BGM只是剪映起点；按实际母带做 duck。至少试听钩子、最密集证据、情绪转折与结尾。最终导出前不声称最终 LUFS/TP。
