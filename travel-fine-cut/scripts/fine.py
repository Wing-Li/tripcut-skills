"""多素材旅行纪念片命令行。"""
import argparse
import json
import math
import os
import subprocess
import sys
from pathlib import Path

import project as pj
from media import binary, frame, np, read, sample, sheets, stamp, write


def look(folder, selected, span, step):
    for key, meta in selected.items():
        a, b = span or (0, meta["duration"])
        if not 0 <= a < b <= meta["duration"] or not math.isfinite(step) or step <= 0:
            raise ValueError(f"{key} 区间或采样间隔错误")
        d = folder / key
        d.mkdir()
        gap = min(step, max(.08, (b - a) / 9))
        times = sample(meta, d / "frames", gap, 448, a, b)
        pages = sheets([(t, frame(d / "frames", i)) for i, t in enumerate(times)], d / "pages")
        print(key, len(pages), "页", stamp(times[0]), "至", stamp(times[-1]), d / "pages")


def speech(folder, selected, model, language):
    model = model.resolve(strict=True)
    if not all((model / x).is_file() for x in ("model.bin", "config.json", "tokenizer.json")):
        raise ValueError("请提供完整的本地 Whisper 模型目录")
    os.environ["HF_HUB_OFFLINE"] = "1"
    from faster_whisper import WhisperModel
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    wh = WhisperModel(str(model), device="cpu", compute_type="int8", cpu_threads=4,
                      local_files_only=True)
    vad = VadOptions(min_silence_duration_ms=550, speech_pad_ms=300)
    for key, meta in selected.items():
        if not meta["audio"]:
            print(key, "无音轨")
            continue
        d = folder / key
        d.mkdir()
        raw = subprocess.check_output([binary("ffmpeg"), "-nostdin", "-v", "error", "-i",
                                       meta["path"], "-map", "0:a:0", "-ac", "1", "-ar", "16000",
                                       "-af", "aresample=async=1:first_pts=0", "-f", "f32le", "-"])
        wave = np.frombuffer(raw, dtype="<f4")
        activity = get_speech_timestamps(wave, vad)
        segs, info = wh.transcribe(wave, language=language, beam_size=3, vad_filter=True,
                                   vad_parameters=vad, word_timestamps=True, condition_on_previous_text=False)
        lines = [dict(start=round(s.start, 3), end=round(s.end, 3), text=s.text.strip(),
                      confidence=round(s.avg_logprob, 3)) for s in segs]
        voice = [[s["start"] / 16000, s["end"] / 16000] for s in activity]
        write(d / "语音.json", dict(model=model.name, language=info.language, voice=voice, segments=lines))
        print(key, len(lines), "段", d / "语音.json")


def main(kind=pj.FINE, review=None):
    p = argparse.ArgumentParser(description=f"本地旅行视频编排和{kind}剪辑")
    sub = p.add_subparsers(dest="op", required=True)
    start = sub.add_parser("start", help="读取素材并新建任务")
    start.add_argument("root", type=Path, help="素材目录或单个视频" if kind == pj.HIGHLIGHT else "素材目录")
    start.add_argument("--recursive", action="store_true")
    for op, desc in [("look", "生成带时间码的连续图页"), ("speech", "离线语音识别"),
                     ("plan", "校验编排并生成剪辑表"), ("render", "渲染并核验预览或成片"),
                     ("finish", "预览清理或在确认后清理")]:
        q = sub.add_parser(op, help=desc)
        q.add_argument("job", type=Path)
        if op in ("look", "speech"):
            q.add_argument("--ids", nargs="+")
        if op == "look":
            q.add_argument("--span", nargs=2, type=float)
            q.add_argument("--step", type=float, default=5)
        if op == "speech":
            q.add_argument("model", type=Path)
            q.add_argument("--language")
        if op in ("plan", "render"):
            q.add_argument("version")
        if op == "plan":
            q.add_argument("--edit", type=Path, help="UTF-8 JSON 文件，默认从标准输入读取")
            if review:
                q.add_argument("--max-seconds", type=float, help="按输出帧数检查时长上限，超限时停止规划")
        if op == "render":
            q.add_argument("--preview", action="store_true")
            q.add_argument("--nvenc", action="store_true")
            mode = q.add_mutually_exclusive_group()
            mode.add_argument("--burn", dest="burn", action="store_true", help="将已核对的字幕写入画面（默认）")
            mode.add_argument("--soft-subtitles", dest="burn", action="store_false", help="改用可开关的 MP4 字幕轨")
            q.set_defaults(burn=True)
        if op == "finish":
            q.add_argument("keep", nargs="+")
            q.add_argument("--confirmed", action="store_true")
    args = p.parse_args()
    if args.op == "start":
        return pj.start(args.root, args.recursive, kind)
    job = args.job.absolute()
    data, sources = pj.load(job, kind)
    if args.op == "finish":
        return pj.finish(job, data, args.keep, args.confirmed, kind)
    with pj.track(job, data) as made:
        if args.op in ("look", "speech"):
            sel = {k: sources[k] for k in (args.ids or sources)}
            if args.op == "look":
                look(pj.create(job / ("图页-" + pj.token()), made), sel, args.span, args.step)
            else:
                speech(pj.create(job / ("语音-" + pj.token()), made), sel, args.model, args.language)
        elif args.op == "plan":
            from timeline import plan
            doc = read(args.edit) if args.edit else json.loads(sys.stdin.buffer.read().decode("utf-8-sig"))
            check = (lambda t: review(t, args.max_seconds)) if review else None
            plan(job, args.version, sources, doc, made, check)
        else:
            from render import render
            render(job, args.version, sources, data, made, args.preview, args.nvenc, args.burn)


def cli(kind=pj.FINE, review=None):
    try:
        main(kind, review)
    except (KeyError, ValueError, RuntimeError, OSError, TypeError) as e:
        sys.exit(f"{kind}停止，请检查输入或任务状态。\n" + str(e))


if __name__ == "__main__":
    cli()
