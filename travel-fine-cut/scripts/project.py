"""精剪和高光任务各自登记输入、交付版本和清理范围。"""
import math
import re
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path

from media import audio, fingerprint, probe, read, video, write

FINE = "精剪"
HIGHLIGHT = "高光"
MARKERS = {"精剪结果": ".fine-job.json", "高光结果": ".highlight-job.json"}
FORMATS = {".mp4", ".m4v", ".mov", ".mkv", ".mts", ".m2ts", ".avi", ".webm", ".mpg", ".mpeg", ".mxf"}
VERSION = r"v[1-9]\d{0,5}"
ALLOWED = re.compile(
    r"素材.json|(?:图页|语音)-[0-9a-f]{12}/S\d+/(?:语音.json|(?:frames|pages)/"
    r"(?:\d+\.jpg|times\.json|pages\.json))"
    r"|v\d+/(?:决定.json|时间线.json|剪辑表.md|章节.txt|字幕.srt)"
    r"|v\d+/(?:预览|成片)-[0-9a-f]{12}/(?:镜头\d+\.mp4|(?:原声|音乐)\.pcm|片段\.txt|"
    r"输出.mp4|核验.json|接点/(?:\d+\.jpg|pages\.json))"
)


def token():
    return uuid.uuid4().hex[:12]


def plain(p):
    s = p.lstat()
    if stat.S_ISLNK(s.st_mode) or getattr(s, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"检测到链接或重解析点 {p}")
    return s


def inventory(job):
    marker = job / MARKERS[job.parent.name]
    todo, items = [job], {}
    while todo:
        for p in todo.pop().iterdir():
            s = plain(p)
            if p == marker:
                continue
            k = p.relative_to(job).as_posix()
            if stat.S_ISDIR(s.st_mode):
                items[k] = [s.st_ino]
                todo.append(p)
            elif stat.S_ISREG(s.st_mode) and s.st_nlink == 1 and ALLOWED.fullmatch(k):
                items[k] = [s.st_ino, s.st_size, s.st_mtime_ns]
            else:
                raise ValueError(f"发现非任务文件，保留现场 {p}")
    return items


def inputs(root, recursive):
    for p in sorted(root.iterdir()):
        if p.name.startswith(".") or p.name in MARKERS or p.name == "粗剪结果":
            continue
        if p.is_dir():
            if recursive:
                plain(p)
                yield from inputs(p, True)
        elif p.suffix.lower() in FORMATS:
            if not stat.S_ISREG(plain(p).st_mode):
                raise ValueError(f"不是普通文件 {p}")
            yield p


def start(root, recursive, kind=FINE):
    result = kind + "结果"
    plain(root)
    root = root.resolve(strict=True)
    if any(part.startswith(".过程-") or part == "高光结果" for part in root.parts):
        raise ValueError("请选择任务目录和高光结果之外的素材")
    if kind == HIGHLIGHT and root.is_file():
        if recursive or root.suffix.lower() not in FORMATS:
            raise ValueError("指定单个视频时请使用支持的视频格式并省略 --recursive")
        selected = [root]
        root = root.parent
    elif root.is_dir() and root.name not in MARKERS:
        selected = inputs(root, recursive)
    else:
        raise ValueError("请指定素材目录")
    sources = {}
    for i, p in enumerate(selected, 1):
        info = probe(p)
        v = video(info)
        d = float(v.get("duration", info["format"].get("duration", 0)))
        if not math.isfinite(d) or d <= 0:
            raise ValueError(f"时长无效 {p}")
        key = f"S{i:03d}"
        sources[key] = dict(path=str(p), duration=d, video=v, audio=audio(info),
                            fingerprint=fingerprint(p))
    if not sources:
        raise ValueError("未找到视频，请核对目录和递归范围")
    parent = root / result
    parent.mkdir(exist_ok=True)
    plain(parent)
    job = parent / (".过程-" + token())
    job.mkdir()
    write(job / "素材.json", sources)
    write(job / MARKERS[result], dict(job=str(job), files=inventory(job), delivered={},
                                      catalog=fingerprint(job / "素材.json")["sha256"]))
    print(job)


def load(job, kind=FINE):
    if not re.fullmatch(r"\.过程-[0-9a-f]{12}", job.name) or job.parent.name != kind + "结果":
        raise ValueError(f"需指定 start 创建的{kind}任务")
    marker = job / MARKERS[job.parent.name]
    for p in [job.parent, job, marker]:
        plain(p)
    data = read(marker)
    if (job.resolve(strict=True) != job or data["job"] != str(job)
            or inventory(job) != data["files"]
            or fingerprint(job / "素材.json")["sha256"] != data["catalog"]):
        raise ValueError("任务路径、清单或过程文件发生了变化，停止操作")
    sources = read(job / "素材.json")
    root = job.parent.parent
    for m in sources.values():
        p = Path(m["path"])
        if (not p.is_relative_to(root) or p.is_relative_to(job.parent)
                or p.resolve(strict=True) != p or p.suffix.lower() not in FORMATS
                or any(m["fingerprint"][k] != v for k, v in fingerprint(p, False).items())):
            raise ValueError(f"素材路径或属性已变动 {p}")
    return data, sources


@contextmanager
def track(job, data):
    """只在本次命令新建的目录内登记文件。任务串行执行。"""
    before = data["files"]
    made = []
    try:
        yield made
    finally:
        now = inventory(job)
        if (any(now.get(k) != v for k, v in before.items())
                or any(not any((job / k).is_relative_to(d) for d in made)
                       for k in now.keys() - before.keys())):
            raise ValueError("任务中出现了其他变动，停止登记")
        data["files"] = now
        tmp = job / (".登记-" + token())
        write(tmp, data)
        tmp.replace(job / MARKERS[job.parent.name])


def create(folder, made):
    folder.mkdir()
    made.append(folder)
    return folder


def version(job, name):
    if not re.fullmatch(VERSION, name):
        raise ValueError("版本号应为 v1、v2 等")
    return job / name


def target(job, name):
    version(job, name)
    kind = job.parent.name.removesuffix("结果")
    return job.parent / f"{job.parent.parent.name}_{kind}_{name}_{job.name[-12:]}.mp4"


def finish(job, data, keep, confirmed, kind=FINE):
    if job.parent.name != kind + "结果":
        raise ValueError("任务类型不符，停止清理")
    delivered = data["delivered"]
    if not keep or not set(keep) <= delivered.keys():
        raise ValueError("没有找到要保留的已验证成片")
    remove = []
    for name, rec in delivered.items():
        p = target(job, name)
        s = plain(p)
        if (not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_ino != rec["ino"]
                or fingerprint(p) != rec["fingerprint"]):
            raise ValueError(f"成片已变更，停止清理 {p}")
        if name not in keep:
            remove.append(p)
        print("保留" if name in keep else "清理未选版本", p)
    print("本次过程目录", job, "登记项", len(data["files"]))
    if not confirmed:
        print("仅预览，未删除任何文件")
        return
    if load(job, kind)[0] != data:
        raise ValueError("任务内容有变，停止清理")
    for p in remove:
        p.unlink()
    for k, item in sorted(data["files"].items(), key=lambda kv: -kv[0].count("/")):
        if len(item) == 1:
            (job / k).rmdir()
        else:
            (job / k).unlink()
    (job / MARKERS[job.parent.name]).unlink()
    job.rmdir()
