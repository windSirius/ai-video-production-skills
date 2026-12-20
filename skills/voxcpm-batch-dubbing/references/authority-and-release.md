# 音频权威与发布

## 正典与代理

`canonical_text` 是观众最终应当听到的文字；`generation_text` 只解决合成器读音。ASR 与 alias 都是诊断工具，不能改变官方专名。

机器词面检查允许两种结论：完全匹配，或存在由第二识别器/定点人工试听明确裁决的识别歧义。alias 必须逐条写入绑定当前 canonical/ASR SHA 的证据收据，记录证据类型、引用、审核人、时间和 `recognition_ambiguity` 结论；不得用宽泛替换 map 把真正的错字、多字或漏字洗成 PASS。

## 任何修改都会失效

再生成、替词拼接、接缝修复、触及语音的淡化、响度标准化和重新装配都会改变母带权威。实际输出必须重新计算 SHA，并重新完成全文词面、接缝和信号检查。母带变化以后，旧人工试听批准也随之失效。

## 状态含义

- `machine_verified`：实际母带的机器检查通过；
- `awaiting_human_audition`：等待完整 1× 人工试听，不能交给最终字幕；
- `released`：机器检查通过，人工批准绑定同一母带 SHA；
- `repair_required`：有未解决问题，必须修复并重新检查。

`audio_manifest.json` 保存机器权威和状态历史；`voice_release.json` 保存用户或授权审听人的审批引用、审听时间和已批准母带 SHA。只有两者一致时 `release_ready=true`。

## 最小机器检查

实际母带必须完成：完整解码、格式一致、合理时长、响度与峰值、全文顺序覆盖、零未解释插入/替换/删除、专名热点、最后一句与最后一字、全部接缝边界。单独片段通过不能代替母带通过。

## 持续试听的上下文确认

`human_audition_v1` 可使用 `speed_confirmation_basis: contextual_requested_1x`：保留 `full_speed_1x_audition:true` 表示上下文确认，另记 `speed_repeated_in_approval:false`，不得伪装为用户逐字重述。`audition_context` 绑定 `contextual_full_audition_v1` JSON，其 `conversation_capture` 引用保存的真实会话消息；`speed_request`、`master_presentation`、`full_approval` 均含 `message_id/timestamp/quote`。记录当前 `master_sha256/canonical_sha256`，并填写 `complete_master_scope_reviewed:true` 和具体 `scope_review_notes`。

校验要求先有 1× 完整试听请求，再展示当前母带路径，最后才有“配音听完没问题”等完整通过；三条消息必须在保存的原文中逐字存在且顺序正确。母带更新后必须有新版展示与全篇通过，旧局部通过不适用。若语义实际不明，不能凭字段把它变成完整批准。

已有双识别器仍有专名或同音差异，而用户在这些问题已披露后完整听过并确认当前母带时，可将 `machine_checks.lexical/pronunciation` 分别记为 `human_adjudicated`，保留自动检查的不确定性。`human_adjudication` 绑定该完整试听收据；`recognition_review` 绑定当前两项 SHA、原始 ASR 收据和审查说明，状态为 `human_accepted_recognition_ambiguities`，并写 `machine_zero_error_claimed:false`。信号、接缝和整篇解码仍必须通过，确定的漏字、多字或错误不能由含糊的“继续”覆盖；不得制造自由 alias 或把人审结果伪装成机器零误差。

## 已批准母带的定点修订

用户已经完整通过旧母带，随后明确授权局部改词，并实际听过和批准包含接缝的修订片段时，可用 `approved_local_patch_v1` 保存这一组合审批。它不等于重新完整试听新母带：新 `human_audition_v1` 必须写 `approval_basis: approved_components_pcm_exact`，且 `full_speed_1x_audition`、`complete_master_audition` 均为 false。

`audio_release_state.py` 调用 `approved_patch_validation.py`，核验旧母带完整试听收据、用户改词原话、新旧正典差异、修订片段真实展示及随后通过的原始消息。旧母带、修订片段、新母带须具有完全相同的 PCM 格式，且总样本数不变；按 `review_origin_sample` 比较试听片段全区间与新母带，并逐样本核对片段以外的新旧母带。任何不一致都不能沿用审批。保留原始诊断与局部 ASR 的覆盖关系，不把沿用证据伪装成重新运行的全篇 ASR。

这只适用于已获明确授权且已实际局部试听通过的修订，不自动批准新增内容、整篇调速、全局响度修改或未经试听的接缝。实际新母带仍须重新完整解码并完成信号、时钟和修订接缝核验；状态仍经 machine_verified、awaiting_human_audition、released 顺序登记。
