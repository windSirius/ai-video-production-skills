---
name: subtitle-timeline
description: "离线建立、修复并冻结旁白字幕与整数帧时钟：区分正典词面、用户断句时间和音频总时钟，管理 provisional → candidate_final → final_frozen 状态，审计SRT并输出帧契约。用于初版字幕、最终版字幕、语义断句、时间轴修复和字幕权威冲突；不操作剪映、不设置字体、不合成视频。"
---

# 字幕与整数帧时间轴

本技能只处理离线文件。它不打开剪映、不导入媒体、不设置字幕样式，也不把字幕放上视频轨道。

## 工作路径

先读取本期 `workspace_paths.json`，遵守[统一目录与素材规范](../zhangyanfa-video-production/references/workspace-layout.md)。用户原始SRT先保存在 `input`，候选/最终SRT、剪辑决定、有效时钟和发布依据放 `subtitle/vNNN`；不在项目根目录新增多个“最终版”。保留用户原件，注册的是精确匹配的实际版本。 所有新版本先分配目录，再写文件；不自行发明另一套阶段路径。旧期 `legacy_indexed` 工作台用于导航，不视作新生产目录或新的审批权威。

## 前置条件

读取当前 `script_manifest.json`、`audio_manifest.json`、`voice_release.json`、正典纯文本、旁白母带、项目 FPS、项目 style JSON，以及初版/文稿匹配/用户调整 SRT。`script_manifest` 必须处于 approved 并绑定正典路径/SHA；style 是正式审计与冻结的必需输入，不得省略。发生版本冲突时读取 [references/authority.md](references/authority.md)；进行语义断句时读取 [references/semantic-segmentation.md](references/semantic-segmentation.md)。

配音未进入 `released` 或 release SHA 与实际母带不一致时，只能生成 `provisional`。文件名即使叫“最终版字幕.srt”，也不能绕过这个门。

音频的持续试听上下文确认和 `human_adjudicated` 识别歧义由配音模块统一验证。字幕审计不得要求用户重复已明确通过的同一整篇试听，也不得将人工裁决改写成机器零误差。

## 三维权威

1. **词面权威**：冻结的 `口播纯文本.md`。字幕若改变词语，应先建立稿件修订并重新判断配音是否有效。
2. **断句与时间权威**：用户明确指定的 SRT。没有硬错误时保留用户的切分、标点和时间。
3. **总时钟权威**：已释放母带、项目 FPS 和明确出点形成的整数帧契约。

ASR 和 Manuscript Match 只是候选，不属于上述任何最高权威。

### 狐久默认：初版字幕定轴，修订字幕修字

用户交来的 `初版字幕.srt` 默认是已经手调的时间轴标准，不是等待自动重新对齐的草稿。接收时先留存原件快照并建立 `user_timing_lock.json`，绑定用户原话、原件/SHA、条数、cue 顺序及全部起止毫秒。按 [时间轴锁定规则](references/authority.md#初版字幕时间轴锁定) 操作。

时间轴冻结与文字审批分开：现在可锁定初版时间，文字仍可修订；这不自动等于音频已释放或最终字幕已批准。修字不得修改编号、起止时间、间隙、总跨度，或拆分、合并、重排 cue；漏字、重复、CPS、标点和专名问题也不构成重定时许可。时间硬错误只报告定位，不静默修时间。

每份修订/最终字幕都运行 `scripts/user_timing_lock.py check`，要求 0 个时间差异；`audit_srt.py` 和 `freeze_timing.py` 也绑定同一锁。A/B/C、BGM、审核代理和正式输出共同继承这份基线派生的帧契约，禁止各自重计时。只有用户明确改用新版时间轴或明确删段/重排时才新建有替代记录的锁；不能因为文件名叫“最终版”就自动覆盖。

## 状态

```text
blocked_audio_unreleased → provisional
released → candidate_final → final_frozen
```

- `provisional`：可供用户调整，`downstream_allowed=false`；
- `candidate_final`：稿件 manifest 已批准，音频/人审收据完整释放，style 与离线审计全部绑定通过，等待用户批准；
- `final_frozen`：用户批准当前 SRT，manifest、SRT、音频和帧契约的 SHA 全部一致。

正式 A/B/C 设计和 2K 渲染只能读取 `final_frozen`。

## 工作流

### 1. 建候选

保存用户或工具提供的原始 SRT，不原地覆盖。初版断句可以来自 Manuscript Match 或 ASR，但词面必须向正典纯文本校正。

### 2. 修硬错误

先区分词面错误和时间错误。已有用户时间锁时只改条目内文字；空条目、零时长、逆序、重叠和必须跨条合并的问题列入报告，等待用户明确调整时间。没有用户锁且属于工具草稿时，可使用 `scripts/repair_srt.py` 输出新文件和收据；重复字幕只有在重叠/间隔落入明确容差内时才允许合并，不能用无下界的负间隔判断。

### 3. 语义断句

字幕条目表达一个完整意群或刻意短拍。不要拆开人名、固定术语、数字单位和短引文；不要让连词、助词、主语或引号尾巴单独成条。字符数和 CPS 只作提醒，不得为了指标破坏用户时间轴或中文语义。

字幕末尾标点按项目的 style JSON 执行，不在技能里写死。用户调整版优先于通用长度和换行建议。

### 4. 离线审计

运行 `scripts/audit_srt.py`，要求正典词面恰好覆盖一次并保持顺序，同时检查时间、重复、标点独占、引号、CPS 警告、approved `script_manifest`、完整 machine QA/实际音频 probe/全篇 1× 人审发布链、项目 style 和全部 SHA。只写 `released/approved` 布尔字段的浅层 JSON 不能通过。原始匹配 SRT 只用于可选对照，不是必需输入。

### 5. 冻结整数帧

音频已完整释放、候选审计通过且用户批准当前 SRT 后，运行 `scripts/freeze_timing.py`。冻结时再次核验并绑定 `script_manifest`、audio/voice 发布链和 style SHA。它把毫秒时间按明确的 `frame_rounding_policy` 转成整数帧区间，生成统一 `total_frames` 和半开区间 `[start_frame,end_frame)`；禁止各轨自行计算结尾。

任何 SRT、母带、FPS、舍入策略或出点变化都会使旧时钟和用户批准失效。

### 6. 用户删段后的统一时钟

用户明确要求整段剪掉并同步收紧时，先保存原字幕、原母带与批准范围，再生成唯一 `edit_decisions.json`：每项含稳定原 cue ID、原整数帧半开区间、保留/删除决定及原话。按原时钟一次计算保留区间和新时钟，输出 `effective_timeline.json`、原 cue 到新 cue/帧的映射及实际新母带/SRT/帧契约的 path/SHA。没有删段时该入口指向冻结原件，不复制第二套时钟。

A/B/C/BGM、审核页与 renderer 必须通过同一有效时钟入口取文件，禁止各模块硬编码原母带路径、重复执行收紧或单独四舍五入。交付前检查删除区间不存在、保留区间顺序与帧数准确、全部轨道同长、尾音完整；声称保留音频未变时必须比较实际 PCM 区间。

修改后按真实变化重新审计和登记审批。技术剪接、旧完整试听和用户同意删段分别记录，不能写成用户又以 1× 完整听过新母带；若现行发布链要求新母带完整试听，仍须获得真实试听记录。用户仅调整 SRT 时间时，不顺带改音频或删除口播。此流程不自动改变 `per_caption_refresh` 剪镜规则。

## 交付

- `provisional.srt` 与 `provisional_srt_manifest.json`
- `final_candidate.srt` 与 `subtitle_qa.json`
- `final.srt` 与 `final_srt_manifest.json`
- `timing_contract.json`
- `cues_frames.json`

剪映导入、字体预设、轨道替换和成片字幕检查属于最终整合模块，不得写进这里。

## 离线字幕审核页

生成候选后，可直接用本地浏览器复听。在本技能目录运行下列命令，输出到本期新审核目录。生成器只读音频和带连续编号的 SRT，同目录存在时间锁时自动核对，其他位置的锁用 `--timing-lock` 指定。

```sh
python3 scripts/subtitle_review.py --srt "$SRT" --audio "$AUDIO" --output "$PAGE.html"
```

打开 HTML 即可搜索正文、按编号跳转、逐条复听或从当前句连续播放。地址末尾可加 `?cue=12` 定位第 12 条。连播高亮按播放器时间更新，停在句间空白时不显示上一条。优先用浏览器支持的 WAV 或 MP3。网页默认相对引用音频，移动时保持相对目录关系。加 `--embed-audio` 可将整段音频嵌入单个离线网页，体积会增大，按含有完整录音的私有文件保管。生成器拒绝覆盖已有页面。生成或播放均不改变审批记录，浏览器停顿精度不能替代正式帧契约检查。
