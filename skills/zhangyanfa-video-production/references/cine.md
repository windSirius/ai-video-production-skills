# 镜头衔接、调色与动态演示

这组工具供选镜、分轨设计和渲染使用。只处理本机已有的短片段，保留原始素材、口播时间、审核界面和交付方式。默认按原片秒数分析，按成片整数帧安排输出。原片路径、时间码和本期授权继续沿用素材表。

## 从语义检索到衔接判断

先按项目实际位置配置 `FOXJIU_WORKSPACE`。先用 `search_footage`、`preview_frames` 或手工定位找出符合人物、动作、对白的候选。复看动作发生前后，明确观众应该看哪里、什么时候看见。对同样符合叙事的候选调用 analyze_sequence。基准取前一镜的末段，候选取下一镜的开头。如果同一段内含多个镜头，只对基准末镜与候选首镜排序。以下命令在总控的 scripts 目录运行，替换示例中的引用和秒数。

```sh
python3 workflow.py library cine "$PREVIOUS" --start-s 5 --end-s 7.5 --look memory --candidates '[{"ref":"下一镜的引用","start_s":17.4,"end_s":20.3}]'
```

每个区间 0.2 至 30 秒，候选最多 4 个，合计不超过 50 秒。可省去候选只看运镜。MCP 的同名参数是 ref、start_s、end_s、candidates 和 look。旧连接未列出新工具时，可直接走上述命令。

- 先看切点、置信度和稳定性。约 10 帧/秒采样，切点须回原片逐帧确认。dx_s、dy_s 为画面右移、下移的归一化速度，zoom_s 正值代表推近。这些结果是屏幕运动估计，大幅人物动作、强闪光和特效都可能干扰判断。
- 再看方向、重心、亮度、色彩。相似构图会获得高分，连续两镜几乎不变也可能得高分。讲解从游戏机关转到汉诺塔时，就应优先让观众看懂底盘为什么暂时不能动。判断视线从哪儿来，落到哪儿去，再决定直切、跟移或保留明显的明暗转折。
- 检查原片入点、最明显的动作、出点和衔接后的第一帧。不要把连续性分数用于认人、核台词、授权、回扣统计或自动通过审核。

## 生成分镜候选

```sh
python3 workflow.py cine --root "$EPISODE" --plan "$PLAN" --check
python3 workflow.py cine --root "$EPISODE" --plan "$PLAN"
```

第二条命令通过工作区分配独立的 cache:review 版本。共享重任务锁，已有重任务时再排期。每项单独输出无声的 A.mp4 或带透明通道的 B.mov。cine.json 记录分镜、素材、输出位置、帧数和文件校验值。仅有 cine_pending.json 表示尚未完整通过输出检查。送审和正式分轨继续从本期选镜表按时间引用已核实的候选。不要把预览片当作正式原片，不重写已通过的时间线。

示例分镜使用原片 ref 或已入库的本地绝对路径。timeline_in 是成片起点，只作定位，不补空白。frame、start、end、cut 与 moves 都是从每项开头算起的整数帧，第一帧为 0。width 为 32 的整数倍，640 至 2560，16:9，最高每秒 60 帧。单项最长 120 秒。

```json
{
  "width": 1920,
  "fps": 60,
  "scenes": [
    {"kind":"grade","ref":"前镜原片","start_s":5,"frames":150,"look":"memory","protect":[[0,0.82,1,0.18]]},
    {"kind":"grade","ref":"后镜原片","start_s":17.4,"timeline_in":150,"frames":174,"look":"memory","match_previous":true},
    {"kind":"photo","ref":"原合影","timeline_in":324,"frames":240,"keys":[
      {"frame":0,"x":0.52,"y":0.28,"span":0.64},
      {"frame":88,"x":0.23,"y":0.69,"span":0.50},
      {"frame":130,"x":0.23,"y":0.69,"span":0.50},
      {"frame":239,"x":0.50,"y":0.50,"span":1.10}]},
    {"kind":"hanoi","layers":3,"timeline_in":564,"frames":480,"moves":[[10,50],[60,105],[110,160],[182,255],[270,320],[340,386],[395,448]]},
    {"kind":"hanoi","layers":29,"timeline_in":1044,"frames":120,"stack":true},
    {"kind":"flow","timeline_in":1164,"frames":180,
      "nodes":[{"id":"a","x":0.18,"y":0.4,"label":"起点"},{"id":"b","x":0.5,"y":0.4,"label":"汇聚"},{"id":"c","x":0.82,"y":0.4,"label":"分流","color":"#62D7C2"}],
      "edges":[{"a":"a","b":"b","start":12,"end":60},{"a":"b","b":"c","start":63,"end":115,"cut":136}]}
  ]
}
```

- grade 只对已构好图的 SDR 背景 A 调色，先校正再叠 B、C，避免改变原文、红框、字幕和 UI。neutral、myth、memory、archive、abyss、political 分别对应中性、神话、回忆、档案、深渊、政局。每一镜固定一组参数，match_previous 只参考紧邻的前一个调色片段。protect 用归一化左上角和宽高，mask 可选同宽高比灰度保护图，白色保留原色。HDR 先另行核实色彩转换。
- photo 以原图归一化坐标 x、y 为取景中心，span 是可见宽度占原图宽度的比例。用停留、移焦、拉回组织信息。低清图避免过度推近。可附 reveal 对象，给出 duration 帧数、source 与 destination 亮度值 0–255 和 center 坐标，在上一镜的注视位置逐渐显出下一镜。
- hanoi 是按合法步序运行的三维模型。动态演示最多八层，大规模例子用 stack 展示层数。flow 依照口播生成透明的汇聚、分流和断开动画，可定制节点颜色、标签、亮起时刻、连线曲率和中断帧。按真实关系选用，避免为了效果虚构因果。原始证据照常用游戏画面配原文对读。
- 用正式帧率、目标尺寸重建采纳的分镜。检查透明边缘、出入点、关键帧、字形和字幕安全区，跟读口播确认动作落点。特定片段的排版、关键帧、图案和文本仍需按内容设计。

## 运行环境

在仓库根目录的 Python 3.11–3.14 虚拟环境运行 `python -m pip install -r requirements-cine.txt` 和 `python tools/try_cine.py`。需安装 FFmpeg、ffprobe。三维演示需要 OpenGL 3.3，Linux 无桌面可用 EGL 与 Mesa。关系图中文字体可用 `FOX_CINE_FONT` 指定。

优先使用 `FOXJIU_CINE_PYTHON` 指定的解释器绝对路径。未指定时优先用装有 NumPy、OpenCV 的当前解释器，再尝试 `~/.local/share/foxjiu/cine-venv/bin/python`。MCP 服务也要能访问视觉环境。安装到宿主后，使用同一个工作区和解释器即可，无需移动素材。
