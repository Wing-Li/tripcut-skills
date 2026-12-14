# 高光短片操作手册

## 建立任务并看素材

使用项目的 Python 环境和本 Skill 的 `highlight.py`。从 TripCut 项目根目录运行下列 PowerShell 命令。若在其他目录工作，可用 `TRIPCUT_HOME` 指向含虚拟环境的项目目录。本机无模型时跳过 `speech`，结合实际听音检查对白。命令失败时先处理错误。任务串行执行。

```powershell
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8
$OutputEncoding = [System.Text.Encoding]::UTF8
$project = if ($env:TRIPCUT_HOME) { $env:TRIPCUT_HOME } else { $PWD.Path }
$py = Join-Path $project '.venv\Scripts\python.exe'
$hl = Join-Path $project 'travel-highlight-cut\scripts\highlight.py'
if (-not (Test-Path -LiteralPath $hl)) { $hl = Join-Path $HOME '.codex\skills\travel-highlight-cut\scripts\highlight.py' }
$model = Join-Path $project 'models\faster-whisper-base'
$source = 'D:\旅行\山里两日'
$job = & $py -B -X utf8 $hl start $source
if ($LASTEXITCODE -ne 0 -or -not $job) { throw '高光任务创建失败' }
Get-Content -LiteralPath "$job\素材.json" -Raw -Encoding UTF8
& $py -B -X utf8 $hl look $job --step 5
if (Test-Path -LiteralPath "$model\model.bin") { & $py -B -X utf8 $hl speech $job $model --language zh }
& $py -B -X utf8 $hl look $job --ids S001 --span 1 6 --step 0.25
```

只读当前层视频。用户指定包含子目录时给 `start` 加 `--recursive`，自动跳过结果目录和点号开头的目录。要用粗剪版就直接指定粗剪目录。若用户只想用指定的纪念片，`$source` 填该视频文件路径，省略递归选项。不要把整个精剪结果目录中的多版成片混剪。

阅读 `图页-编号/S001/pages/*.jpg` 的实际时码和 `语音-编号/S001/语音.json` 的语音线索。脚本仅识别第一音轨，不能凭转写判断说话人。长片分批查看，多人声和突发动作附近复听并加密取样。把已入选镜头的原声问答逐条核实。

## 决定时长与顺序

以下是三条素材的格式示例。用实看实听后的编号、时码、文字和理由替换，真实任务通常有更多镜头。默认时长是编辑目标。只有用户明确给出硬上限时，才在 `plan` 末尾加 `--max-seconds 90` 等实际秒数。脚本按输出帧数检查上限，导出时再核对封装时长。硬上限建议留一两帧余量。

```powershell
@'
{
  "title":"云开了",
  "fade_out":0.4,
  "clips":[
    {"id":"S002","in":2.1,"out":5.4,"why":"同伴突然停下脚步，抬头叫我看天。","dialogue":[[2.5,3.8,"快看那边！"]]},
    {"id":"S001","in":1.5,"out":6.7,"why":"沿视线从左向右露出山峰，让风声先进入。","transition":{"type":"wipe","direction":"right","duration":0.5,"pre":0.16,"post":0.2},"audio_join":{"before_ms":120,"after_ms":80},"card":{"title":"云开了","start":0.6,"end":4.1,"style":"ridge"}},
    {"id":"S003","in":3.2,"out":7.4,"why":"从远山回到两人的笑脸，挥手结束后收尾。","transition":{"type":"focus","duration":0.42}}
  ]
}
'@ | & $py -B -X utf8 $hl plan $job v1
if ($LASTEXITCODE -ne 0) { throw '检查素材编号、切点和时长上限' }
Get-Content -LiteralPath "$job\v1\剪辑表.md" -Encoding UTF8
```

- `in`、`out` 是源片秒数，出点不含。未用素材在顶层 `"omitted":{"S004":"同一机位重复拍摄"}` 逐一说明。重复使用一段画面要在后一次用 `reprise` 说明必要性。
- `dialogue` 每项为声音源文件的绝对起止秒数和单行对白。跨画面保留另一段现场声可填 `"audio_from":{"id":"S002","in":5.4}`，时长按当前镜头确定。声音和画面要有真实的时空关系。只有计划写出的字幕会合成，原片软字幕轨不会自动继承。
- `card` 使用镜头内相对秒数，持续至少 1.6 秒，在出镜转场前结束。授权配乐在顶层填 `"music":{"path":"D:/音乐/主题曲.wav","gain_db":-20}`，短曲会循环，试听对白和循环点。
- 需要特定画布可在顶层设置 `"size":[1080,1920]`，等比补边。全 HLG 默认保留 10 位 HLG，普通 SDR 输出 H.264。含 PQ 或 HDR 与 SDR 混合时先核实用户能否接受 `"color":"sdr"` 映射。预览使用 SDR。

## 转场与原声

从第二个镜头起，分别在**后一个镜头**上写 `transition` 和 `audio_join`，两者可独立使用。省略前者为直切，省略后者沿用每段的 `fade_ms`。所有效果在已有时长内完成，后面的字幕和章节不会提前。将选择依据写入 `why`。

| 画面关系 | 可试用的设置 | 复查重点 |
|---|---|---|
| 山脊接云海、同色景物 | `{"type":"soft","duration":0.5}` | 地平线是否重叠太久 |
| 近景接远景、回到两人同框 | `{"type":"focus","duration":0.45}` | 人脸和文字在效果前后清晰 |
| 沿窗景、视线或台阶展开 | `{"type":"wipe","duration":0.55,"direction":"up"}` | 新画面推进方向可为 left、right、up、down，默认 right |

这三类效果的 `duration` 按秒换算为帧，至少四帧。默认剪口两边各占约一半。`before` 调整剪口前占用的秒数，剩余时间落在剪口后。例如上句对白字幕持续到剪口，可设 `"before":0`，让效果从下一镜才开始。

**安全余量**决定能用多少额外运动画面。`pre` 表示下一镜入点之前可用的秒数，`post` 表示上一镜出点之后可用的秒数。两项默认零，最多分别覆盖剪口前、后的效果区间。先逐帧复看再填，尤其要查长版里的硬字幕、路人、旧转场和突然变景。缺少余量时脚本短暂保持边缘帧，若动作明显停住就缩短或改直切。保留旧参数 `dissolve` 时须核实上一镜的整段续帧，`dip` 会经黑场过渡。

**环境声**可先试 `"audio_join":{"before_ms":120,"after_ms":100}`。下一段提前 120 毫秒进入，上一段延续 100 毫秒。两侧分别允许 0～1000 毫秒，至少一侧非零。以各自的 `audio_from` 或原镜头音轨为准，逐段试听额外声音。同一音轨连续时平滑改变增益，其他情况用等功率交叉淡化。若剪口中间的碰撞声明显，可在 `audio_join` 里加 `"duck_db":-3` 局部衰减，范围为 -12～0 dB。不得压住对白，遇到无关人声就缩短相应一侧或取消交接。

## 输出、复查、定稿

```powershell
& $py -B -X utf8 $hl render $job v1 --preview
# 查看预览与接点，必要时另建版本调整，确认计划可用再正式导出。
& $py -B -X utf8 $hl render $job v1
```

可用 NVIDIA 时可加 `--nvenc`。默认把核对后的对白写进画面。用户要求可开关字幕时两次渲染均加 `--soft-subtitles`。查看版本内的 `核验.json`、`接点/*.jpg` 和输出片，检查时长、声画、字幕、构图及接点。脚本会重新编码，执行完整解码并核对交付副本的 SHA-256。最终文件为 `高光结果/素材目录名_高光_v1_任务编号.mp4`。

逐项核对剪辑表提示的借用区间。对照 `核验.json` 中的 `joins` 和接点图页，检查转场起点、中间、结束及前后正常帧。再以正常速度听前后两秒，尤其关注突发黑帧、人物重影、字幕残片、环境声断层和音量突变。图页不能替代听音。

改剪时从原版本的 `决定.json` 和 `时间线.json` 定位，修改后通过标准输入提交新版本并重新指定适用的上限。仅调整转场时核对新旧总帧数、帧率、各镜头入点、章节和字幕。不要直接修改任务文件，勿覆盖用户的任何旧成片。

收到明确的高光定稿确认后，运行 `& $py -B -X utf8 $hl finish $job v1` 预览保留和清理清单。按实际版本号列全要保留的高光版本。核对无误再对相同命令追加 `--confirmed`。只清理当前任务的已登记过程和未选高光版本。发现文件变化时停止，不递归删除目录。最后核实交付文件和摘要。
