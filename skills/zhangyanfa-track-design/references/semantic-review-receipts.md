# 从逐段核实记录生成审核结论

配画检索按[剧情定位与核实复用](../../game-footage-ingest-index/references/semantic-retrieval-and-reuse.md)。检索候选不等于选定范围已通过；本节避免“明细待核对、总表却通过”。

## 当前语义单元

原 cue 和时间锁不变。可将相邻 cue 组成同一事件单元，逐项写主体、动作/物件、状态、因果或原文证据职责。具体事件要核对动作与必要对象；抽象情绪可用相关人物、关系、表情、环境与 CG 意象。明确标 `direct / context / symbolic`，不能强迫所有抽象旁白都找字面动作，也不能把情境类比报告成直接证据。

联合比较连续镜头，优先检查动作阶段是否完整、反应是否接得上、人物状态和事件来源是否一致。顺叙段的时序要求只作用于该段；不能一律禁止回忆和有解释的蒙太奇。复用、时长和已批准切镜规则仍按原规范执行。

## 新提交的明细收据

保留现有计划格式，另外规范化导出 `semantic_selected.json`（JSON 数组），每项包含：

```text
segment_id source_path source_sha256 source_in source_out
start_frame end_frame semantic_unit_sha256 review_status
```

`semantic_unit_sha256` 对本段确切旁白文字、cue ID 和必需画面条件的确定性 JSON 求 SHA256；同一源镜头用于另一句旁白时需要新用途判断。

`semantic_receipts.json` 中每项重复上述绑定，另含：

```text
reviewer reviewer_kind reviewed_at review_status
claim_type relation observation_scope visible_facts editorial_reason
evidence[{path,sha256,source_seconds,timestamp_basis,decoder_pts}]
```

- `claim_type`：concrete_event / visible_state / text_evidence / abstract_context。
- `observation_scope`：center_frame / sampled_frames / dense_temporal_sequence / continuous_clip。
- `reviewer_kind`：human / agent_visual_inspection。本地模型的 yes、标签和相似度只能留作 proposal，不作为已核实收据。
- `visible_facts` 只写实际看到的内容，`editorial_reason` 解释它为何适配当前旁白；不能复制一句章节主题给所有镜头。
- 证明帧标明 `timestamp_basis=decoder_pts`，保存实际源 `decoder_pts` 和 `source_seconds`；请求 seek 时间不能替代解码时间。
- 无充分证据保持 unverified；未出现必要物件或动作时 reject 或继续找。不要因时间轴需要填满而给通过。

新生成或返修 A 轨提交前运行：

```bash
python scripts/audit_semantic_receipts.py --selected /absolute/semantic_selected.json --receipts /absolute/semantic_receipts.json --out /absolute/semantic_receipt_audit.json
```

该脚本计算已核实/未核实数量，校验精确绑定和证据文件；需要重验原片时加 `--verify-media`（会读取原片，包括云端文件）。空计划、待核对明细、缺失/变化证据、单帧冒充完整事件都不能输出 PASS。审核总表引用这份报告及其输入 SHA，不能另写常量 `semantic_coverage_pass=true` 覆盖未核实项目。

这是收据一致性检查，不能证明人或模型的语义判断一定正确，也不授予用户审批。旧封存项目不因新增字段被自动改写或撤销历史审批；如果回顾旧项目，只报告记录覆盖缺口，不推断那些镜头从未看过。


候选反复出现或同一审核中断续跑时，使用[按需留证与变化补查](incremental-review-reuse.md)减少重复辨认。其内部记录不替代这里的选定镜头收据与实际成片审核；只允许恢复精确未变的同一用途，新旁白、前后语境和证据责任变化均重新判断。
