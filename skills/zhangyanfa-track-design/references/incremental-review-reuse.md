# 减少重复审核：按需留证，按变化补查

适用于同一录屏镜头在多句旁白、多轮返修或后续项目中反复出现。目标是减少重复辨认与找图，不减少当前用途、连续动作、实际叠加和用户审批的责任。

## 工作顺序

1. **先冻结问题，再组织候选。** 沿用本期旁白、cue、时间和候选预算。将同一物理镜头的候选槽位分组，在一个审看包中展示来源证据及其服务的所有旁白；每句仍有独立用途判断。不同取用区间或不同裁切不得合并成“同一已审范围”。
2. **首次审看时顺手留证。** 通过摄入工具自动写来源 SHA、实际 PTS、区间、证明帧和视图配置；审看者只补人物/物件、可见状态、必要原句及观察局限。已在看片时确认的信息不要另起一次建档作业。优先记录重复候选、最终选用、关键原文和易混淆人物；不要求先把整个素材库复审一遍。一次性、明显无关的候选可以只保留本次拒绝记录。
3. **再次使用只补审用途。** 读取来源事实，结合这次确切旁白、前后语境、证据职责和画面处理判断 direct/context/symbolic。原句相似不等于事件相同；说话者不等于可见人物。候选拒绝也保留理由，但“这句不适合”不能升级成“这个镜头永远不能用”。
4. **只有相关变化才补查。** 来源变动查来源，用途变动查用途；提高动作/水印要求时加深动态审看。新事实与旧记录矛盾时先纠错、隔离旧断言，再重审受影响用途，不同时把两份互相冲突的记录当作可信事实。
5. **最终仍审选定结果。** 检查选定时长、动作连续、镜头之间的关系、全片复用、字幕/卡片可读性和实际合成。候选内容匹配不是整段时长覆盖，更不是最终输出通过。保留固定 WebUI 和现有用户审批流程。

## 两种记录，四种处理

来源事实使用 ingest 的 `verified_fact_cache.py`，同时记录核实时适用的 `correction_revision`：对当前原片 SHA 与区间重叠的身份纠错条目求稳定哈希。没有纠错时也明确记录空列表哈希；未知历史版本不能自行补成“已检查”。纠错依赖与事实内容、证据文件 SHA 一起进入版本绑定，旧事实不原地覆盖。

当前用途记录必须包含项目、确切文字、cue、起止帧、必需条件、direct/context/symbolic、前后叙事语境、裁切/速度/叠加处理和检查责任。由实际审看者写理由和 match/mismatch/uncertain；模型排序分、缓存命中与检索标签都不能代签。

| 变化 | 处理 |
|---|---|
| 来源事实有效，但旁白、项目、前后语境、证据职责或画面处理改变 | 保留来源事实，重审当前用途；必要时回看原图 |
| 原片 SHA、精确取用范围、证明帧、审看裁切或相关身份纠错改变 | 重新核实受影响来源，并重新判断用途 |
| 从三帧可见状态提高到完整动作、连续变化或无短暂水印 | 增加相应范围的动态审看，不能用三帧缓存升级证明力 |
| 所有绑定及证据均未变，仅中断后续跑 | 可恢复同一个内部语义决定，包含原拒绝；不产生新的用户审批或成片质量结论 |

uncertain、冲突记录、缺失字段和缺失证据都不自动放行。只剪短旧镜头也按新区间处理，不推定旧范围里的事实在任意子区间均成立。镜头相同但周围论述改变时，需要重新判断是否会形成误导性的因果关系。

## 工具

`scripts/review_reuse_plan.py` 只负责依赖检查、分组和待审清单，不做自动语义判定。

```bash
python scripts/review_reuse_plan.py --requests /absolute/requests.json --corrections /absolute/current_corrections.json --previous /absolute/internal_use_receipts.json --out /absolute/new_review_plan.json
```

`--previous` 可省略。必须从当前权威纠错账本读取 `--corrections`，不能复制旧收据的版本号冒充当前状态。账本为 `{"entries": [...]}`；条目沿用 source_sha256、safe_in_s、safe_out_s、subject、identity_review_receipt_sha256。确实检查过不存在纠错，才提供空 entries。工具按原片及重叠区间计算有效版本；无关镜头的纠错不会让全库失效。

请求数组每项：

```text
request_id fact_path fact_sha256 correction_revision
source_sha256 source_in source_out view_config required_scope
binding {
  project_id text cue_ids start_frame end_frame
  relation claim_type requirements context_before context_after
  treatment {crop, speed, overlays, ...} checks
}
```

- `required_scope`：sampled_frames / dense_temporal_sequence / continuous_clip。`checks` 为 identity、visible_state、quote、complete_action、watermark_clearance 中实际需要的项目；后两项至少要求连续动态观察。描述字段不能替代明确的检查责任。
- `fact_sha256` 绑定完整事实文件；证明帧逐文件验证。同一批次相同事实只验证一次，避免重复读取。原片 SHA 来自可信摄入/冻结清单；工具不会为了查缓存下载或重新哈希整部云端原片，也不替代正式用片前的源文件核验。
- `make_receipt(...)` 保存**已实际完成**的内部用途决定，自动生成精确绑定；它只序列化审看者给出的结论，不替代审看。新旁白/新项目永远有新的用途键。完全相同的断点续跑可以恢复原记录；未知或互相冲突的决定继续待审。
- 输出 route 为 current_use_review、source_review_and_use、deepen_source_and_use、resume_same_internal_decision 或 invalid_request。不会输出生产 PASS；user_approval 和 production_clearance 始终为 false。按原有 `audit_semantic_receipts.py` 和最终提交契约继续。
- 这是一致性工具，不是不可伪造的签名系统，也无法发现审看者把错误判断写成 verified。身份难例和关键证据仍应直接回看。

## 有条件推广，不把局部计时当成全流程收益

2026-10-18 本机用同一段62.537秒真实旁白、12单元、每单元3候选对照：36候选来自19个独立镜头。逐单元候选审看约57秒；预先给全部镜头建立详细事实约97秒，再判断用途约21秒，首次合计约119秒，反而更慢。已有事实后的用途审看约21秒，36项判断与本轮基线一致，4处未匹配仍保留。

因此采用**按需留证与精确失效检查**，不采用“每次先完整建档”的硬流程。首次轻量留证的端到端成本尚未独立验证；后续比较要把留证、验证和补查时间都计入。上述样本同一审看者且非盲测，其中一组计时受上下文压缩中断，保留原记录后重测；不能据此承诺固定提速比例或成片错误率。15类依赖变更实测及单元测试验证了路由边界，不证明自动理解画面。
