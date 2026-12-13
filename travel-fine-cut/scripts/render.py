"""按帧导出，逐镜头独立编码画面，统一混音后仅压缩一次声音。"""
import json
import shutil
import subprocess
from fractions import Fraction
from pathlib import Path

import cv2
import numpy as np

import project as pj
from media import audio, binary, ff, fingerprint, probe, read, run, sheets, video, write
from timeline import color


def check_inputs(t, sources):
    ids = {c["id"] for c in t["clips"]}
    ids.update(c["audio_from"]["id"] for c in t["clips"] if "audio_from" in c)
    for k in sorted(ids):
        m = sources[k]
        if fingerprint(Path(m["path"])) != m["fingerprint"]:
            raise ValueError(f"素材已改变 {k}")
    if t["music"] and fingerprint(Path(t["music"]["path"])) != t["music"]["fingerprint"]:
        raise ValueError("配乐文件已改变")


def pixels(meta, fps, size, hlg):
    w, h = size
    filters = [f"fps={fps}:start_time=0:round=near",
               f"scale={w}:{h}:force_original_aspect_ratio=decrease:force_divisible_by=2:flags=lanczos"]
    if color(meta["video"]) != "sdr" and not hlg:
        filters += ["zscale=t=linear:npl=100", "format=gbrpf32le", "zscale=p=bt709",
                    "tonemap=tonemap=mobius:desat=1.5:peak=10",
                    "zscale=t=bt709:m=bt709:r=tv"]
    filters += ["format=" + ("yuv420p10le" if hlg else "yuv420p"),
                f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2", "setsar=1", "tpad=stop_mode=clone:stop_duration=0.12"]
    return filters


def encode(meta, c, path, fps, size, hlg, preview, gpu, burn=False, previous=None):
    inputs = ["-ss", str(c["in"]), "-t", str(c["out"]-c["in"]), "-i", meta["path"]]
    filters = pixels(meta, fps, size, hlg)
    if c.get("fade_in"):
        filters.append(f"fade=t=in:s=0:n={c['fade_in']-1}")
    graph = ["[0:V:0]" + ",".join(filters) + "[b0]"]
    k = 0
    pix = "yuva420p10le" if hlg else "yuva420p"
    fmt = "yuv420p10" if hlg else "yuv420"

    def overlay(pipe, pos):
        nonlocal k
        k += 1
        graph.append(f"[{k}:V:0]{pipe}[ov{k}]")
        graph.append(f"[b{k-1}][ov{k}]overlay={pos}:format={fmt}:eof_action=pass:repeatlast=0[b{k}]")

    if "dissolve" in c:
        prev, source = previous
        n = c["dissolve"]
        start = prev["in"] + float(prev["frames"]/fps)
        inputs += ["-ss", str(start), "-t", str(float(n/fps)), "-i", source["path"]]
        # 只叠前一段源画面的真实续帧，不带入上一段的标题、字幕或声音。
        tail = [x for x in pixels(source, fps, size, hlg) if not x.startswith("tpad=")]
        overlay(",".join(tail + [f"format={pix}", f"fade=t=out:s=0:n={n}:alpha=1"]), "0:0")
    if "card" in c:
        import cards
        w, h = cards.dimensions(size)
        inputs += ["-f", "rawvideo", "-pix_fmt", "rgba", "-s", f"{w}x{h}", "-r", str(fps), "-i", "pipe:0"]
        overlay("format="+pix, "0:main_h-overlay_h-main_h*0.075")
    filters = []
    if burn:
        # 按整片时间读取字幕，再恢复该镜头的本地时钟。输入和输出使用绝对路径。
        ink = "00D1D5D6" if hlg else "00F8FDFF"
        style = (f"FontName=Microsoft YaHei,FontSize=14,Bold=1,PrimaryColour=&H{ink},"
                 "OutlineColour=&H16000000,Outline=0.85,Shadow=0.4,MarginV=17,Alignment=2")
        offset = f"{c['at']}*{fps.denominator}/{fps.numerator}/TB"
        filters += [f"setpts=PTS+round({offset})",
                    f"subtitles=filename=字幕.srt:force_style='{style}'", "setpts=PTS-STARTPTS"]
    if c.get("fade_out"):
        n = c["fade_out"]
        filters.append(f"fade=t=out:s={c['frames']-n}:n={n-1}")
    if filters:
        graph.append(f"[b{k}]" + ",".join(filters) + f"[b{k+1}]")
        k += 1
    if gpu:
        encoder = ["-c:v", "hevc_nvenc" if hlg else "h264_nvenc", "-preset", "p5",
                   "-rc", "vbr", "-cq", "24" if preview else "18", "-b:v", "0",
                   "-pix_fmt", "p010le" if hlg else "yuv420p"]
    else:
        encoder = ["-c:v", "libx265" if hlg else "libx264", "-preset", "veryfast" if preview else "medium",
                   "-crf", "22" if preview else "17", "-threads", "6"]
        if hlg:
            encoder += ["-x265-params", "pools=6:log-level=error"]
    args = ["-filter_complex_threads", "4", *inputs, "-filter_complex", ";".join(graph),
            "-map", f"[b{k}]", "-an", "-sn", "-dn", "-map_metadata", "-1", "-map_chapters", "-1",
            "-frames:v", str(c["frames"]), *encoder, "-bf", "0",
            "-tag:v", "hvc1" if hlg else "avc1", "-color_range", "tv",
            "-color_primaries", "bt2020" if hlg else "bt709",
            "-colorspace", "bt2020nc" if hlg else "bt709", "-color_trc", "arib-std-b67" if hlg else "bt709",
            "-video_track_timescale", str(fps.numerator), "-movie_timescale", str(fps.numerator), path]
    cwd = path.parent.parent if burn else None
    if "card" in c:
        cmd = [binary("ffmpeg"), "-hide_banner", "-nostdin", "-nostats", "-n", "-v", "error", *args]
        cards.stream(cmd, cwd, c, fps, size, hlg)
    else:
        ff(*args, cwd=cwd)
    v = video(probe(path))
    if int(v["nb_frames"]) != c["frames"] or abs(float(v["duration"]) - float(c["frames"]/fps)) > .001:
        raise RuntimeError(f"镜头帧数或时长异常 {path}")


def sound(meta, c, pcm, fps):
    # 按累计帧数计算采样数，防止小数帧率带来的累积漂移。
    ns = round((c["at"] + c["frames"])*48000/fps) - round(c["at"]*48000/fps)
    if not meta["audio"]:
        for start in range(0, ns, 48000):
            pcm.write(bytes(min(48000, ns - start) * 8))
        return
    fade = min(round(c.get("fade_ms", 8)*48), round(ns*.15))
    hp = f"highpass=f={c['highpass_hz']}," if "highpass_hz" in c else ""
    af = (f"aresample=48000:async=1:first_pts=0,{hp}apad,"
          f"atrim=end_sample={ns},volume={c['gain_db']}dB,afade=t=in:ns={fade},"
          f"afade=t=out:ss={ns-fade}:ns={fade}")
    start = c.get("audio_from", c)["in"]
    duration = float(c["frames"]/fps) if "audio_from" in c else c["out"]-c["in"]
    pcm.flush()
    before = pcm.tell()
    subprocess.run([binary("ffmpeg"), "-nostdin", "-v", "error", "-ss", str(start),
                    "-t", str(duration), "-i", meta["path"], "-map", f"0:a:{c['track']}",
                    "-af", af, "-ac", "2", "-ar", "48000", "-f", "f32le", "-"],
                   check=True, stdout=pcm)
    pcm.seek(0, 2)
    if pcm.tell() - before != ns * 8:
        raise RuntimeError("音频采样数不符，请核实所选音轨是否覆盖该片段")


def music_pcm(folder, m, duration):
    # 先解码为有限的立体声采样，再按原声长度补足，避免循环输入导致混音无法退出。
    p = folder / "音乐.pcm"
    ff("-i", m["path"], "-map", "0:a:0", "-t", str(duration), "-ac", "2", "-ar", "48000",
       "-f", "f32le", p)
    goal = (folder / "原声.pcm").stat().st_size
    length = p.stat().st_size
    if not length:
        raise ValueError("配乐解码为空")
    with p.open("r+b") as w, p.open("rb") as r:
        while length < goal:
            r.seek(0)
            w.seek(length)
            left = min(length, goal - length)
            while left:
                chunk = r.read(min(2**20, left))
                if not chunk:
                    raise ValueError("读取配乐时中断")
                w.write(chunk)
                left -= len(chunk)
                length += len(chunk)
            w.flush()
        w.truncate(goal)


def mux(folder, t, hlg):
    args = ["-f", "concat", "-safe", "0", "-i", "片段.txt",
            "-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "原声.pcm",
            "-f", "ffmetadata", "-i", "../章节.txt"]
    maps = ["-map", "0:v:0", "-map", "[a]", "-map_metadata", "-1", "-map_chapters", "2"]
    if t["captions"]:
        args += ["-i", "../字幕.srt"]
        maps += ["-map", "3:s:0", "-c:s", "mov_text", "-metadata:s:s:0", "language=zho",
                 "-disposition:s:0", "default"]
    mix = "[1:a]"
    if t["music"]:
        m = t["music"]
        idx = 4 if t["captions"] else 3
        d = t["duration"]
        fade = min(1.5, d / 3)
        music_pcm(folder, m, d)
        args += ["-f", "f32le", "-ar", "48000", "-ac", "2", "-i", "音乐.pcm"]
        mix = (f"[{idx}:a:0]aresample=48000,atrim=duration={d},asetpts=PTS-STARTPTS,"
               f"volume={m['gain_db']}dB,afade=t=in:d={fade},afade=t=out:st={d-fade}:d={fade}[bg];"
               "[1:a]asplit[original][key];[bg][key]sidechaincompress=threshold=0.04:"
               "ratio=6:attack=15:release=450[quiet];[original][quiet]amix=inputs=2:"
               "duration=first:normalize=0,")
    mix += "alimiter=limit=0.94:level=0:latency=1[a]"
    ff(*args, "-filter_complex", mix, *maps, "-metadata", "title=" + t["title"],
       "-c:v", "copy", "-tag:v", "hvc1" if hlg else "avc1", "-c:a", "aac", "-b:a", "256k",
       "-ac", "2", "-ar", "48000", "-movflags", "+faststart", "输出.mp4", cwd=folder)


def verify(p, t, size, hlg):
    info = probe(p)
    v, a = video(info), audio(info)
    chapters = json.loads(run([binary("ffprobe"), "-v", "error", "-show_chapters", "-of", "json", p]).stdout)["chapters"]
    sub = [s for s in info["streams"] if s["codec_type"] == "subtitle"]
    expect = ("hevc", "yuv420p10le", "arib-std-b67", "bt2020", "bt2020nc") if hlg else (
        "h264", "yuv420p", "bt709", "bt709", "bt709")
    if (tuple(v.get(k) for k in ("codec_name", "pix_fmt", "color_transfer", "color_primaries", "color_space")) != expect
            or [v["width"], v["height"]] != size or int(v["nb_frames"]) != t["frames"]
            or len(a) != 1 or a[0]["codec_name"] != "aac" or a[0]["channels"] != 2
            or a[0]["sample_rate"] != "48000" or bool(sub) != bool(t["captions"])
            or [ch["tags"]["title"] for ch in chapters] != [ch["text"] for ch in t["chapters"]]
            or abs(float(v["duration"]) - t["duration"]) > .005
            or abs(float(a[0]["duration"]) - t["duration"]) > .05
            or abs(float(info["format"]["duration"]) - t["duration"]) > .06):
        raise RuntimeError(f"音视频、时长、字幕或章节与计划不一致，请核查 {p}")
    ff("-xerror", "-i", p, "-map", "0:V:0", "-map", "0:a:0", "-f", "null", "-")
    return dict(full_decode=True, size=size, format=expect, frames=t["frames"],
                video=float(v["duration"]), audio=float(a[0]["duration"]), chapters=len(chapters),
                subtitles=bool(sub), sha256=fingerprint(p)["sha256"])


def joins(p, t):
    fps = Fraction(t["fps"])
    indices = {0, t["frames"] - 1}
    for c in t["clips"][1:]:
        indices.update([c["at"] - 1, c["at"]])
    for c in t["clips"]:
        at = c["at"]
        n = c.get("dissolve") or c.get("fade_in")
        if n:
            indices.update([at+n//2, at+n])
        if c.get("fade_out"):
            indices.add(at+c["frames"]-c["fade_out"])
        if "card" in c:
            card = c["card"]
            indices.add(at+round((card["start"]+card["end"])*fps/2))
    imgs = []
    for i in sorted(indices):
        at = float(i/fps)
        buf = subprocess.check_output([binary("ffmpeg"), "-nostdin", "-v", "error",
                                       "-ss", f"{max(0, at-.001):.7f}", "-i", p,
                                       "-map", "0:V:0", "-frames:v", "1", "-vf",
                                       "scale=384:384:force_original_aspect_ratio=decrease",
                                       "-c:v", "mjpeg", "-f", "image2pipe", "-"])
        imgs.append((at, cv2.imdecode(np.frombuffer(buf, np.uint8), cv2.IMREAD_COLOR)))
    sheets(imgs, p.parent / "接点", cols=2, rows=6, width=min(400, imgs[0][1].shape[1]))


def render(job, name, sources, data, made, preview, gpu, burn=False):
    ver = pj.version(job, name)
    dest = pj.target(job, name)
    if not preview and (name in data["delivered"] or dest.exists() or dest.is_symlink()):
        raise ValueError("该版本已存在，禁止覆盖，请使用新版本号")
    t = read(ver / "时间线.json")
    burned = len(t["captions"]) if burn else 0
    if burned:
        if not (ver / "字幕.srt").is_file():
            raise ValueError("缺少已编排的字幕")
        t = {**t, "captions": []}
    check_inputs(t, sources)
    fps = Fraction(t["fps"])
    size = t["size"]
    if preview:
        ratio = min(1, 1280/max(size), 720/min(size))
        size = [max(2, round(dim*ratio/2)*2) for dim in size]
    hlg = not preview and t["color"] == "hlg"
    folder = pj.create(ver / (("预览-" if preview else "成片-") + pj.token()), made)
    files = ["ffconcat version 1.0"]
    with (folder / "原声.pcm").open("xb") as pcm:
        for i, c in enumerate(t["clips"], 1):
            path = folder / f"镜头{i:05d}.mp4"
            meta = sources[c["id"]]
            prev = t["clips"][i-2] if i > 1 else None
            previous = (prev, sources[prev["id"]]) if prev else None
            encode(meta, c, path, fps, size, hlg, preview, gpu, bool(burned), previous)
            sound(sources[c.get("audio_from", c)["id"]], c, pcm, fps)
            files += [f"file '{path.name}'", f"duration {float(c['frames']/fps):.9f}"]
            print("镜头", i, "/", len(t["clips"]), c["id"], flush=True)
    write(folder / "片段.txt", "\n".join(files) + "\n")
    mux(folder, t, hlg)
    tmp = folder / "输出.mp4"
    report = verify(tmp, t, size, hlg)
    report["burned_dialogue"] = burned
    report["cards"] = sum("card" in c for c in t["clips"])
    report["transitions"] = sum("transition" in c for c in t["clips"])
    joins(tmp, t)
    check_inputs(t, sources)
    write(folder / "核验.json", report)
    print("已完整解码，接点图页见", folder / "接点")
    if preview:
        print(tmp)
        return
    # 以独占方式在结果目录新建文件，使成片继承该目录权限。
    with tmp.open("rb") as src, dest.open("xb") as out:
        shutil.copyfileobj(src, out, length=2**20)
    fp = fingerprint(dest)
    if fp["sha256"] != report["sha256"]:
        raise ValueError("交付副本校验失败")
    data["delivered"][name] = dict(ino=dest.stat().st_ino, fingerprint=fp)
    print(dest)
