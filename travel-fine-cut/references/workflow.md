# 本地执行手册

## 准备

以下命令从 TripCut 项目根目录运行。若在别处启动会话，可用环境变量 `TRIPCUT_HOME` 指定项目根目录。建议使用 Windows、Python 3.12 和项目根目录的 `requirements.txt`。脚本优先定位环境内的 ffmpeg-binaries，其次查 PATH。需 libx264、libx265，HDR 转 SDR 需 zscale、tonemap。语音功能另需 faster-whisper 和本地 CTranslate2 多语种权重。没有模型时跳过语音步骤并说明限制。模型不会随 Skill 一起复制。动态题字另需 Pillow 和 Windows 字体 simsun.ttc、msyh.ttc，片头纯英文数字副题用 bahnschrift.ttf。缺少字体先检查本机替代字体，避免方框字。

在 PowerShell 使用 UTF-8。下列命令替换素材目录、编号和时间，以实际任务为准。每步检查退出码。大文件可能需要延长命令超时，避免重复提交同一步。

```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$project = if ($env:TRIPCUT_HOME) { $env:TRIPCUT_HOME } else { $PWD.Path }
$py = Join-Path $project '.venv\Scripts\python.exe'
$fc = Join-Path $project 'travel-fine-cut\scripts\fine.py'
if (-not (Test-Path -LiteralPath $fc)) { $fc = Join-Path $HOME '.codex\skills\travel-fine-cut\scripts\fine.py' }
$model = Join-Path $project 'models\faster-whisper-base'
$root = 'D:\旅行素材'
$job = & $py -B -X utf8 $fc start $root
if ($LASTEXITCODE -ne 0 -or -not $job) { throw '任务创建失败' }
Get-Content -LiteralPath "$job\素材.json" -Raw -Encoding UTF8
& $py -B -X utf8 $fc look $job --step 5
& $py -B -X utf8 $fc speech $job $model --language zh
& $py -B -X utf8 $fc look $job --ids S001 --span 1.1 6.5 --step 0.25
```

- 默认仅取当前层视频。用户明确要包括子目录时加 `--recursive`，会跳过结果和隐藏目录。要用粗剪目录时可将它本身作为根目录。检查未识别扩展名、链接和异常文件。开始后记下 `$job` 绝对路径，其下文件只由脚本生成。不得直接修改内部文件，外部计划通过标准输入传入。
- `look` 和 `speech` 省略 `--ids` 会处理全部素材。可按批次传 `--ids S001 S002`。长片密集复查用短时间窗，避免单页批次过大。打开 `图页-编号/S001/pages/*.jpg`，图下是源文件时间码，缩略图不能用于判断 HDR 曝光。读 `语音-编号/S001/语音.json` 的人声区间和转写。只分析第一音轨，置信字段为平均对数概率。分段转写会误识别方言和广播，没检出人声也可能有笑声、脚步等。
- 先核对可用空间。正式渲染同时保留分段、合成缓存和交付副本，预留至少三倍预计成片大小。48 kHz 双声道浮点原声和可选的配乐缓存每轨每分钟约 23 MB，另计预览和图页。多版本累加。

## 写出编排决定

这是一个含三条素材的格式示例。每次根据证据重新写，禁止照抄时码。PowerShell 通过管道传 JSON 时保证 `$OutputEncoding` 如上设置，或改用 `--edit` 指向已有 UTF-8 JSON 文件。计划内容较大时分章节在内存组装后一次提交。

```powershell
@'
{
  "title": "进山那天",
  "fade_in": 0.45,
  "fade_out": 0.8,
  "clips": [
    {"id":"S001","in":1.2,"out":6.2,"chapter":"出发","why":"车窗外山路出现，保留出发时的问答。",
     "card":{"title":"进山那天","subtitle":"清晨出发","style":"ridge","start":0.4,"end":4.5},
     "dialogue":[[2.1,3.3,"准备好了吗？"],[3.6,4.7,"走吧！"]]},
    {"id":"S003","in":8.1,"out":15.7,"chapter":"山上","why":"跳过车程，接到达后的挥手。","gain_db":-2,
     "transition":{"type":"dip","duration":0.8},
     "card":{"title":"到了山上","start":0.6,"end":4.2}}
  ],
  "omitted":{"S002":"与第一个镜头同一机位，车窗反光更重。"}
}
'@ | & $py -B -X utf8 $fc plan $job v1
Get-Content -LiteralPath "$job\v1\剪辑表.md" -Encoding UTF8
```

- `clips` 按成片顺序。每个镜头必填编号、源片相对秒数 `in` 和 `out` 及理由 `why`。出点不包含在内。每段时长就近取整到输出帧，至少两帧。给新章第一个镜头填 `chapter`，没填时首章用片名。重叠复用须在后一个镜头用 `reprise` 说明原因。未用素材逐个填 `omitted`，全部采用可省略。
- `track` 指源片音轨的零基索引，默认 0，无声片填静音。每个镜头可用 `gain_db` 调整原声音量，范围 -60 至 +12 dB。默认保留原声，每端约 8 毫秒淡入淡出防爆音。输出 AAC 48 kHz 双声道。可在顶层加 `"music":{"path":"D:/配乐/主题曲.wav","gain_db":-20}`。音乐从开头循环至全片结束，淡入淡出，按原声强度压低，环境噪声也会触发。配乐需来自结果目录外。需要安静留白或音乐节奏精确设计时，先在本地制作与成片等长的授权音乐轨，再用于混音。
- 原声可用 `highpass_hz` 轻减低频（20 至 180 Hz，默认不开），两端的声音淡变可用 `fade_ms` 指定（1 至 1000 毫秒，每端不超过该段 15%）。车厢有低频轰鸣时可从 80 Hz 试听。短接话避免长淡变吞字。切景保留原对话时填 `"audio_from":{"id":"S001","in":6.2}`，原声从指定源片入点持续到当前镜头结束，`track` 和 `dialogue` 都跟随该声音来源。仅供声音的素材也算已使用。前后镜头延续同一原声时按实际帧长对齐，复听接点有无缺字、重字。
- 有主角说话时优先填镜头内的 `dialogue`。每项用**声音源文件的绝对起止秒数**和已核实的单行文字，按顺序不重叠。上例第一句从源片 2.1 秒开始，减去 1.2 秒入点，成片第 0.9 秒出现。重做 `plan` 自动按累计帧数换算整片时码。对白超出所选范围时先复听并调整切口。确有跨镜头长句时，整片也可改用顶层 `captions`，格式相同但填成片绝对秒数，修改后自行重算。两种方式不混用。
- 计划生成临时 `字幕.srt`。默认将主角对白写入画面，需 FFmpeg 带 libass 和本机中文字体。需可开关字幕时，预览和成片两次命令都改用 `--soft-subtitles`。章节显示取决于播放器，画面题字不依赖开关。
- 默认画布和帧率取首个入选镜头的显示尺寸及标称帧率。注意优先匹配主体素材，可在顶层指定 `"size":[3840,2160],"fps":"24000/1001"`。统一帧率会重复或丢弃个别帧。画面等比缩放补边。横竖屏混合要核实构图。全 HLG 时默认输出 10 位 HEVC HLG，SDR 默认 H.264 BT.709。混合 HDR/SDR 或 PQ 需经用户同意使用 `"color":"sdr"` 映射至 SDR。没有标记时先核实来源。需要保持压缩流完全不变时只做编排建议，明确解释精确切点、混音和字幕的限制。

## 转场、题字与补剪

- 顶层 `fade_in`、`fade_out` 为整片画面淡入、淡出秒数。要在两镜间转场，在**后一个镜头**写 `transition`，省略则直切。上例的淡黑合计 0.8 秒，分别在剪口两侧使用约 0.4 秒。风景间可写 `"transition":{"type":"dissolve","duration":0.5}`，将上一镜头出点后的真实画面叠在新镜头开头。执行前用 `look --span` 加密查看延伸段，余量不足改直切或缩短。两种转场均不缩短整片，不改变音频切点。
- `card` 的 `start` 和 `end` 是**从当前镜头开头起算**的显示秒数，至少持续 1.6 秒，在淡出前结束。`title` 最多 12 字，可选 `subtitle` 最多 32 字。两行都尽量短。`style` 默认为 `line` 金色短线，山景可选 `ridge` 山脊日轮。第一镜题字自动加大。用留有左下角空间的镜头，预览同屏显示，必要时移到下一个稳定镜头。
- 补剪时读取用户所看版本的 `决定.json` 和 `时间线.json`。成片秒数减去该镜头 `at / fps` 再加上声音入点，可定位原话。先核实前后整段对话，后调整入出点、补齐新增对白和反应、检查原有题字时机。把更新的决定通过标准输入传给新版本，禁止直接修改已登记文件。重新检查片长、字幕和章节时码、相邻内容及原声接点。定稿清理后若要再改，重新清点源片并结合保留的成片定位。

## 输出与确认

```powershell
& $py -B -X utf8 $fc render $job v1 --preview --burn
& $py -B -X utf8 $fc render $job v1 --nvenc --burn
& $py -B -X utf8 $fc finish $job v1
```

- 预览在版本目录内，最长边不超过 1280 且短边不超过 720，SDR。正式渲染去掉 `--preview`。本机有 NVIDIA 可用 `--nvenc`，否则省略，失败可以在未交付的版本上用 CPU 重试。每次渲染会单独建立缓存。复核后调整用新编号如 `v2`，禁止覆盖。预览和正式片各自生成 `核验.json`、`接点/*.jpg`。逐页打开，查看剪口两侧、首尾。核验包括源文件指纹、成片帧数、时长、音轨、色彩、字幕轨、章节及完整解码。技术检查不代表逐句听审。正式成片在 `精剪结果` 中，复制后再校验 SHA-256。
- 接点图页还包括淡变、叠化过程中和题字中段的抽帧。`核验.json` 中 `cards`、`transitions`、`burned_dialogue` 是按计划合成的数量，`subtitles` 表示独立字幕轨。确认成片真实显示效果需看画面，同时复听对白。
- 上面的 `finish` 仅预览。用户明确确认并核对保留清单后，才执行 `& $py -B -X utf8 $fc finish $job v1 --confirmed`。要同时保留两个已确认版本就两次命令都用 `v1 v2`。同任务其他已交付版本会被视为弃用，核实意图后操作。清理只针对已登记的任务内容。源文件、目录、成片或登记文件变化时停止，不绕开检查。完成后复核所保留成片的 SHA-256 并报告路径。
- 若进程意外中断，导致任务有未登记内容，保留现场并用 `start` 新建任务。核对新清单中的编号和来源，再复用原本的编排决定。不要手改登记表或删除旧目录。
