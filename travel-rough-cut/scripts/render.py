"""核验模型的逐段决策，按关键帧向外扩展，以 FFmpeg 复制压缩流。"""
import bisect
import json
import math
import os
import re
import shutil
import statistics
import tempfile
from contextlib import contextmanager
from pathlib import Path

from media import audio, video, check, probe, ff, read, write, stamp, binary, run, fingerprint
from workspace import managed, target
from packets import packets, source_tracks


def version_dir(job, version):
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", version):
        raise ValueError("版本号只能包含字母、数字、短横线、下划线")
    return job / ("cut-" + version)


def validate(job, meta, doc):
    if doc["sha256"] != meta["fingerprint"]["sha256"]:
        raise ValueError("决策和视频不匹配")
    if not (job / "flags.json").is_file():
        raise ValueError("需要先完成全片扫描")
    reviewed = []
    for path in job.glob("review-*/review.json"):
        reviewed += [s for s in read(path) if s["max_gap"] <= 1.1]
    voices = read(job / "voice.json") if (job / "voice.json").is_file() else None
    last, keep = 0, []
    for row in doc["segments"]:
        a, b = row["start"], row["end"]
        if not (a == last and a < b <= meta["duration"] and math.isfinite(b)):
            raise ValueError(f"时间线有空隙、重叠或越界，检查 {last} 秒处")
        if not row["reason"].strip():
            raise ValueError("每段都需提供判断依据")
        if row["action"] == "omit":
            cursor = a
            for s in sorted(reviewed, key=lambda s: s["start"]):
                if s["start"] <= cursor:
                    cursor = max(cursor, s["end"])
            if cursor < b:
                raise ValueError(f"拟略过的 {a} 至 {b} 秒缺少连续复查图页")
            if meta["audio"] and (voices is None or len(meta["audio"]) > 1 or any(
                    x < b+1 and y > a-1 for x, y in voices)):
                if not row.get("sound_review", "").strip():
                    raise ValueError(f"{a} 至 {b} 秒需另行核实声音或保留")
        elif row["action"] in ("keep", "uncertain"):
            keep.append((a, b))
        else:
            raise ValueError("未知决策类型")
        last = b
    if not keep or abs(last - meta["duration"]) > .001:
        raise ValueError("时间线需覆盖整片并至少保留一段")
    return keep


def align(keep, track, length):
    keys = sorted((p[0], i) for i, p in enumerate(track) if p[3] and p[0] >= 0)
    if not keys or keys[0][0] > .1:
        raise ValueError("无法确定首个可用关键帧，请核实起始时间")
    points = [p for p, _ in keys]
    spans = []
    for start, end in keep:
        first = max(0, bisect.bisect_right(points, start)-1)
        after = bisect.bisect_left(points, end)
        a, i = keys[first]
        b, j = keys[after] if after < len(keys) else (length, len(track))
        if spans and i <= spans[-1]["stop"]:
            if j > spans[-1]["stop"]:
                spans[-1].update(end=b, stop=j)
        else:
            spans.append(dict(start=a, end=b, first=i, stop=j))
    return spans


def plan(job, decisions, version):
    meta, doc = check(job), read(decisions)
    keep = validate(job, meta, doc)
    info = probe(meta["path"])
    if abs(float(info["format"].get("start_time", 0))) > .001:
        raise ValueError("容器起点非零，需要专门校准后才能复制")
    spans = align(keep, source_tracks(job, meta)[0], meta["duration"])
    if doc.get("strict"):
        for row in doc["segments"]:
            if row["action"] == "omit" and any(
                s["start"] < row["end"] and s["end"] > row["start"] for s in spans
            ):
                raise ValueError("硬性切点与关键帧冲突，无重编码会多保留内容，已停止")
    dest = version_dir(job, version)
    dest.mkdir()
    write(dest / "plan.json", dict(decisions=doc, aligned=spans))
    length = sum(s["end"]-s["start"] for s in spans)
    summary = (f'原片 {stamp(meta["duration"])}，对齐关键帧后预计保留 {len(spans)} 段，'
               f'共 {stamp(length)}，占原片 {length/meta["duration"]:.1%}。')
    lines = ["# 旅行视频粗剪时间表", "", Path(meta["path"]).name, "", summary, "",
             "## 逐段筛选", "", "|原片起点|原片终点|建议|画面与声音依据|",
             "|---|---|---|---|"]
    labels = {"keep": "保留", "uncertain": "存疑保留", "omit": "略过"}
    for r in doc["segments"]:
        why = (r["reason"] + " " + r.get("sound_review", "")).strip().replace("|", "｜").replace("\n", " ")
        lines.append(f'|{stamp(r["start"])}|{stamp(r["end"])}|{labels[r["action"]]}|{why}|')
    lines += ["", "## 按关键帧向外扩展后的保留范围", "",
              "时间均相对原片，右端不含。音频包边界与容器时长会有微小差异。", ""]
    for i, r in enumerate(spans, 1):
        lines.append(f'{i}. {stamp(r["start"])} 至 {stamp(r["end"])}')
    write(dest / "时间表.md", "\n".join(lines)+"\n")
    print(dest, summary)


def mux_options(meta):
    args = ["-map", "0:V:0", "-map", "0:a?", "-c", "copy", "-map_chapters", "-1",
            "-write_tmcd", "0"]
    tag = meta["video"].get("codec_tag_string")
    if tag in ("hvc1", "hev1", "avc1"):
        args.extend(["-tag:v", tag])
    return args


def remux(meta, spans, track, work, output):
    opts = mux_options(meta)
    files = []
    delayed = bool(meta["video"].get("has_b_frames"))
    edges = []
    for i, s in enumerate(spans):
        name = f"part-{i:04}.mp4"
        files.append(f"file {name}\n")
        start = s["start"]
        args = ["-ss", f"{start:.6f}", "-i", meta["path"]]
        if s["stop"] < len(track):
            # FFmpeg 以解码时间截断，含 B 帧时下个关键帧的 DTS 可早于 PTS。
            limit = track[s["stop"]][1] - start
            if limit <= 0:
                raise ValueError("片段太短，无法独立解码")
            args.extend(["-t", f"{limit:.6f}"])
        ff(*args, *opts, "-avoid_negative_ts", "disabled" if delayed else "make_zero",
           name, cwd=work)
        if delayed and meta["audio"]:
            # 保留 B 帧解码预卷，以实际音频包边界控制拼接间隔。
            raw = run([binary("ffprobe"), "-v", "error", "-select_streams", "a:0",
                       "-show_packets", "-show_entries", "packet=pts_time,duration_time:packet_side_data=",
                       "-of", "json", work / name])
            tr = json.loads(raw.stdout)["packets"]
            edges.append((float(tr[0]["pts_time"]), float(tr[-1]["pts_time"]) +
                          float(tr[-1]["duration_time"])))
    for i in range(len(edges)-1):
        files[i] += f"duration {edges[i][1]-edges[i+1][0]:.6f}\n"
    write(work / "join.txt", "".join(files))
    # 仅拼接本次程序创建的固定文件名，禁止外部清单和自动码流转换。
    ff("-f", "concat", "-safe", "1", "-auto_convert", "0", "-i", "join.txt",
       *opts, output, cwd=work)


def join_intervals(timelines, offsets):
    checks = []
    for idx, pts in enumerate(timelines):
        pts = sorted(pts)
        if len(pts) < 2:
            continue
        normal = statistics.median(b-a for a, b in zip(pts, pts[1:]))
        for t in offsets[1:]:
            left = bisect.bisect_left(pts, t-.18)
            right = bisect.bisect_right(pts, t+.18)
            gap = max((b-a for a, b in zip(pts[left:right], pts[left+1:right])), default=0)
            extra = round((gap-normal)*1000, 3)
            checks.append(dict(stream=idx, offset=t, max_extra_ms=extra))
            if extra > max(45, normal*1100):
                raise ValueError(f"第 {idx} 轨在 {t} 秒接缝附近时间戳额外间隔 {extra} 毫秒")
    return checks


def verify(meta, source, spans, output):
    info = probe(output)
    v, aud = video(info), audio(info)
    def rotation(stream):
        return next((s["rotation"] % 360 for s in stream.get("side_data_list", [])
                     if "rotation" in s), 0)
    if rotation(meta["video"]) != rotation(v):
        raise ValueError("视频旋转标记不一致")
    if len(aud) != len(meta["audio"]):
        raise ValueError("音轨数量不一致")
    fields = ["codec_name", "width", "height", "pix_fmt", "color_range", "color_space",
              "color_transfer", "color_primaries", "channels", "sample_rate", "channel_layout"]
    for old, new in zip([meta["video"], *meta["audio"]], [v, *aud]):
        if any(old.get(k) != new.get(k) for k in fields):
            raise ValueError("输出编码、画面规格、色彩或音轨参数不一致")
    result = packets(output, [s["index"] for s in [v, *aud]])
    expected = [p[4] for s in spans for p in source[0][s["first"]:s["stop"]]]
    if [p[4] for p in result[0]] != expected:
        raise ValueError("输出画面包与计划不完全一致，请检查关键帧和时间基")
    for tr in result:
        if not tr or any(x[1] >= y[1] for x, y in zip(tr, tr[1:])):
            raise ValueError("存在空轨道或解码时间戳不递增")
    offsets, n = [], 0
    for s in spans:
        offsets.append(result[0][n][0])
        n += s["stop"] - s["first"]
    for src, out in zip(source[1:], result[1:]):
        hashes = {p[4] for p in src}
        if any(p[4] not in hashes for p in out):
            raise ValueError("输出音频包与原始音轨不符")
        # 避开接缝处可跨越边界的少量音频包，逐包核实其余声音的顺序和相对时间。
        pts = [p[0] for p in out]
        for s, offset in zip(spans, offsets):
            for t, _, _, _, h in src:
                if s["start"]+.15 < t < s["end"]-.15:
                    target = t-s["start"]+offset
                    left = bisect.bisect_left(pts, target-.09)
                    right = bisect.bisect_right(pts, target+.09)
                    if not any(p[4] == h for p in out[left:right]):
                        raise ValueError(f"音频时间或内容不符，原片 {t} 秒")
    duration = float(info["format"]["duration"])
    planned = sum(s["end"]-s["start"] for s in spans)
    if abs(duration-planned) > .25*len(spans):
        raise ValueError("总时长偏差异常")
    return dict(duration=duration, video_duration=v.get("duration"),
                joins=join_intervals([[p[0] for p in tr] for tr in result], offsets),
                audio_duration=[a.get("duration") for a in aud], output_offsets=offsets,
                stream_packets=[len(t) for t in result], bytes=output.stat().st_size,
                packet_check="视频压缩包与计划按序逐包一致，音频包均来自原轨，已核对段内时序",
                video={k: v.get(k) for k in fields if k in v})


@contextmanager
def staging(dest):
    # 私有临时目录只放分段。待发布文件直接在目标目录创建，继承与时间表一致的权限。
    with tempfile.TemporaryDirectory(dir=dest, prefix="mux-") as temp:
        work = Path(temp)
        pending = dest.resolve() / f".{work.name}.pending.mp4"
        if pending.exists() or pending.is_symlink():
            raise FileExistsError(pending)
        try:
            yield work, pending
        finally:
            pending.unlink(missing_ok=True)


def export(job, version, gpu):
    dest = version_dir(job, version)
    data = read(dest / "plan.json")
    meta = check(job, True)
    src = source_tracks(job, meta)
    spans = align(validate(job, meta, data["decisions"]), src[0], meta["duration"])
    if spans != data["aligned"]:
        raise ValueError("计划与原片索引不符")
    if shutil.disk_usage(dest).free < 2.1 * meta["fingerprint"]["size"]:
        raise ValueError("空间不足以同时容纳分段和输出，请更换任务盘")
    output = target(job, version, dest / "rough.mp4")
    if output.exists() or output.is_symlink() or (dest / "verification.json").exists():
        raise FileExistsError("粗剪已存在，请使用新版本号")
    with staging(output.parent) as (work, pending):
        remux(meta, spans, src[0], work, pending)
        report = verify(meta, src, spans, pending)
        print("压缩包校验通过，开始完整解码", flush=True)
        args = ["-hwaccel", "cuda"] if gpu else []
        p = ff("-xerror", *args, "-i", pending, "-map", "0:V:0", "-map", "0:a?",
               "-f", "null", "-")
        if p.stderr.strip():
            raise RuntimeError(p.stderr[-1000:])
        report.update(source_after=check(job, True)["fingerprint"], full_decode=True)
        if managed(job):
            report.update(result=output.name, result_sha256=fingerprint(pending)["sha256"],
                          file_id=pending.stat().st_ino)
        # Windows 的同目录重命名拒绝覆盖已有文件，其他系统用排他硬链接发布。
        if os.name == "nt":
            pending.rename(output)
        else:
            output.hardlink_to(pending)
        write(dest / "verification.json", report)
        print(output, stamp(report["duration"]))
