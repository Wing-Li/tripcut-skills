"""生成左下角的透明动画题字，直接送入本地 FFmpeg。"""
import math
import os
import subprocess
import sys
from pathlib import Path

import numpy as np

try:
    from PIL import Image, ImageDraw, ImageFilter, ImageFont
except ModuleNotFoundError:
    # 兼容本机虚拟环境复用同一 Python 安装中的 Pillow。
    sys.path.append(str(Path(sys.base_prefix) / "Lib" / "site-packages"))
    try:
        from PIL import Image, ImageDraw, ImageFilter, ImageFont
    except ModuleNotFoundError as exc:
        raise RuntimeError("动画题字需要本地 Pillow，请先检查运行环境") from exc

W, H = 1680, 840
FONTS = Path(os.environ.get("WINDIR", "C:/Windows")) / "Fonts"


def ease(x):
    x = max(0, min(1, x))
    return x*x*(3-2*x)


def lettering(text, face, pt, spacing, outline, limit):
    font = ImageFont.truetype(str(FONTS / face), pt)
    advances = [font.getlength(c) + spacing for c in text]
    mask = Image.new("L", (math.ceil(sum(advances)) + 30, pt*2 + 12))
    draw = ImageDraw.Draw(mask)
    x = 10
    for char, step in zip(text, advances):
        draw.text((round(x), 5), char, font=font, fill=255, stroke_width=outline, stroke_fill=255)
        x += step
    mask = mask.crop(mask.getbbox())
    if mask.width > limit:
        mask = mask.resize((limit, round(mask.height*limit/mask.width)), Image.Resampling.LANCZOS)
    return mask


def layout(card, opening):
    main = lettering(card["title"], "simsun.ttc", 208 if opening else 146,
                     30 if opening else 16, 3 if opening else 2, 1360)
    small = card["subtitle"]
    face = "bahnschrift.ttf" if opening and small.isascii() else "msyh.ttc"
    sub = lettering(small, face, 65 if opening else 58, 4, 1, 1120) if small else None
    x, y = 220, H - 214 - main.height
    sy = y - 82
    yy, xx = np.mgrid[:H:5, :W:5]
    weight = np.exp(-((np.maximum(xx-x-0.54*main.width, 0)/480)**2 +
                      (np.abs(yy-(sy+y+main.height)/2)/300)**2)*.93)
    weight *= np.clip((W-xx)/200, 0, 1)*np.clip(yy/160, 0, 1)*np.clip((H-yy)/145, 0, 1)
    shade = Image.fromarray(np.uint8(153*weight)).resize((W, H), Image.Resampling.BICUBIC)
    return main, sub, x, y, sy, shade


def paint(card, design, t, hlg):
    main, sub, x, y, sy, shade = design
    rel = t - card["start"]
    fading = ease((card["end"]-t)/.53)
    alpha = ease(rel/.52)*fading
    if not alpha:
        return Image.new("RGBA", (W, H))
    im = Image.new("RGBA", (W, H), (7, 16, 24, 0))
    im.putalpha(shade.point(lambda a: round(a*alpha)))
    ivory = (203, 200, 192) if hlg else (255, 252, 239)
    amber = (211, 178, 116) if hlg else (255, 212, 134)

    def put(mask, x, y, opacity):
        if not opacity:
            return
        stamp = Image.new("RGBA", (mask.width+40, mask.height+40))
        ma = Image.new("L", stamp.size)
        ma.paste(mask, (20, 24))
        stamp.putalpha(ma.filter(ImageFilter.GaussianBlur(7)).point(lambda z: round(z*opacity*.86)))
        ink = Image.new("RGBA", mask.size, ivory)
        ink.putalpha(mask.point(lambda z: round(z*opacity)))
        stamp.alpha_composite(ink, (20, 20))
        im.alpha_composite(stamp, (x-20, y-20))

    # 山景用山脊和日轮，其他题材用短线。
    shape = Image.new("RGBA", (216*3, 112*3))
    d = ImageDraw.Draw(shape)
    if card["style"] == "ridge":
        rise = ease((rel-.23)/.46)
        pts = [(7,83), (42,55), (53,59), (88,22), (130,67), (148,50), (191,83)]
        d.line([(a*3,b*3) for a,b in pts], fill=amber+(int(255*fading),), width=16, joint="curve")
        d.line([(261,66), (228,180), (288,147), (318,183)], fill=amber+(int(255*fading),), width=10)
        r = 13*rise
        cy = 23+15*(1-rise)
        d.ellipse(tuple(int(3*a) for a in (142-r,cy-r,142+r,cy+r)), fill=amber+(int(255*fading*rise),))
    else:
        d.line([(24,162), (576,162)], fill=amber+(int(255*fading),), width=14)
    d.rectangle((int(612*ease(rel/.59)), 0, 647, 335), fill=(0,0,0,0))
    im.alpha_composite(shape.resize((216,112), Image.Resampling.LANCZOS), (x-6, sy-54))
    if sub:
        a = ease((rel-.16)/.51)
        put(sub, x+232+round(25*(1-a)), sy-sub.height//2, a*fading)
    a = ease((rel-.13)/.63)
    put(main, x, y+round((1-a)*48-(1-fading)*9), a*fading)
    return im


def dimensions(size):
    scale = min(size[0]/3840, size[1]/2160)
    return tuple(max(2, round(n*scale/2)*2) for n in (W, H))


def stream(cmd, cwd, c, fps, size, hlg):
    card = c["card"]
    design = layout(card, c["at"] == 0)
    dims = dimensions(size)
    static = None
    # 继承错误输出，避免 FFmpeg 的错误管道填满时卡住写入。
    with subprocess.Popen(cmd, cwd=cwd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL) as p:
        try:
            for frame in range(min(c["frames"], math.ceil(card["end"]*float(fps))+1)):
                t = float(frame/fps)
                moving = t < card["start"]+.85 or t > card["end"]-.56
                if moving or static is None:
                    im = paint(card, design, t, hlg)
                    if im.size != dims:
                        im = im.resize(dims, Image.Resampling.LANCZOS)
                    buf = im.tobytes()
                    if not moving:
                        static = buf
                else:
                    buf = static
                p.stdin.write(buf)
            p.stdin.close()
        except BrokenPipeError as exc:
            raise RuntimeError("FFmpeg 提前停止接收动态题字") from exc
        if p.wait():
            raise RuntimeError("动画题字合成失败")
