"""把主代理写出的剪辑决定编译成按帧计数的时间线。"""
import math
import re
from fractions import Fraction
from pathlib import Path

import project as pj
from media import audio, fingerprint, probe, read, stamp, write

EFFECTS = {"dip": "淡黑", "dissolve": "叠化", "soft": "缓入缓出叠化",
           "focus": "柔焦叠化", "wipe": "柔边划过"}


def words(v):
    if not isinstance(v, str) or not v.strip() or any(ord(c) < 32 for c in v):
        raise ValueError("请填写非空的单行文字")
    return v.strip()


def num(v, lo, hi):
    if type(v) not in (int, float) or not math.isfinite(v) or not lo <= v <= hi:
        raise ValueError(f"数值 {v} 应在 {lo} 到 {hi} 之间")
    return v


def fields(obj, allowed):
    if not isinstance(obj, dict) or set(obj) - set(allowed.split()):
        raise ValueError(f"不能识别的字段，仅支持 {allowed}")


def display(v):
    rot = next((s["rotation"] for s in v.get("side_data_list", []) if "rotation" in s), 0)
    dims = [v["width"], v["height"]]
    return dims[::-1] if int(rot) % 180 else dims


def color(v):
    t = v.get("color_transfer")
    if t in ("arib-std-b67", "smpte2084"):
        if (v.get("color_space"), v.get("color_primaries")) != ("bt2020nc", "bt2020"):
            raise ValueError("HDR 色彩信息不完整，需先核实")
        return "hlg" if t == "arib-std-b67" else "pq"
    if t not in (None, "bt709", "smpte170m", "iec61966-2-1", "bt470bg"):
        raise ValueError(f"需先核实源片色彩 {t}")
    return "sdr"


def soft_join(prev, c, tr, n, sources, fps, notes):
    """左右两段都在原时间轴上。只读取明确复看过的镜外余量。"""
    fields(tr, "type duration before pre post" + (" direction" if tr["type"] == "wipe" else ""))
    direction = tr.get("direction", "right")
    if direction not in ("left", "right", "up", "down"):
        raise ValueError("柔边划过方向应为 left、right、up 或 down")
    if n < 4:
        raise ValueError("柔和转场至少需要四帧")
    left = round(num(tr.get("before", tr["duration"]/2), 0, tr["duration"]) * fps)
    right = n - left
    pre, post = (round(num(tr.get(k, 0), 0, tr["duration"]) * fps) for k in ("pre", "post"))
    if pre > left or post > right:
        raise ValueError("经核实的前伸和后延帧数不能超过各自的转场区间")
    begin = c["in"] - float(pre/fps)
    end = prev["in"] + float(prev["frames"]/fps)
    if begin < -1e-6 or (post and end + float(post/fps) > sources[prev["id"]]["duration"] + 1e-6):
        raise ValueError("柔和转场超出素材边界，请减少 pre 或 post")
    effect = dict(type=tr["type"], frames=n, direction=direction)
    if left:
        prev["exit"] = dict(**effect, length=left, offset=0, id=c["id"],
                            start=max(0, begin), extra=pre)
    if right:
        skip = 0 if post else min(prev["frames"], math.ceil(fps/2))
        c["enter"] = dict(**effect, length=right, offset=left, id=prev["id"],
                          start=end-float(skip/fps), extra=post, skip=skip)
    if pre:
        notes.append(f"复看入镜前 {c['id']} {begin:.3f} 至 {c['in']:.3f} 秒，排除旧字幕和跳切")
    if post:
        notes.append(f"复看出镜后 {prev['id']} {end:.3f} 至 {end+float(post/fps):.3f} 秒，排除路人和跳切")


def audio_join(prev, c, sources, fps, notes):
    join = c["audio_join"]
    fields(join, "before_ms after_ms duck_db")
    before, after = (round(num(join.get(k, 0), 0, 1000)*48) for k in ("before_ms", "after_ms"))
    span = before + after
    if span < 2:
        raise ValueError("原声交接需设置 before_ms 或 after_ms")
    a, b = (clip.get("audio_from", clip) for clip in (prev, c))
    stop = a["in"] + float(prev["frames"]/fps)
    start = b["in"] - before/48000
    if (not sources[a["id"]]["audio"] or not sources[b["id"]]["audio"] or start < -1e-6
            or stop + after/48000 > sources[a["id"]]["duration"] + 1e-6):
        raise ValueError("原声交接缺少音轨或超出声音来源，请缩短或取消交接")
    continuous = (a["id"] == b["id"] and prev["track"] == c["track"]
                  and abs(stop-b["in"]) < 0.5/48000)
    prev["audio_tail"] = after
    c["audio_head"] = before
    c["mix"] = dict(samples=span, continuous=continuous, duck_db=num(join.get("duck_db", 0), -12, 0))
    notes.append(f"复听 {a['id']} {stop-before/48000:.3f} 至 {stop+after/48000:.3f} 秒"
                 f"和 {b['id']} {start:.3f} 至 {b['in']+after/48000:.3f} 秒，检查对白、重音和底噪")


def picture(cuts, sources, fps, head, tail, notes):
    """转场占用两侧已有的帧，绝不挪动后续音画或章节。"""
    cuts[0]["fade_in"] = round(num(head, 0, 5) * fps)
    cuts[-1]["fade_out"] = round(num(tail, 0, 5) * fps)
    for i, c in enumerate(cuts):
        if "audio_join" in c:
            if not i:
                raise ValueError("首镜头没有上一段原声")
            audio_join(cuts[i-1], c, sources, fps, notes)
        if "transition" in c:
            tr = c["transition"]
            if not i or tr["type"] not in EFFECTS:
                raise ValueError("从第二镜头开始可选 " + "、".join(EFFECTS))
            prev = cuts[i-1]
            n = round(num(tr["duration"], 0, 3) * fps)
            if tr["type"] not in ("dip", "dissolve"):
                soft_join(prev, c, tr, n, sources, fps, notes)
                continue
            fields(tr, "type duration")
            if tr["type"] == "dip":
                if n < 4:
                    raise ValueError("淡黑至少需要四帧")
                prev["fade_out"], c["fade_in"] = n//2, n-n//2
            else:
                start = prev["in"] + float(prev["frames"]/fps)
                if n < 2 or start + float(n/fps) > sources[prev["id"]]["duration"]:
                    raise ValueError(f"镜头 {i+1} 叠化太短或上镜头余量不足，请缩短叠化或改直切")
                c["dissolve"] = n
                notes.append(f"复看叠化用的 {prev['id']} {start:.3f} 至 {start+float(n/fps):.3f} 秒，排除跳切和重复")
    for i, c in enumerate(cuts, 1):
        left = c.get("fade_in", 0) + c.get("dissolve", 0) + c.get("enter", {}).get("length", 0)
        right = c.get("fade_out", 0) + c.get("exit", {}).get("length", 0)
        if left + right >= c["frames"] or 1 in (c.get("fade_in"), c.get("fade_out")):
            raise ValueError(f"镜头 {i} 淡变太短或转场占满镜头")
        samples = round((c["at"]+c["frames"])*48000/fps) - round(c["at"]*48000/fps)
        fade = min(round(c.get("fade_ms", 8)*48), round(samples*.15))
        head = c["mix"]["samples"]-c["audio_head"] if "mix" in c else fade
        end = cuts[i]["audio_head"] if "audio_tail" in c else fade
        if head + end >= samples:
            raise ValueError(f"镜头 {i} 两端原声交接重叠，请缩短")
        if "card" in c:
            card = c["card"]
            fields(card, "title subtitle start end style")
            title = words(card["title"])
            sub = words(card["subtitle"]) if "subtitle" in card else ""
            style = card.get("style", "line")
            if len(title) > 12 or len(sub) > 32 or style not in ("ridge", "line"):
                raise ValueError("题字限主标题 12 字、副题 32 字，样式为 ridge 或 line")
            end = num(card["end"], 0, float((c["frames"]-right)/fps))
            start = num(card["start"], 0, end)
            if end-start < 1.6:
                raise ValueError(f"镜头 {i} 的动态题字至少需要 1.6 秒")
            c["card"] = dict(title=title, subtitle=sub, style=style, start=start, end=end)


def compile_edit(job, sources, doc):
    fields(doc, "title clips omitted fps size color captions music fade_in fade_out")
    if not isinstance(doc["clips"], list) or not doc["clips"]:
        raise ValueError("至少需要一个镜头")
    title = words(doc["title"])
    ids = {c["id"] for c in doc["clips"]}
    ids.update(c["audio_from"]["id"] for c in doc["clips"] if "audio_from" in c)
    missing = sources.keys() - ids
    if set(doc.get("omitted", {})) != missing:
        raise ValueError(f"请在 omitted 逐条说明未用素材的原因 {sorted(missing)}")
    for k in missing:
        words(doc["omitted"][k])
    v = sources[doc["clips"][0]["id"]]["video"]
    fps = Fraction(str(doc.get("fps", v["r_frame_rate"])))
    if not 1 <= fps <= 120 or fps.numerator > 1000000:
        raise ValueError("请选择合理的统一帧率")
    size = doc.get("size", display(v))
    if len(size) != 2 or not all(type(n) is int and 64 <= n <= 8192 and n % 2 == 0 for n in size):
        raise ValueError("宽高必须是偶数")
    colors = {color(sources[c["id"]]["video"]) for c in doc["clips"]}
    mode = doc.get("color", next(iter(colors)) if len(colors) == 1 else None)
    if mode not in ("hlg", "sdr") or (mode == "hlg" and colors != {"hlg"}):
        raise ValueError("混合色彩或 PQ 素材需确认后显式选择 sdr，HLG 输出仅接受全 HLG 输入")
    notes, cuts, chapters, spans = [], [], [], {}
    for k in sorted(ids):
        meta = sources[k]
        if len(meta["audio"]) != 1:
            notes.append(f"{k} 有 {len(meta['audio'])} 条音轨，核实音轨选择或静音填充")
        if not meta["video"].get("color_transfer"):
            notes.append(f"{k} 未标注颜色传递函数，按 SDR 处理前需核实")
        for f in sorted(job.glob(f"语音-*/{k}/语音.json")):
            spans[k] = read(f)["voice"]
    frames, timed = 0, []
    for i, c in enumerate(doc["clips"], 1):
        fields(c, "id in out chapter why gain_db track reprise transition card dialogue audio_from highpass_hz fade_ms audio_join")
        k = c["id"]
        meta = sources[k]
        a, b = (num(c[t], 0, meta["duration"]) for t in ("in", "out"))
        length = round((b - a) * fps)
        if length < 2:
            raise ValueError(f"第 {i} 个镜头不足两帧或出点早于入点")
        if any(x["id"] == k and min(x["out"], b) > max(x["in"], a) for x in cuts):
            if not c.get("reprise"):
                raise ValueError(f"第 {i} 个镜头重复使用同一段，需说明 reprise 理由")
            words(c["reprise"])
        if "chapter" in c or not chapters:
            chapters.append(dict(at=frames, text=words(c.get("chapter", title))))
        sound_id, begin, end = k, a, b
        if "audio_from" in c:
            src = c["audio_from"]
            fields(src, "id in")
            sound_id = src["id"]
            meta = sources[sound_id]
            begin = num(src["in"], 0, meta["duration"])
            end = begin + float(length / fps)
            if not meta["audio"] or end > meta["duration"] + 1e-6:
                raise ValueError(f"镜头 {i} 缺少足够长的现场原声")
        track = c.get("track", 0)
        if type(track) is not int or not 0 <= track < max(1, len(meta["audio"])):
            raise ValueError(f"第 {i} 个镜头的音轨索引无效")
        if track == 0 and any(x < t < y for t in (begin, end) for x, y in spans.get(sound_id, [])):
            notes.append(f"镜头 {i} {sound_id} 边界落在人声活动区间，复查断句")
        if "highpass_hz" in c:
            num(c["highpass_hz"], 20, 180)
        if "fade_ms" in c:
            num(c["fade_ms"], 1, 1000)
        if c.get("dialogue") and not meta["audio"]:
            raise ValueError(f"镜头 {i} 对白来源没有声音")
        # 对白直接记在声音源片的时间码上。改入点或增删前面的镜头时，自动重排。
        for x, y, text in c.get("dialogue", []):
            x, y = num(x, begin, end), num(y, begin, end)
            timed.append([round(min(float(frames/fps) + (s-begin), float((frames+length)/fps)), 9)
                          for s in (x, y)] + [text])
        cuts.append({**c, "why": words(c["why"]), "track": track, "at": frames,
                     "frames": length, "gain_db": num(c.get("gain_db", 0), -60, 12)})
        frames += length
    duration = float(frames / fps)
    picture(cuts, sources, fps, doc.get("fade_in", 0), doc.get("fade_out", 0), notes)
    if timed and doc.get("captions"):
        raise ValueError("逐镜头 dialogue 与全片 captions 只能选用一种")
    captions = []
    last = 0
    for a, b, text in timed or doc.get("captions", []):
        a, b = num(a, last, duration), num(b, a, round(duration, 9) if timed else duration)
        if round(a*1000) >= round(b*1000):
            raise ValueError("字幕时间无效")
        captions.append([a, b, words(text)])
        last = b
    music = None
    if "music" in doc:
        m = doc["music"]
        fields(m, "path gain_db")
        p = Path(words(m["path"])).resolve(strict=True)
        if (not p.is_file() or p.is_relative_to(job.parent) or p.suffix.lower() not in
                (".mp3", ".m4a", ".wav", ".flac", ".aac", ".ogg", ".opus") or not audio(probe(p))):
            raise ValueError("请选择结果目录外的本地音频文件")
        music = dict(path=str(p), gain_db=num(m.get("gain_db", -20), -60, 0), fingerprint=fingerprint(p))
    return dict(title=title, clips=cuts, fps=str(fps), size=size, color=mode,
                captions=captions, chapters=chapters, music=music, frames=frames,
                duration=duration, notes=notes, omitted=doc.get("omitted", {}))


def plan(job, name, sources, doc, made, check=None):
    t = compile_edit(job, sources, doc)
    if check:
        check(t)
    out = pj.create(pj.version(job, name), made)
    write(out / "决定.json", doc)
    write(out / "时间线.json", t)
    fps = Fraction(t["fps"])
    md = [f"# {t['title']}", "", f"总长 {stamp(t['duration'])}，{t['size']}，{fps} 帧/秒，{t['color']}",
          "", "| 成片入点 | 章节 | 素材 | 素材入点至出点 | 保留与衔接理由 |",
          "|---|---|---|---|---|"]
    chapter = ""
    for c in t["clips"]:
        chapter = c.get("chapter", chapter or t["title"])
        src = Path(sources[c["id"]]["path"]).name
        detail = []
        if "transition" in c:
            tr = c["transition"]
            detail.append(EFFECTS[tr["type"]] + f" {tr['duration']} 秒" + (" " + tr.get("direction", "right") if tr["type"] == "wipe" else ""))
        if "mix" in c:
            detail.append(f"原声交接 {c['mix']['samples']/48:g} 毫秒，中点 {c['mix']['duck_db']:g} dB")
        if "card" in c:
            detail.append("题字「" + c["card"]["title"] + "」")
        if "audio_from" in c:
            detail.append(f"原声 {c['audio_from']['id']} 从 {stamp(c['audio_from']['in'])} 起")
        md.append(f"| {stamp(c['at']/fps)} | {chapter} | {c['id']} {src} | "
                  f"{stamp(c['in'])} – {stamp(c['out'])} | {c['why']} {c.get('reprise', '')} {'，'.join(detail)} |")
    md += ["", "## 未用素材", ""] + [f"- {k} {Path(sources[k]['path']).name}　{v}" for k, v in t["omitted"].items()]
    md += ["", "## 复查提示", ""] + ["- " + v for v in t["notes"]]
    write(out / "剪辑表.md", "\n".join(md) + "\n")
    ch = [";FFMETADATA1"]
    for i, item in enumerate(t["chapters"]):
        end = (t["chapters"] + [{"at": t["frames"]}])[i+1]["at"]
        text = re.sub(r"([\\=;#])", r"\\\1", item["text"])
        ch += ["[CHAPTER]", "TIMEBASE=1/1000", f"START={round(1000*item['at']/fps)}",
               f"END={round(1000*end/fps)}", "title=" + text]
    write(out / "章节.txt", "\n".join(ch) + "\n")
    if t["captions"]:
        lines = [f"{i}\n{stamp(a).replace('.', ',')} --> {stamp(b).replace('.', ',')}\n{text}\n\n"
                 for i, (a, b, text) in enumerate(t["captions"], 1)]
        write(out / "字幕.srt", "".join(lines))
    print(out / "剪辑表.md", stamp(t["duration"]), *t["notes"], sep="\n")
