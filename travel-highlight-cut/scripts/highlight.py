"""旅行高光短片的独立入口与节奏复查，共用本地媒体处理代码。"""
import math
import sys
from fractions import Fraction
from pathlib import Path
from statistics import median


def review(t, maximum):
    """在创建版本前核对时长，给出可复看的实际镜头位置。"""
    fps = Fraction(t["fps"])
    if maximum is not None:
        if not math.isfinite(maximum) or maximum <= 0:
            raise ValueError("时长上限必须为正数")
        if t["frames"] / fps > Fraction(str(maximum)):
            raise ValueError(f"高光片按帧计算为 {t['duration']:.3f} 秒，超过 {maximum:g} 秒。"
                             "请重新取舍事件，保留完整应答。")
        t["max_seconds"] = maximum
    cuts = t["clips"]
    lengths = [float(c["frames"]/fps) for c in cuts]
    opening = [f"{i}（{c['id']}）" for i, c in enumerate(cuts, 1) if c["at"]/fps < 5]
    longest = max(range(len(cuts)), key=lambda i: lengths[i])
    t["notes"].extend([
        f"开头五秒涉及镜头 {'、'.join(opening)}，复看动作和声音能否吸引人继续看。",
        f"共 {len(cuts)} 镜，镜头时长中位数 {median(lengths):.2f} 秒。"
        f"最长为第 {longest+1} 镜，始于成片 {float(cuts[longest]['at']/fps):.2f} 秒，"
        f"持续 {lengths[longest]:.2f} 秒。复看是否需要这段停留。",
    ])
    if maximum is None and not 60 <= t["duration"] <= 180:
        t["notes"].append("时长在常用的 1 至 3 分钟之外，以用户要求和素材内容为准。")


def main():
    # 安装时可以只携带共享引擎。项目内默认复用同级目录中的实现。
    here = Path(__file__).resolve().parent
    engine = here / "engine"
    if not engine.is_dir():
        engine = here.parent.parent / "travel-fine-cut" / "scripts"
    if not (engine / "fine.py").is_file():
        sys.exit("缺少 TripCut 共享渲染脚本，请按项目 README 安装同版本的引擎。")
    sys.path.insert(0, str(engine))
    import fine
    if not hasattr(fine, "cli") or not hasattr(fine.pj, "HIGHLIGHT"):
        sys.exit("共享脚本版本过旧，请同步更新 TripCut 的渲染脚本。")
    fine.cli(fine.pj.HIGHLIGHT, review)


if __name__ == "__main__":
    main()
