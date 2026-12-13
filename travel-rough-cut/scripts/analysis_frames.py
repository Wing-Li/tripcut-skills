"""画质与场景提示、按时间复查。指标不产生剪辑决定。"""
import csv
import math
import re
import cv2
import numpy as np
from media import check, sample, frame, sheets, read, write


def scan(job, gpu=False):
    meta = check(job)
    folder = job / "scan-frames"
    if not (folder / "times.json").is_file():
        # 约半秒一帧，避免按固定帧数跳过可变帧率视频。
        times = sample(meta, folder, .48, 384, gpu=gpu)
    else:
        times = read(folder / "times.json")
    rows = []
    prev = hist = None
    for i, t in enumerate(times):
        img = frame(folder, i)
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        small = cv2.resize(gray, (96, 54), interpolation=cv2.INTER_AREA)
        new = cv2.calcHist([cv2.cvtColor(img, cv2.COLOR_BGR2HSV)], [0, 1, 2], None,
                           [12, 4, 8], [0, 180, 0, 256, 0, 256])
        new /= new.sum()
        diff = cv2.absdiff(small, prev).mean() if prev is not None else 0
        change = cv2.compareHist(new, hist, cv2.HISTCMP_BHATTACHARYYA) if i else 0
        sharp = cv2.Laplacian(gray, cv2.CV_32F).var()
        rows.append([t, gray.mean(), sharp, diff, change])
        prev, hist = small, new
    data = np.array(rows)
    flags = {}
    def add(name, a, b):
        spans = flags.setdefault(name, [])
        if spans and a <= spans[-1][1]+.55:
            spans[-1][1] = b
        else:
            spans.append([a, b])
    floor = min(75, float(np.percentile(data[:, 2], 10))*.65)
    for i, (t, light, sharp, diff, change) in enumerate(rows):
        a, b = times[max(0, i-1)], times[i+1] if i+1 < len(times) else meta["duration"]
        if light < 25 or light > 230:
            add("极暗或极亮", a, b)
        if sharp < max(8, floor):
            add("低细节", a, b)
        if i and diff < 2.5:
            add("近静止", a, b)
        window = data[max(i-7, 0):i+8, 4]
        if change > max(.34, 1.9*np.median(window)) and diff > 15:
            add("疑似转场或快速转向", a, b)
        if diff > 48:
            add("强运动或遮挡", a, b)
    for name in flags:
        threshold = {"低细节": 1.4, "近静止": 4}.get(name, 0)
        flags[name] = [[round(a, 3), round(b, 3)] for a, b in flags[name] if b-a >= threshold]
    flags["采样空隙"] = [[a, b] for a, b in zip([0]+times, times+[meta["duration"]]) if b-a > 1.1]
    with (job / "metrics.csv").open("x", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["秒", "亮度", "拉普拉斯方差", "灰度差", "直方图距离"])
        w.writerows(np.round(data, 4))
    write(job / "flags.json", flags)
    print(len(rows), "帧", {k: len(v) for k, v in flags.items()})


def review(job, name, spans, step=.5, width=288, fresh=False):
    meta = check(job)
    if not re.fullmatch(r"[a-zA-Z0-9_-]+", name) or not .04 <= step <= 60 or not 160 <= width <= 960:
        raise ValueError("复查名仅用字母、数字、下划线或短横线，检查步长和尺寸")
    out = job / ("review-" + name)
    out.mkdir()
    folder = job / "scan-frames"
    times = read(folder / "times.json")
    records = []
    for i, (a, b) in enumerate(spans, 1):
        if not 0 <= a < b <= meta["duration"]:
            raise ValueError("复查区间越界")
        if fresh or step < .48 or width > 384:
            cache = out / f"frames-{i:03}"
            pts = sample(meta, cache, step, max(width, 480), start=a, end=b)
        else:
            cache, pts = folder, times
        selected = []
        for j, t in enumerate(pts):
            if a <= t < b and (not selected or t-selected[-1][0] >= step-.03):
                selected.append((t, frame(cache, j)))
        if not selected:
            raise ValueError("抽样为空，使用 --fresh 重新抽取")
        pages = sheets(selected, out / f"{i:03}", cols=max(1, min(6, 1280//width)),
                       rows=max(1, min(9, int(1080/(width*selected[0][1].shape[0]/selected[0][1].shape[1]+24)))),
                       width=width)
        stamps = [p[0] for p in selected]
        records.append(dict(start=a, end=b, count=len(stamps), pages=len(pages),
                            max_gap=round(float(max(np.diff([a, *stamps, b]))), 4)))
    write(out / "review.json", records)
    print(out, records)


def joins(job, version):
    """每一行对应成片开头、一个接缝或结尾。"""
    from render import version_dir
    from workspace import delivered
    cut = version_dir(job, version)
    report = read(cut / "verification.json")
    output = delivered(job, cut, report)
    length = report["duration"]
    folder = cut / "join-frames"
    folder.mkdir()
    entries = []
    for i, offset in enumerate([*report["output_offsets"], length]):
        start = max(0, min(length-1.1, offset-.5))
        cache = folder / str(i)
        pts = sample({"path": str(output)}, cache, .2, 384,
                     start=start, end=min(length, start+1.1))
        for target in (.1, .38, .62, .92):
            j = min(range(len(pts)), key=lambda n: abs(pts[n]-start-target))
            entries.append((pts[j], frame(cache, j)))
    print(sheets(entries, cut / "joins", cols=4, rows=6, width=272))
