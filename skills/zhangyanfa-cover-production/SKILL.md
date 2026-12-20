---
name: zhangyanfa-cover-production
description: 根据本期唯一点击承诺和官方人物资产制作六种真正不同的 16:9 封面方案，完成身份、叙事镜头、同场景、排字和缩略图审核；用户选定后再独立制作 4:3 与 3:4 版本。
---

# 障眼法封面制作

## 工作路径

先读取本期 `workspace_paths.json`，遵守[统一目录与素材规范](../zhangyanfa-video-production/references/workspace-layout.md)。六稿、选定16:9、4:3、3:4及QA都放 `covers/vNNN`，按 concepts_16_9、selected、qa 分区。多个画幅由交付索引统一入口访问；生成临时图层不混入已选封面目录。 所有新版本先分配目录，再写文件；不自行发明另一套阶段路径。旧期 `legacy_indexed` 工作台用于导航，不视作新生产目录或新的审批权威。

## 前提

冻结本期一句话点击承诺、标题池、官方或用户提供的主体素材、授权和三张对照封面。封面首先要在无字缩略图中讲清本期人物关系或命题，不能靠标题挽救错误镜头。

## 六种 16:9 概念

稿件冻结后可提前准备点击承诺、官方主体与六种草图思路；正式六稿在第十二步按当前内容制作。标题、开头和封面指向同一问题，不能让封面承诺稿内未论证的结论。送审前完成六稿全部内部检查，不能让用户承担第一轮找错。

先做 A–F 六张真正不同的叙事方向。不同必须体现在动作、人物关系、机位、空间或核心视觉命题；仅换颜色、排字、背景纹理或局部光效不算新概念。制作时读取 [cover-identity-and-layout.md](references/cover-identity-and-layout.md)。

六张成品必须有六个不同的实际 SHA。manifest 逐张列 `source_ids`，并绑定 `cover_sources` 的真实文件/SHA、职责与已清权状态；同时在 `recent_covers` 绑定至少三张对照封面。优先使用本系列最近三期的封面。新系列若没有足够的往期样本，用有权使用的独立对标图补齐，逐张在记录中标为 `comparison_type: benchmark`，注明来源并说明比较结果。

## 主体与生成边界

- 官方人物、武器、UI 和图标默认使用官方/用户资产做确定性合成。
- 狐久系列背板必须使用下述冻结资产，禁止用 ImageGen 逐期生成纸张、背景或替代整页；不得以气氛、光效或调色为由改变固定纸面。用户明确要求的例外需记录范围，不能自动成为后续默认。角色生成仍需明确授权，授权不等于身份通过。
- 不让图像模型生成中文标题；文字使用本地字体排版。

## 选择封面配置

按本期冻结的 `request_contract.json` 中的 `house_style.cover.default_style_variant` 和系列身份选用对应规则。下方两套规则各自独立。已有项目沿用原先的配置和审批。

### 新创作者自有背板

其他创作者在自己的样式文件里设置 `cover.default_style_variant=creator_custom`。总控初始化时用 `--house-style` 指向这份配置。本期使用自己的品牌名、已获授权的字体、配色和底图，不套用狐久的栏目字、字体或背板。无需运行狐久背板脚本，也不修改仓库的固定清单。

按尺寸准备三种构图。将自有底图与字体保存在授权位置，按实际文件分别登记 SHA-256、允许的变换和授权范围。把各画幅使用的底图写入 `cover_sources`，在排版清单保存字体、配色、文字边界、角色位置和布局操作。换图后重新审核受影响的画幅。首期也要完成下文的六稿、对照和衍生画幅审核。

### 狐久系列固定背板

仅狐久的 `p2_torn_paper_research_notebook` 使用 `foxjiu-p2-fixed-v1`。公开仓库提供 [校验清单](assets/foxjiu-fixed-backplate-v1/manifest.json)，授权原图由使用者在仓库外保管。`--asset-dir` 指向同时包含下列四个原文件的目录，校验始终采用随技能发布的清单。

| 文件 | 用途 | 尺寸 |
|---|---|---|
| `source.png` | 冻结纸面原图，仅用于核验 | 1672×941 |
| `backplate_16_9.png` | 六张横版与所选定稿 | 2560×1440 |
| `backplate_4_3.png` | 4:3 独立排版 | 2400×1800 |
| `backplate_3_4.png` | 3:4 独立排版 | 1800×2400 |

在技能目录执行，`COVER_SOURCES` 指向本期分配的 `covers/vNNN/sources`，`ASSET_DIR` 指向有权使用的原件目录。

```bash
python3 scripts/prepare_fixed_backplate.py --asset-dir "$ASSET_DIR" --output-dir "$COVER_SOURCES"
python3 scripts/prepare_fixed_backplate.py --asset-dir "$ASSET_DIR" --output-dir "$COVER_SOURCES" --check-only
```

准备命令校验四个文件，只复制三个画幅和清单。送审前用第二条命令复核。旧安装如已有完整的同版资产，可省略 `--asset-dir`。任一文件缺失或摘要不符时，先恢复同 SHA 的原件。不要修改校验清单或以样图、重绘纸张替代原件。

合成时把对应画幅的背板原尺寸放到最底层。禁止重裁、翻转、调色、换纹理或重画撕边。人物、图版和纸签单独组版。`cover_sources` 登记实际文件和 SHA，排版清单记录 `backplate_id`、背板 SHA、样式快照及底层变换。脚本只验证文件。另检查实际合成代码和成图中的纸面，防止整页滤镜改变底图。

### 狐久系列排版

制作前查看 [书页排版和三幅参考图](references/foxjiu-cover-typography.md)。16:9 与 4:3 左字右图，3:4 上图下字。只保留主标题、核心疑问纸签和左上角栏目字“障眼法考据”。主标题与栏目字均用文悦新青年体 J W8，栏目字色值为 `#b32622`。不加作者前缀、游戏名、版本号、期数、副标、署名、页脚、解释句或图说。样例里多出的文字不沿用。原生画面内不可分离的文字不属于新增排版。逐层检查字体、文字范围、脸部遮挡及缩略图可读性。用户指定的例外只在约定范围内生效。

## 审核顺序

前一门失败时不进入后一门；checker 对每稿同时要求 `source_rights_pass` 与 `recent_cover_compare_pass`：

1. `identity_pass`：角色、武器和标志物与冻结来源一致；
2. `shot_pass`：无字图直接承载本期命题；
3. `same_space_pass`：光源、透视、尺度、材质和遮挡统一；
4. `text_pass`：无错字、字体准确、颜色有语义职责；
5. `thumbnail_pass`：小图可读且主体明确；
6. `edge_artifact_pass`：无白边、接缝、伪线和异常肢体。

将六张 16:9 与三张对照封面并排；排除强制统一的背板、栏目字和系列配色后，人物站位、尺度、标题预留和人物光向中有三项高度重复时，先改叙事镜头，不能只换字。

## 选择与多画幅

用户从 A–F 选择后，冻结所选 16:9 的路径与 SHA，再分别重排 4:3 和 3:4。两个衍生画幅必须独立调整人物、动作中心、标题和安全区；每版绑定 `source_16_9_sha256` 与非空 `layout_operations`，checker 会做归一化像素比较，纯机械 resize 直接失败。每个比例分别检查遮挡、人物等比、标题安全区和缩略图可读性。

保留候选单张的真实展示收据；选中的 16:9 复制到交付目录且字节相同，可以绑定原展示并记录此次选择，不要求用户再批准同一张。新的 4:3、3:4 必须制作、检查、展示后才记录决定，可与已展示交付包在一次回复中分别登记。不能因为“选择 A”就预批准尚未产生的画幅，也不能因目录更名否认同字节产物已经展示。使用总控 [v2 批量审批](../zhangyanfa-video-production/references/submission-contracts-v2.md)，不得倒造展示时间或改写原话。

用户选稿时同时要求修改字体或排版，应锁定所选叙事方向，在新版本保存修订；原选择不代表修订后的像素已经通过。可将修订 16:9 与按同一方向分别重排的 4:3、3:4 一起制作、检查、展示，分别等待审批，以免重复往返。已通过的独立视频交付保持有效。

## 首帧封面

默认只生产平台外置封面。`embedded_one_frame_cover` 只有在项目初始化时显式启用才生效；启用后必须在最终整合前完成 16:9 审批，并由 renderer 将所有叙事轨统一后移一帧。

## 输出

```text
covers/vNNN/sources/cover_sources.json
covers/vNNN/concepts_16_9/A-F
covers/vNNN/qa/review_sheet_16_9.jpg
covers/vNNN/qa/review_manifest.json
covers/vNNN/selected/cover_16_9.*
covers/vNNN/selected/cover_4_3.*
covers/vNNN/selected/cover_3_4.*
covers/vNNN/qa/cover_qa.json
```

## 脚本

- `scripts/prepare_fixed_backplate.py`：仅用于狐久固定背板，校验授权原件与项目副本。
- `scripts/audit_cover_manifest.py`：检查六稿差异声明、来源、批准的 16:9 与多画幅 QA。
