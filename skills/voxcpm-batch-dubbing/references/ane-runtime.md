# ANE / Core ML 配音适配

新项目可用 ANE / Core ML。默认参数见 [ANE 配置](foxjiu-generation-profile.json)，历史 MPS 参数见 [E 版配置](foxjiu-generation-profile-E-v1.json)。已有项目沿用冻结的原文件和校验值，不能用同名配置覆盖。单期音频按该期 resolver 分配。模型、环境、分词器和缓存都由本机维护，生成脚本不会自动下载。

## 已选实现

- `voxcpmane2==0.1.2`；模型 `seba/VoxCPM2ANE-Preview`，revision `def350ecae1aa3e4028970a5eae8faa7b3800d40`。
- 保留测试时的 multifunction BaseLM / ResidualLM、单长度 16 的 prefill/decode 配置；不为提速自动切换转换权重或升级版本。
- Core ML 各组件采用转换后的混合精度与不同计算单元。不能称为原版 float32 或宣称所有步骤都在 ANE 上运行。
- 分词器独立保存在 VoxCPM/ane 下并校验 SHA，与模型路径分开配置。首次加载不得悄悄联网取另一版分词器。

## 调用与输入

在准备好 voxcpmane2、numpy、soundfile 和 tokenizers 的 Apple Silicon 环境中用 Python 运行 `scripts/generate_ane.py --runtime RUNTIME --source-manifest INPUT --output-dir NEW_ATTEMPT_DIR`。此脚本在一个模型会话中顺序生成，目录必须是新目录，并使用运行锁。

INPUT 必须包含既有固定参考字段、已绑定的不可变 `generation_profile`、相应 `generation_config` 和 `seed_policy`。新增 `texts` 为经过正文覆盖与语义分块检查后的实际生成块列表；返修时用 `block_indices`、`attempt_indices` 保留原块编号和重试编号。种子按现有公式派生；文本和参考不可在适配器中改写。

- 默认 `--phase reference` 只允许最多两个试音块。
- 正式批量使用 `--phase bulk --smoke-review REVIEW`，复用现有参考和试音预检，不把后端选择批准当成本期配音批准。
- 局部返修使用 `--phase repair`，保持原稿、参考和当前配置绑定；仍需返修后的完整 QA 与试听发布记录。
- `normalize/denoise/retry_badcase` 是输入政策字段，不直接传给 ANE API。实际传入 target_text、精确 prompt_text、同 SHA 的两路参考、步数、CFG、seed 和 max_len。
- max_len 必须显式设置，避免落到 API 默认的 256。检查生成结束事件；`max_len`、`stopped` 或 `failed` 都不得当作完成，保存失败尝试并返修。全文转写与尾字检查仍必做，正常结束标记不能替代词面核查。

输出只是不可变生成尝试，状态为 `generated_awaiting_qa`；不自动剪静音、调整语速或写 released。后续继续使用本技能既有停顿修复、词面与专名检查、接缝检查及完整试听要求。

## 本机 runtime 示例

把下面的目录、文件名和分词器散列换成本机值。所有任务使用同一把运行锁。模型目录应当含有 `base_lm_multifunction.mlmodelc`、`residual_lm_fused_multifunction.mlmodelc` 和其他运行时组件。首次合成前可用 `python scripts/generate_ane.py --help` 检查命令入口，这一步不加载模型。

```json
{
  "runtime_version": "0.1.2",
  "tokenizer": "~/VoxCPM/ane/tokenizer.json",
  "tokenizer_sha256": "REPLACE_WITH_ACTUAL_SHA256",
  "model_dir": "~/VoxCPM/ane/model",
  "cache_root": "~/VoxCPM/ane/cache",
  "lock_path": "~/VoxCPM/ane/generate.lock",
  "prefill_chunk_size": 16
}
```

新作者的独立规则使用 `creator_fixed_voice_reference_v1`。预检和生成均传入 `--rule`，同样检查原始参考、两路波形、逐字参考文本、规则文件和参数绑定。若未显式指定，仍使用内置狐久参考规则。模型加载前单独核对项目绑定，禁止把自定义规则应用于已冻结的其他项目。多版首段和复用方法见[整段试配](narration-review.md)。
