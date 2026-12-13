"""旅行视频筛选与原声粗剪的命令行入口。"""
import argparse
from pathlib import Path
from media import overview
from analysis_frames import scan, review, joins
from workspace import start, finish, track


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    sub = cli.add_subparsers(dest="action", required=True)
    begin = sub.add_parser("start", help="在指定素材目录下创建独立任务并生成概览")
    begin.add_argument("source", type=Path)
    begin.add_argument("--root", type=Path, help="用户指定的素材目录，默认原片所在目录")
    begin.add_argument("--step", type=float, default=12)
    stages = {name: sub.add_parser(name, help=desc) for name, desc in [
        ("overview", "兼容旧式自定任务目录，不支持确认后自动清理"),
        ("finish", "预览清理范围，或在用户确认版本后执行清理"),
        ("scan", "画质和场景扫描"), ("speech", "离线识别第一条音轨"),
        ("review", "输出指定区间的连续图页"), ("plan", "核验决策并对齐关键帧"),
        ("export", "以流复制导出并核验"), ("joins", "查看成片首尾和接缝")]}
    for parser in stages.values():
        parser.add_argument("job", type=Path, help="单片任务目录")
    stages["overview"].add_argument("source", type=Path)
    stages["overview"].add_argument("--step", type=float, default=12)
    stages["scan"].add_argument("--cuda", action="store_true")
    stages["speech"].add_argument("model", type=Path)
    stages["speech"].add_argument("--language")
    r = stages["review"]
    r.add_argument("name", help="新的复查批次名称")
    r.add_argument("--span", type=float, nargs=2, required=True, action="append",
                   metavar=("起始秒", "结束秒"))
    r.add_argument("--step", type=float, default=.5)
    r.add_argument("--width", type=int, default=288)
    r.add_argument("--fresh", action="store_true")
    stages["plan"].add_argument("decisions", type=Path)
    stages["plan"].add_argument("version")
    stages["export"].add_argument("version")
    stages["joins"].add_argument("version")
    stages["finish"].add_argument("version")
    stages["finish"].add_argument("--confirmed", action="store_true", help="仅在用户已确认成片后使用")
    stages["export"].add_argument("--cuda", action="store_true")
    args = cli.parse_args()
    if args.action == "start":
        return start(args.source, args.root, args.step)
    job = args.job.absolute()
    if args.action == "overview":
        return overview(args.source, job, args.step)
    if args.action == "finish":
        return finish(job, args.version, args.confirmed)
    with track(job, getattr(args, "decisions", None)):
        run_stage(job, args)


def run_stage(job, args):
    if args.action == "scan":
        scan(job, args.cuda)
    elif args.action == "review":
        review(job, args.name, args.span, args.step, args.width, args.fresh)
    elif args.action == "joins":
        joins(job, args.version)
    elif args.action == "speech":
        from speech import transcribe
        transcribe(job, args.model, args.language)
    else:
        from render import plan, export
        if args.action == "plan":
            plan(job, args.decisions, args.version)
        else:
            export(job, args.version, args.cuda)


if __name__ == "__main__":
    main()
