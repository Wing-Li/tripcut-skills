"""管理原片旁的成片目录，按用户确认的任务和版本清理。"""
import re
import stat
import uuid
from contextlib import contextmanager
from pathlib import Path

from media import check, fingerprint, overview, read, write

RESULTS = "粗剪结果"
MARKER = ".travel-job.json"
JOB = re.compile(r"\.过程-[a-f0-9]{16}")
ARTIFACT = re.compile(
    r"(?:source|flags|voice|speech|packet-index|decisions(?:[-_][\w-]+)?)\.json|metrics\.csv"
    r"|(?:overview(?:-frames|-full)?|scan-frames)/(?:\d+\.jpg|(?:pages|times)\.json)"
    r"|review-[\w-]+/(?:review\.json|(?:frames-)?\d+/(?:\d+\.jpg|(?:pages|times)\.json))"
    r"|cut-[\w-]+/(?:plan\.json|verification\.json|时间表\.md"
    r"|joins/(?:\d+\.jpg|pages\.json)|join-frames/\d+/(?:\d+\.jpg|times\.json))"
)


def reject_link(path):
    info = path.lstat()
    if path.is_symlink() or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"不能通过链接或重解析点处理 {path}")
    return info


def start(source, root, step):
    source = source.resolve(strict=True)
    root = (root or source.parent).resolve(strict=True)
    if not root.is_dir() or not source.is_file() or not source.is_relative_to(root):
        raise ValueError("原片必须位于指定的输入目录中")
    if any(part.casefold() == RESULTS.casefold() or JOB.fullmatch(part) for part in source.parts):
        raise ValueError("跳过成片与任务目录")
    results = root / RESULTS
    results.mkdir(exist_ok=True)
    reject_link(results)
    job = results / (".过程-" + uuid.uuid4().hex[:16])
    overview(source, job, step, quiet=True)
    write(job / MARKER, dict(job=str(job), source=str(source), files=inventory(job)))
    print(job)


def inventory(job):
    """记录目录内部文件的身份，拒绝跟随目录链接。"""
    entries = {}
    todo = [job]
    while todo:
        for p in todo.pop().iterdir():
            s = reject_link(p)
            if p == job / MARKER:
                continue
            if stat.S_ISDIR(s.st_mode):
                todo.append(p)
                value = [s.st_ino]
            elif stat.S_ISREG(s.st_mode):
                value = [s.st_ino, s.st_size, s.st_mtime_ns]
            else:
                raise ValueError(f"任务中有特殊文件 {p}")
            entries[p.relative_to(job).as_posix()] = value
    return entries


def managed(job):
    return JOB.fullmatch(job.name) is not None or (job / MARKER).exists()


def identity(job):
    if not JOB.fullmatch(job.name) or job.parent.name != RESULTS:
        raise ValueError("仅可处理由 start 新建的专用任务")
    reject_link(job.parent)
    reject_link(job)
    reject_link(job / MARKER)
    data = read(job / MARKER)
    source = Path(data["source"])
    if (data["job"] != str(job) or not source.is_relative_to(job.parent.parent)
            or source.is_relative_to(job.parent) or source.resolve(strict=True) != source
            or check(job)["path"] != str(source)):
        raise ValueError("任务路径或原片不匹配")
    return data


@contextmanager
def track(job, decisions=None):
    """只登记这次命令生成的文件和实际提交给 plan 的决策。"""
    if not managed(job):
        yield
        return
    data = identity(job)
    old = inventory(job)
    owned = data["files"]
    if decisions is not None:
        p = decisions.resolve(strict=True)
        if p.parent == job and re.fullmatch(r"decisions(?:[-_][\w-]+)?\.json", p.name):
            owned[p.name] = old[p.name]
    try:
        yield
    finally:
        current = inventory(job)
        for key in current.keys() - old.keys():
            owned[key] = current[key]
        tmp = job / (".index-" + uuid.uuid4().hex)
        write(tmp, data)
        tmp.replace(job / MARKER)


def target(job, version, fallback):
    if not managed(job):
        return fallback
    source = Path(identity(job)["source"])
    stem = f"{source.stem}_粗剪_{version}"
    path = job.parent / (stem + ".mp4")
    index = 1
    while path.exists() or path.is_symlink():
        index += 1
        path = job.parent / f"{stem}_{index}.mp4"
    return path


def delivered(job, cut, report, full=False):
    if not managed(job):
        return cut / "rough.mp4"
    src = Path(identity(job)["source"])
    name = report["result"]
    tag = re.escape(src.stem + "_粗剪_" + cut.name.removeprefix("cut-"))
    if not re.fullmatch(tag + r"(?:_[0-9]+)?\.mp4", name):
        raise ValueError("成片名称与任务不符")
    path = job.parent / name
    s = reject_link(path)
    if (not report["full_decode"] or report["source_after"] != check(job)["fingerprint"]
            or s.st_ino != report["file_id"] or not stat.S_ISREG(s.st_mode)
            or s.st_size != report["bytes"] or path.samefile(src)
            or (full and fingerprint(path)["sha256"] != report["result_sha256"])):
        raise ValueError(f"成片已变化，保留全部任务文件 {path}")
    return path


def finish(job, version, confirmed=False):
    """先核实整个清单，再逐项删除。永不递归删除素材或成片目录。"""
    from render import version_dir
    data = identity(job)
    accepted = version_dir(job, version)
    entries = inventory(job)
    if entries != data["files"] or any(
        not ARTIFACT.fullmatch(key) for key, info in entries.items() if len(info) != 1
    ):
        raise ValueError("过程目录含有未登记或已变动的文件，未执行清理")
    videos = {}
    for p in job.glob("cut-*/verification.json"):
        videos[p.parent] = delivered(job, p.parent, read(p), full=True)
    if accepted not in videos or len(set(videos.values())) != len(videos):
        raise ValueError("找不到唯一、已验证的确认版本")
    keep = videos.pop(accepted)
    print("保留成片", keep)
    print("本任务过程目录", job, "登记项", len(entries))
    for other in videos.values():
        print("同任务未选版本", other)
    if not confirmed:
        print("仅预览，未清理")
        return
    # 只取现场枚举且与任务登记一致的相对路径，不从外部清单拼接待删除路径。
    if inventory(job) != entries or read(job / MARKER) != data:
        raise ValueError("清理前任务内容发生变化")
    for other in videos.values():
        other.unlink()
    for key in sorted(entries, key=lambda k: k.count("/"), reverse=True):
        p = job / key
        if len(entries[key]) == 1:
            p.rmdir()
        else:
            p.unlink()
    (job / MARKER).unlink()
    job.rmdir()
    print("已清理该任务，保留", keep)
