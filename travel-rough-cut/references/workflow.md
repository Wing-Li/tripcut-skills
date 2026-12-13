# 本地运行与复核

## 环境

以下命令从 TripCut 项目根目录运行。若 Skill 已单独安装，先定位包含虚拟环境和模型的项目目录，必要时通过环境变量 `TRIPCUT_HOME` 指定该目录。使用 `-B -X utf8` 运行脚本。模型不随 Skill 复制。

建议在 Windows 上使用 Python 3.12 和项目根目录的 `requirements.txt`。需可执行的 FFmpeg 和 FFprobe，优先使用虚拟环境中 `ffmpeg-binaries` 的 bin，否则查 PATH。Windows 实测组合为 Python 3.12、FFmpeg 6.0、NumPy 2.5.5、OpenCV 5.1。语音功能另需 `faster-whisper`（实测 1.2.1）及本地完整的多语种 CTranslate2 模型目录，至少包含 model.bin、config.json、tokenizer.json 和词表。模型来自 [SYSTRAN 的开放权重](https://huggingface.co/Systran/faster-whisper-base)，可按需要另行准备。运行时不下载。没有模型时保留可能包含重要声音的片段。

## 命令顺序

以下以 PowerShell 为例。把目录和区间换成当前任务的值。中文路径作为独立参数传递。指定文件夹时使用它作为 `--root`，即使原片在更深的子目录中也不改变这个根目录。只指定单个文件时省略 `--root` 即可。没有指定路径时先明确输入范围。

```powershell
$project = if ($env:TRIPCUT_HOME) { $env:TRIPCUT_HOME } else { $PWD.Path }
$py = Join-Path $project '.venv\Scripts\python.exe'
$cut = Join-Path $project 'travel-rough-cut\scripts\travel.py'
if (-not (Test-Path -LiteralPath $cut)) { $cut = Join-Path $HOME '.codex\skills\travel-rough-cut\scripts\travel.py' }
$model = Join-Path $project 'models\faster-whisper-base'
$root = 'D:\原片'
$src = Join-Path $root '旅行.mp4'
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$job = & $py -B -X utf8 $cut start $src --root $root --step 12
if ($LASTEXITCODE -ne 0 -or -not $job) { throw '建立任务失败' }
& $py -B -X utf8 $cut scan $job
& $py -B -X utf8 $cut speech $job $model --language zh
& $py -B -X utf8 $cut review $job route --span 0 120 --step 2 --width 208
& $py -B -X utf8 $cut review $job check --span 25 54 --span 67 80 --step 0.5
& $py -B -X utf8 $cut review $job close --span 32 37 --step 0.2 --width 480 --fresh
```

- 每次检查退出码，按阶段继续。概览以关键帧稀疏抽样，间隔过大时重新解码。查看 `overview/*.jpg`，以实际时码为准。检测用约半秒间隔的 JPEG，`metrics.csv` 的亮度、细节、帧差、直方图距离仅用于定位。缩略图受压缩、缩小与 HDR 显示影响，不能作原片曝光或清晰度的最终依据。
- 核对 `source.json` 时长，所有区间用原片相对秒数，结束不超过 duration。多次使用不同批次名。按 `review-批次/区间编号/页号.jpg` 逐页查看，`review.json` 记录实际采样空隙。短动作、稀疏处或切点用 `--fresh` 从原片重读。长片分块处理，避免一次载入过多图像。
- `voice.json` 给出第一音轨的语音活动区间，`speech.json` 仅提供内容线索。先检查疑似跨越长停顿的句子是否覆盖多个独立人声区间，必要时分段听音或再转写。仅知道“未检出人声”时不得称为静音。语言不明时省略 `--language`。其他音轨需另查。
- `scan` 和 `export` 可加 `--cuda` 启用本机 NVIDIA 解码。失败改用 CPU。已有完整的扫描帧可复用。若中断导致只生成部分文件，保留旧任务，用新的任务名重试。
- 每个文件一个任务。批量时先枚举输入，去重并跳过 `粗剪结果`、`.过程-*` 和已有导出。新任务自动使用唯一过程目录。由主代理记住每个成片的任务路径和版本，不在结果目录额外创建总表。一次处理一条。旧的 `overview` 命令仅供兼容，不用于新任务。

## 决策文件

由看过证据的主代理亲自创建，不能由指标套用阈值生成。将下面样例中的摘要换成 `source.json` 内的 fingerprint.sha256，最后一个 end 用原片 duration。用户要求绝不能多留被排除的画面时，在 JSON 顶层另设 `"strict": true`，如关键帧扩展会侵入略过区间，脚本在规划阶段停止。此开关不能保证音频采样点精确。所有段无空隙、无重叠，时间范围左闭右开。保留 `uncertain`。每个略过段必须有连续复查记录覆盖，最大采样空隙为 1.1 秒。脚本能检查图页的存在记录，无法证明已经看过。无语音活动文件、多音轨或人声距切口不到一秒时，略过还须有 `sound_review` 说明核实声音的实际依据，不能确认就保留。

```json
{
  "sha256": "替换为该原片的摘要",
  "segments": [
    {"start":0,"end":30,"action":"keep","reason":"同伴在桥头回身指路，保留回答和转身。"},
    {"start":30,"end":50,"action":"omit","reason":"连续拍到包内，已复查前后无新增动作。","sound_review":"已复听这段和两端，只有持续的衣料摩擦声。"},
    {"start":50,"end":120,"action":"uncertain","reason":"夜景有晃动，保留抵达时的笑声。"}
  ]
}
```

```powershell
& $py -B -X utf8 $cut plan $job "$job\decisions.json" v1
Get-Content -Encoding UTF8 -LiteralPath "$job\cut-v1\时间表.md"
& $py -B -X utf8 $cut export $job v1
& $py -B -X utf8 $cut joins $job v1
Get-Content -Encoding UTF8 -LiteralPath "$job\cut-v1\verification.json"
```

## 确认后只保留成片

上例的成片为 `D:\原片\粗剪结果\旅行_粗剪_v1.mp4`，重名时追加序号。实际文件名见 `$job\cut-v1\verification.json` 的 result 字段。改剪时使用原任务路径和新决策文件，例如 `decisions-v2.json`、版本 `v2`。所有手写决策放在任务根目录，使用 `decisions.json` 或 `decisions-版本号.json`，交给 `plan` 登记。不要向过程目录写入额外笔记、个人文件或临时脚本。

明确确认后，按确认范围执行。跨会话时可按 `粗剪结果\.过程-*\cut-*\verification.json` 中的 result 和对应原片路径找回任务。核对成片路径、未选版本及任务目录，若用户要额外保留某一版本或时间表，先按其要求另存并校验。

```powershell
$version = 'v1'
& $py -B -X utf8 $cut finish $job $version
```

上一步只预览。用户已经确认且预览范围相符时继续执行，不要提前使用该标志。

```powershell
& $py -B -X utf8 $cut finish $job $version --confirmed
```

清理前重新核对成片内容摘要、文件身份和过程清单。若结果丢失、被替换、任务出现未登记文件或链接，停止并说明情况。批量任务互不影响。旧式任务缺少登记记录，不对其执行自动清理。

## 导出与恢复

- 只处理有可用关键帧、时间戳和 MP4 兼容主画面与音频的本地文件，优先常见 MP4/MOV。默认不复制字幕、附加封面、第二视频流、遥测与调试轨。非零容器起点、开放 GOP、异常时戳和特殊音频可能无法直接导出。失败时保留决策和诊断，禁止悄悄转码。变更决策使用新 JSON 和新版本号。
- `plan` 把保留段起点向前、终点向后对齐关键帧，合并相接片段。短空隙可能全部保留。核对 `cut-v1/plan.json` 与 `时间表.md`。导出时需要可用空间约为原片的 2.1 倍，Windows 在成片目录内排他重命名，其他系统需支持硬链接。临时分段位于新建私有临时目录内，退出时自动清理。只在压缩包、音视频参数、时长、完整解码和原片摘要检查通过后发布成片。
- `verification.json` 的 output_offsets 是每段在成片中的实测首帧位置，源时码与成片时码不要混用。打开 `cut-v1/joins/` 中的所有图页，每行从左到右依次为开头、单个接缝或结尾的连续画面。结合核验文件中 joins 的额外时间间隔指标，检查跳切、意外黑画面和明显异常。声音包核验无法代替听感检查。不能听音时写明限制。
- 每条原片的抽样图、转写、音频活动与任务清单都可能包含个人信息，仅在本地任务中保留。不可把实测图、原片路径、转写、模型权重或环境文件装入 Skill。
- Windows 的临时分段目录可能只允许创建者访问。待发布文件直接在成片目录生成并继承其权限。交付前用 Get-Acl 检查成片是否继承结果目录的读取权限。若用户报文件无效或访问被拒，优先检查账户权限，区分沙箱可解码和用户可播放。只针对报错文件修复，避免改动整个目录或原片。
