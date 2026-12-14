# 旅剪 TripCut

**三套为 Codex 设计的旅行视频剪辑 Skill。** 粗剪帮你整理素材，精剪把旅途讲完整，高光短片挑出最值得分享的瞬间。

可以直接从原片制作纪念片或高光短片，也可以先逐条粗剪，再选用粗剪结果合片。模型负责理解场景和决定切点，Python 与 FFmpeg 在本机处理媒体文件。

[开始使用](#直接在-codex-中使用) · [安装与检查](#安装与检查) · [实测记录](调研与实测.md) · [MIT 许可证](LICENSE)

| 想得到什么 | 使用哪个 Skill | 建议时长 | 适合场景 |
|---|---|---|---|
| 逐条粗剪 | [`$travel-rough-cut`](travel-rough-cut/SKILL.md) | 随素材而定 | 去掉误录和重复路程，按原编码分别保存 |
| 精剪纪念片 | [`$travel-fine-cut`](travel-fine-cut/SKILL.md) | 10～15 分钟 | 和家人一起回看旅途经历、完整对话与沿途风景 |
| 高光短片 | [`$travel-highlight-cut`](travel-highlight-cut/SKILL.md) | 1～3 分钟，默认约 90 秒 | 把最有趣的互动和最难忘的风景分享给朋友 |

**原片始终只读。** 成片写在指定素材目录下，修改时另存新版本。只有明确确认定稿后，才会清理对应任务的过程文件和未选版本。

## 直接在 Codex 中使用

完成下方的[安装与检查](#安装与检查)后，在能访问素材目录的 Codex 会话中使用下面的示例。目录和情节均为虚构，请换成自己的素材。只想先看方案，可以加一句「先给我时间表和取舍理由，暂不导出」。

### 逐条粗剪

> 使用 `$travel-rough-cut` 粗剪 `D:\旅行\山里两日` 里的所有视频，每条单独导出。保留两人的互动、沿途景色和现场声，压缩重复的赶路和排队过程。拿不准的片段先留着。

### 制作旅行纪念片

> 使用 `$travel-fine-cut` 把 `D:\旅行\山里两日\粗剪结果` 剪成一部 10～15 分钟的纪念片。以两人的旅行经历为主线，保留自然风景和有趣的对话。重要换场加简短题字，保留现场原声。

精剪默认读取指定目录当前层的视频。**要用粗剪版合片，直接指定 `粗剪结果` 目录。** 要用原片，指定原片目录即可。素材分散在多个子目录时，说明「包含子目录」。递归扫描会跳过结果目录和以点开头的目录，避免重复选入成片。

### 制作高光短片

> 使用 `$travel-highlight-cut` 把 `D:\旅行\山里两日\粗剪结果` 剪成约 90 秒的高光短片。开头用最有趣的互动，保留登顶时的反应和山间风景，主角对白配中文字幕。用现场声收尾。

也可以直接指定一部已经剪好的纪念片。若有严格时长要求，请写明「不超过 60 秒」。高光版会单独选镜、安排节奏，并在规划和导出时检查时长上限。

> 使用 `$travel-highlight-cut` 从 `D:\旅行\山里两日\精剪结果\旅行纪念片.mp4` 做一版不超过 60 秒的分享短片，保留原有画幅和画面里的字幕，长版保持不变。

开头 3～5 秒先给一个动作、表情或有冲击力的景色。中段让人物反应和风景互相呼应，结尾留给笑声、环境声或一个回望。提供已获授权的本地音乐时，可以按乐句和节拍安排转场，关键对白处降低音乐音量。

高光版会根据人物动作和视线选择直切、柔焦、渐进叠化或定向柔边转场。环境声可以提前进入或延续到下一镜，避免突然断声。已有短片也可以单独调整衔接，保留原来的片长、章节和对白字幕。详见[转场与原声](travel-highlight-cut/references/workflow.md#转场与原声)。

### 审片、补剪与定稿

反馈修改时，带上**正在看的版本、成片时间码和一句原话或动作描述**。有多处修改时，可以一起列出原版时间码。

> 请修改精剪 v2。02:35 同伴指着路牌时，请保留后面关于路线的讨论。06:20 到达观景台后，把大家的笑声留完整。其他章节和转场尽量不动。

> 精剪 v3 可以定稿了，只保留这一版。

如果还需要独立字幕、剪辑表或其他版本，请在定稿时一并说明。只说「能播放了」或继续提修改意见，都会保留当前任务供复查。

## 成片放在哪里

如果纪念片和高光短片都用同一个粗剪目录作为输入，两者的结果目录会并列。也可以直接指定原片目录，或从单个纪念片另剪短版。指定单个文件时，`高光结果` 建在该文件旁边。

```text
D:\旅行\山里两日\
├── 出发.mp4
├── 登山.mp4
└── 粗剪结果\
    ├── 出发_粗剪_v1.mp4
    ├── 登山_粗剪_v1.mp4
    ├── .过程-…\                    每条粗剪素材各有一个任务
    ├── 精剪结果\
    │   ├── 粗剪结果_精剪_v3_….mp4
    │   └── .过程-…\                纪念片试片、时间线与字幕
    └── 高光结果\
        ├── 粗剪结果_高光_v1_….mp4
        └── .过程-…\                高光短片自己的任务文件
```

纪念片和高光短片分别确认、分别清理。定稿时先用 `finish` 预览清单，核对保留版本后才执行清理。清理只涉及该任务登记的文件。请勿把个人文件放进 `.过程-…` 目录，也不要手动改动登记文件。清理后若再改剪，需要从保留的素材和成片重新定位。

## 剪辑时如何取舍

**粗剪分五步。** 先低密度抽样通览全片，再结合场景变化、画质和人声线索初选。随后加密查看候选、存疑和准备略过的段落，写出每段的取舍理由，最后用 FFmpeg 复制选中的视频和音频流，核对接缝与完整解码结果。安静的风景、晃动中的笑声都可能值得留，不按固定比例删减。

粗剪切点向外对齐关键帧，个别片段可能多留几秒。主画面和全部原音轨不重新编码，设备遥测、附加封面等仍留在原片中。若某些画面绝不能出现，请明确提出严格排除要求。无法满足时会在规划阶段停止。

**精剪围绕真实经历编排。**

- 保留玩笑的铺垫、完整问答和说完后的反应。画面需要切到风景时，可以延续同一场景的原声。配乐只用你提供或授权的本地音乐。
- 默认把主角能听清的对白以简体中文写入画面。需要自行开关时，提出「使用可开关字幕」。听不清的内容不猜写。补剪后按实际声音来源重新对齐字幕。
- 连续动作和对话优先直切，风景之间可短叠化，跨天或地点大变化时可淡黑。重要节点用简短动态题字交代地点或时间。
- 先看 SDR 预览，再导出和核验正式片。精剪会重新编码。全 HLG 素材默认输出 10 位 HEVC HLG，普通 SDR 素材默认输出 H.264。混合 HDR 与 SDR 或含 PQ 素材时，先确认色彩转换方案。

## 安装与检查

推荐在 Windows 上使用 Python 3.12 和 PowerShell。下载或克隆 `tripcut-skills`，在项目根目录运行以下命令。首次安装需要联网获取[依赖包](requirements.txt)。

```powershell
py -3.12 -m venv .venv
$py = (Resolve-Path -LiteralPath '.\.venv\Scripts\python.exe').Path
& $py -m pip install -r .\requirements.txt
if ($LASTEXITCODE -ne 0) { throw '依赖安装失败' }
```

从项目根目录安装三套 Skill。若已装过粗剪和精剪，只想新增高光版，可将 `$names` 改为 `@('travel-highlight-cut')`。命令会先检查同名目录，避免覆盖本地修改。

```powershell
$skills = Join-Path $HOME '.codex\skills'
$names = @('travel-rough-cut', 'travel-fine-cut', 'travel-highlight-cut')
foreach ($name in $names) {
    if (Test-Path -LiteralPath (Join-Path $skills $name)) {
        throw "已安装 $name，请先比较本地版本"
    }
}
New-Item -ItemType Directory -Path $skills -Force | Out-Null
foreach ($name in $names) {
    Copy-Item -LiteralPath (Join-Path $PWD $name) -Destination $skills -Recurse
    if ($name -eq 'travel-highlight-cut') {
        $engine = Join-Path $skills 'travel-highlight-cut\scripts\engine'
        New-Item -ItemType Directory -Path $engine | Out-Null
        Copy-Item -Path '.\travel-fine-cut\scripts\*.py' -Destination $engine
    }
}
```

从项目根目录启动 Codex 会话，或在请求中说明项目所在目录。高光版有独立的选镜规则、入口和任务记录。仓库里它与精剪版共用媒体处理脚本，安装时将这些脚本一并复制到高光版的 `scripts/engine`，可以单独使用。更新时同步相应 Skill 和共享脚本。

- **语音识别**　需要离线转写时，将 [faster-whisper-base 多语种模型](https://huggingface.co/Systran/faster-whisper-base) 放在 `models/faster-whisper-base/`，包含 `model.bin`、`config.json`、`tokenizer.json` 和词表。权重不随项目提供，脚本不会自动下载。缺少模型仍可进行画面分析。
- **媒体与字体**　脚本优先查找虚拟环境中的 FFmpeg 和 FFprobe，再查系统 `PATH`。对白压入画面需要 libass 和中文字体。动态题字使用 Pillow、宋体、微软雅黑和 Bahnschrift。可选用 NVIDIA 加速，CPU 也能导出。
- **临时空间**　粗剪为当前单条原片预留约 2.1 倍大小，精剪为每版正式成片预留至少 3 倍预计大小，另计图页、原声缓存、试片和已交付版本。

以下命令可在项目根目录检查环境，不会创建剪辑任务。

```powershell
$py = (Resolve-Path -LiteralPath '.\.venv\Scripts\python.exe').Path
& $py -B -X utf8 .\travel-rough-cut\scripts\travel.py --help
& $py -B -X utf8 .\travel-fine-cut\scripts\fine.py render --help
& $py -B -X utf8 .\travel-highlight-cut\scripts\highlight.py plan --help
& $py -B -X utf8 -c "import sys, cv2, numpy, faster_whisper; sys.path.insert(0, 'travel-fine-cut/scripts'); import cards; from media import binary; print(binary('ffmpeg'), binary('ffprobe'))"
```

## 处理边界与操作手册

当前 Codex 模型负责理解内容和决定切点。会话不能直接读取本地视频时，使用带时间码的连续图页、OpenCV 指标和本地语音识别辅助判断。允许协作时，可让子代理分别复核画面和声音，由主代理汇总并执行。采样可能漏掉瞬间，语音识别也可能听错，所以关键动作和对白要回到源片复查。

抽帧、识别、剪切和渲染在本机执行，不接入额外付费的第三方 AI API。分析所需的抽样画面、音频片段或文字可能进入当前 Codex 会话，使用模型和子代理会消耗会话用量。`.venv/`、`models/` 和 `runs/` 属于本机环境、模型与测试资料，已列入 `.gitignore`。

**请把私人素材放在仓库外。** 若需反馈问题，优先提供可复现的虚构示例。分享日志、截图或剪辑表前，先检查姓名、路径、对白、地理位置及画面中的人脸。

| 进一步了解 | 内容 |
|---|---|
| [粗剪操作手册](travel-rough-cut/references/workflow.md) | 抽帧复查、决策文件、关键帧对齐、导出核验与 Windows 播放权限排查 |
| [精剪操作手册](travel-fine-cut/references/workflow.md) | 编排示例、声音来源、字幕时码、转场参数、预览与正式导出 |
| [高光操作手册](travel-highlight-cut/references/workflow.md) | 单文件或多素材输入、独立选镜、时长上限、节奏复查与单独定稿 |
| [调研与实测](调研与实测.md) | 早期技术选型、真实素材测试和兼容性记录。不含私人试片 |

## 许可证

Copyright © 2026 Wing-Li · [MIT License](LICENSE)

第三方工具、模型、字体和用户素材各自适用其原有授权。
