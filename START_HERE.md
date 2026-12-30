# 第一次用这套工作流

适合自己做一集从考据到封面的长视频。先做一次小样，确认声音、文字和审核页都能在你的电脑上工作，再上长稿。脚本在本地运行。模型、原片、配乐、声音、商用字体和个人背板由创作者自行准备。

## 1　从当前版本开始

从 GitHub 下载当前版本的 ZIP，解压后进入有 `skills/` 和 `tools/` 的目录。也可以检出发布者给出的提交。以下命令在这个目录执行。需要 Python 3.11–3.14 和命令行 FFmpeg、FFprobe。系统差异见[依赖清单](DEPENDENCIES.md)。

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python tools/doctor.py
python tools/install_skills.py
```

最后一步会预览目标。确认没有同名旧安装，再运行 `python tools/install_skills.py --apply`。安装九个生产模块，保留五个兼容模块供旧工程选装。已有同名技能时，按[更新说明](INSTALL.md)先核对和备份。重启宿主，让它识别新增的技能。

<a id="cine"></a>
## 先用一段星空试画面

完成第一步环境安装后，在同一个终端运行以下两条命令。只想试画面时，可以先跳过复制技能。需要 FFmpeg 的 libx264 和 prores_ks 编码器，三维样片需要 OpenGL 3.3。[Ubuntu 与无桌面环境设置](DEPENDENCIES.md#cine)。

```bash
python -m pip install -r requirements-cine.txt
python tools/try_cine.py --output "$HOME/画面试跑"
```

请给 `--output` 一个新目录。省略该选项时只显示测试结果并清理临时样片。看到 `PASS` 后，可用播放器看 MP4，或把 MOV 放在剪映的彩色底图上检查透明效果。试跑不依赖 MCP 或私人素材。

| 想检查的功能 | 观察位置 |
| --- | --- |
| 摄影机运动分析 | 播放 source.mp4，确认星空先沿一个方向移动，再反向移动。终端会给出第一段的画面运动方向 |
| 镜头匹配 | 比较终端里同向与反向的得分。用这个结果辅助选择，仍需核对人物、动作与口播 |
| 调色 | 对比 source.mp4、grade.mp4 与 match.mp4。第二镜会参考第一镜的调色 |
| 动态设定演示 | photo.mp4 演示照片运镜，hanoi.mov 和 flow.mov 展示三维拆解、汇聚和断开 |

接入真实项目时，先按下文设置 `FOXJIU_WORKSPACE`。用 `workflow.py library cine` 只读分析，再用 `workflow.py cine` 将分镜候选输出到项目审核缓存。详见[分镜示例](skills/zhangyanfa-video-production/references/cine.md)。如果代理或 MCP 使用另一套 Python 环境，请给它设置 `FOXJIU_CINE_PYTHON`，值取自安装画面依赖后运行的 `python -c "import sys; print(sys.executable)"`。已有 MCP 服务需要重启才能看到 `analyze_sequence`。

<a id="library"></a>
## 先试用素材检索、视觉分析和历史案例库

完成上面的环境安装后即可试用。下面这一步在临时目录生成示例项目、画面和选镜记录，检查三个模块，结束后自动清理。无需声音样本、私人素材或历史数据库。希望同时检查七个只读工具时，先运行 `python -m pip install -r requirements-mcp.txt`。没有这个可选依赖时会跳过 MCP 测试。

```bash
python -m unittest discover -s tools/tests -p 'test_fox*.py' -v
```

看到 `OK` 后，可按下文建立自己的项目。macOS 的文字和人脸识别需要 Swift 和 Apple Vision。Linux 可用检索、抽帧、像素检查及案例库。画面检测用于提醒复核，机器识别失败时仍需查看原帧。

## 2　建立自己的身份配置

要合成自己的声音，准备一段有合成使用权的 PCM WAV 和逐字相符的 UTF-8 文本。先把下面的示例路径、片尾和本地可用的授权字体改成自己的。只在确认有相应权利时使用确认参数。

```bash
PROFILE="$HOME/VideoProfiles/channel-v1"
python tools/create_profile.py --name my_channel \
  --audio "$HOME/Voice/reference.wav" \
  --transcript-file "$HOME/Voice/reference.txt" \
  --signoff '我们下期见。' --font 'Noto Sans CJK SC' \
  --output-dir "$PROFILE" --transparent-subtitles --confirm-rights

python skills/voxcpm-batch-dubbing/scripts/verify_voice_reference.py \
  --rule "$PROFILE/voice_reference.json" \
  --source-manifest "$PROFILE/source_manifest.json" --phase reference
```

四份配置只放本机，别上传。录音留在原处。目录已存在时命令停止，换版请另起目录。首轮校验只证明文件、文字和参数相互一致，实际音色要听试配。

| 文件 | 用途 |
|---|---|
| `house_style.json` | 建项目时冻结自己的片尾、字体、声线摘要和独立品牌封面 |
| `voice_reference.json` | 绑定本地录音与逐字稿。预检和实际合成都传同一份 `--rule` |
| `generation_profile.json` | 固定 ANE 参数和种子策略 |
| `source_manifest.json` | 每期先复制到该期的版本目录，把批准口播的完整分段填入 `texts`。模板的数组为空 |

新作者使用 `creator_custom`，自行准备品牌底图。原系列的固定声线、片尾、白名单和特定纸面只适用于对应系列。安装时不会取得原作者声线或授权。若暂时只想做研究和写稿，可以先单独调用 `$game-lore-script`。

## 3　开第一期

下面示例按连续叙事换镜。要逐条字幕换镜可改为 `per_caption_refresh`。项目、素材和缓存分开，路径可自定。已建立的项目只用 `status` 接续。

```bash
SPACE="$HOME/VideoWorkspace"
EP="$SPACE/01_项目/我的系列/01_示例"
CONTROL=skills/zhangyanfa-video-production/scripts
python "$CONTROL/workflow.py" init --root "$EP" \
  --title '第一期' --theme '从一个人物的选择追查故事来龙去脉' \
  --episode-key DEMO_EP001 --house-style "$PROFILE/house_style.json" \
  --width 2560 --height 1440 --fps 60 --cut-policy semantic_hold \
  --tracks A,B,BGM --b-output-mode alpha \
  --delivery-mode independent_tracks --a-subtitles exclude \
  --media-root "$SPACE/02_素材库/00_原始素材库" --cache-root "$SPACE/03_制作缓存"
python "$CONTROL/workflow.py" status --root "$EP"
python "$CONTROL/workspace_layout.py" doctor --root "$EP"
```

打开项目内的 `00_开始这里.md`。继续时给代理项目绝对路径、配置目录和任务，例如下文。请把示例的方括号替换成自己的信息。

> $zhangyanfa-video-production 继续 [项目路径]，用 [独立配置目录]。按本期冻结的片尾、声线和字体制作。先研究 [主题]，按剧情回查原文与原型，指出证据缺口。稿件通过后，开头先出四版。配画用 A 轨叙事、B 轨原文对读，另交付透明字幕视频和 SRT，四套配乐先试听。各阶段把实际文件给我审。

口头说的“字幕 C 轨”指独立的字幕视频。控制器里 `--tracks` 的 `C` 是旧版额外解释层。只需字幕时不用开这个开关。上面的独立配置用 `--transparent-subtitles` 要求交付可单独导入的透明字幕。仅需 SRT 时在创建配置时去掉该参数。交接时明确写出透明字幕视频、SRT、样式、旁白和 BGM，避免重叠。

### 把自己的项目加入检索

沿用上一步的 `SPACE`、`EP` 和 `CONTROL`。按期登记一次即可。已在统一项目索引中的项目可跳过登记。下面的命令不会更改项目审批。

```bash
export FOXJIU_WORKSPACE="$SPACE"
python "$CONTROL/workflow.py" library register "$EP"
```

有原片总表、选镜清单或 B 轨方案后再建库。空项目不会生成空数据库。以后每次新开终端时，记得设置工作区变量或在 `library` 后使用 `--workspace "$SPACE"`。

```bash
python "$CONTROL/workflow.py" library build
python "$CONTROL/workflow.py" library status
python "$CONTROL/workflow.py" library media "挥刀" --min-height 1080
python "$CONTROL/workflow.py" library cases "原文对读"
```

结果取决于自己的素材和历史项目。用 `library inspect` 检查实际画面，命令和参数见[制作检索与画面复核](skills/zhangyanfa-video-production/references/production-library.md)。原始素材授权仅对当期生效。

要在 Codex 中使用七个只读工具，可从已激活的虚拟环境运行以下命令。确保目录和虚拟环境长期保留。下例使用已安装的总控，若只用解压目录，将 `$HOME/.agents/skills` 换为 `$PWD/skills`。

```bash
python -m pip install -r requirements-mcp.txt
codex mcp add foxjiu_production --env PATH="$PATH" -- "$(command -v python)" -B "$HOME/.agents/skills/zhangyanfa-video-production/scripts/fox_production.py" --workspace "$FOXJIU_WORKSPACE" serve
codex mcp get foxjiu_production
```

## 4　先验证最常用的两步

- **开头四版**　[ANE 配置](skills/voxcpm-batch-dubbing/references/ane-runtime.md)需要独立 Apple Silicon 模型环境。用[整段试配](skills/voxcpm-batch-dubbing/references/narration-review.md)中的四次命令生成版本。只改尝试编号，保持整篇输入一致。选定后用原首段并核对摘要。模型缺失时可以先核对分段和声音配置。
- **离线审字幕**　有了实际音频、SRT 和新输出路径，即可单独运行下面这步。输入的文件名换成自己的，浏览器直接打开 HTML，输入编号或搜索台词复听。搬到另一台电脑时保留相对路径，也可加 `--embed-audio`。内嵌页含完整音频，按私人素材保管。

```bash
python skills/subtitle-timeline/scripts/subtitle_review.py \
  --srt "$EP/示例.srt" --audio "$EP/示例.wav" --output "$EP/字幕试听.html"
```

排查问题先看[制作实操](PLAYBOOK.md)和[总控提交契约](skills/zhangyanfa-video-production/references/submission-contracts-v2.md)。本地初始化、生成候选、人工通过、正式导出和平台发布各自独立。
