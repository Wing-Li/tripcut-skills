"""本地探测、只读指纹和带实际时间码的抽帧。"""
import hashlib
import json
import math
import re
import shutil
import subprocess
import sys
import sysconfig
from pathlib import Path

import cv2
import numpy as np

cv2.setNumThreads(2)


def binary(name):
    suffix = ".exe" if sys.platform == "win32" else ""
    bundled = Path(sysconfig.get_path("purelib")) / "ffmpeg/binaries/bin" / (name + suffix)
    if bundled.is_file():
        return str(bundled)
    path = shutil.which(name)
    if not path:
        raise RuntimeError(f"找不到 {name}，请检查依赖和 PATH")
    return path


def run(cmd, cwd=None):
    p = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True, cwd=cwd,
                       encoding="utf-8", errors="replace")
    if p.returncode:
        raise RuntimeError(f"{Path(cmd[0]).name} 失败\n{p.stderr[-1800:]}")
    return p


def ff(*args, cwd=None, level="error"):
    return run([binary("ffmpeg"), "-hide_banner", "-nostdin", "-nostats", "-n",
                "-v", level, *args], cwd)


def probe(path):
    return json.loads(run([binary("ffprobe"), "-v", "error", "-show_streams",
                           "-show_format", "-of", "json", path]).stdout)


def video(info):
    return next(s for s in info["streams"] if s["codec_type"] == "video"
                and not s.get("disposition", {}).get("attached_pic"))


def audio(info):
    return [s for s in info["streams"] if s["codec_type"] == "audio"]


def fingerprint(path, full=True):
    s = path.stat()
    result = {"size": s.st_size, "mtime_ns": s.st_mtime_ns}
    if full:
        with path.open("rb") as f:
            result["sha256"] = hashlib.file_digest(f, "sha256").hexdigest()
        if fingerprint(path, False) != {k: result[k] for k in ("size", "mtime_ns")}:
            raise ValueError("读取期间原片发生变化")
    return result


def write(path, data):
    with path.open("x", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data, ensure_ascii=False,
                                                            allow_nan=False, indent=2))


def read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def check(job, full=False):
    meta = read(job / "source.json")
    p = Path(meta["path"])
    if not p.is_absolute() or not p.is_file():
        raise ValueError("原片路径无效")
    if any(meta["fingerprint"][k] != v for k, v in fingerprint(p, full).items()):
        raise ValueError("原片已变化，请新建任务重新分析")
    return meta


def stamp(t):
    m, ms = divmod(round(t * 1000), 60000)
    return f"{m//60:02}:{m%60:02}:{ms//1000:02}.{ms%1000:03}"


def load_jpg(p):
    img = cv2.imdecode(np.fromfile(str(p), np.uint8), cv2.IMREAD_COLOR)
    if img is None:
        raise ValueError(f"无法读图 {p}")
    return img


def sheets(frames, folder, cols=4, rows=5, width=320):
    if not frames:
        raise ValueError("没有可查看的画面")
    folder.mkdir()
    h = round(width * frames[0][1].shape[0] / frames[0][1].shape[1])
    pages = []
    for offset in range(0, len(frames), cols * rows):
        part = frames[offset:offset+cols*rows]
        canvas = np.full((math.ceil(len(part)/cols)*(h+24), cols*width, 3), 20, np.uint8)
        for i, (t, img) in enumerate(part):
            x, y = (i % cols)*width, (i // cols)*(h+24)
            canvas[y:y+h, x:x+width] = cv2.resize(img, (width, h), interpolation=cv2.INTER_AREA)
            cv2.putText(canvas, stamp(t), (x+6, y+h+17), cv2.FONT_HERSHEY_SIMPLEX,
                        0.51, (218, 235, 250), 1, cv2.LINE_AA)
        dest = folder / f"{len(pages)+1:03}.jpg"
        with dest.open("xb") as f:
            f.write(cv2.imencode(".jpg", canvas, [cv2.IMWRITE_JPEG_QUALITY, 91])[1])
        pages.append([dest.name, part[0][0], part[-1][0]])
    write(folder / "pages.json", pages)
    return pages


def sample(meta, folder, step, width, start=0., end=None, key=False, gpu=False):
    """用实际显示时间选帧，避免按帧号估算可变帧率视频的时间。"""
    if not math.isfinite(step) or step <= 0:
        raise ValueError("抽帧间隔必须为正")
    folder.mkdir()
    opts = ["-hwaccel", "cuda"] if gpu else []
    if key:
        opts += ["-skip_frame", "nokey"]
    if start:
        opts += ["-ss", f"{start:.6f}"]
    opts += ["-i", meta["path"], "-map", "0:V:0", "-an", "-sn", "-dn"]
    if end is not None:
        opts += ["-t", f"{end-start:.6f}"]
    vf = (f"select='isnan(prev_selected_t)+gte(t-prev_selected_t,{step:.7f})',"
          f"scale={width}:{width}:force_original_aspect_ratio=decrease:"
          "force_divisible_by=2:flags=fast_bilinear,setsar=1,showinfo")
    p = ff(*opts, "-vf", vf, "-fps_mode", "passthrough", "-q:v", "3",
           "-threads", "2", "%06d.jpg", cwd=folder, level="info")
    times = [round(start + float(m), 6) for m in
             re.findall(r"Parsed_showinfo_[^\]]*\]\s+n:\s*\d+.*?pts_time:\s*([0-9.eE+-]+)", p.stderr)]
    files = sorted(folder.glob("*.jpg"))
    # -t 对滤镜后的输出生效，showinfo 偶尔会多报告末尾未写入的一帧。
    if not files or len(times) < len(files) or len(times) > len(files)+2:
        raise RuntimeError(f"时间码与图像数不匹配 {len(times)}/{len(files)}")
    times = times[:len(files)]
    if any(b <= a for a, b in zip(times, times[1:])):
        raise RuntimeError("样本时间戳不递增")
    write(folder / "times.json", times)
    return times


def frame(folder, i):
    return load_jpg(folder / f"{i+1:06}.jpg")


def overview(source, job, step, quiet=False):
    source = source.resolve(strict=True)
    if not source.is_file():
        raise ValueError("需指定一个本地文件")
    info = probe(source)
    v = video(info)
    duration = float(info["format"]["duration"])
    if not math.isfinite(duration) or duration <= 0:
        raise ValueError("无法确认时长")
    job.mkdir(parents=True)
    meta = dict(path=str(source), duration=duration, fingerprint=fingerprint(source),
                video=v, audio=audio(info), step=step)
    write(job / "source.json", meta)
    directory = job / "overview-frames"
    step = min(step, max(.1, duration / 12))
    times = sample(meta, directory, step, 480, key=True)
    if max(np.diff([0, *times, duration])) > 2*step:
        directory = job / "overview-full"
        times = sample(meta, directory, step, 480)
    pages = sheets([(t, frame(directory, i)) for i, t in enumerate(times)], job / "overview")
    if not quiet:
        print(f"{stamp(duration)}，共 {len(times)} 帧，{len(pages)} 页，见 {job / 'overview'}")
