"""用本地合成素材检验高光片的画面与声音交接。"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "travel-fine-cut" / "scripts"))
from media import binary, ff, read
from timeline import compile_edit


class TransitionTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        for i, color in enumerate(("black", "white")):
            ff("-f", "lavfi", "-i", f"color={color}:s=256x144:r=30:d=4",
               "-f", "lavfi", "-i", f"sine=frequency={440+i*220}:duration=4:sample_rate=48000",
               "-c:v", "libx264", "-c:a", "aac", self.folder / f"{i}.mp4")
        self.job = Path(self.cli("start", self.folder).strip())
        self.sources = read(self.job / "素材.json")

    def cli(self, *args, doc=None):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", ROOT / "travel-highlight-cut/scripts/highlight.py", *args],
            input=json.dumps(doc) if doc else None, capture_output=True, check=True, encoding="utf-8"
        ).stdout

    def test_image_and_sound(self):
        doc = {"title": "柔和衔接", "clips": [
            {"id": "S001", "in": 0.5, "out": 1.5, "why": "起点"},
            {"id": "S002", "in": 0.5, "out": 1.5, "why": "向右展开",
             "transition": {"type": "wipe", "direction": "right", "duration": 0.4, "pre": 0.1},
             "audio_join": {"before_ms": 120, "after_ms": 80, "duck_db": -3}},
            {"id": "S001", "in": 2, "out": 3, "why": "柔焦",
             "transition": {"type": "focus", "duration": 0.4}},
            {"id": "S002", "in": 2, "out": 3, "why": "缓动",
             "transition": {"type": "soft", "duration": 0.4, "before": 0, "post": 0.4}},
        ]}
        self.cli("plan", self.job, "v1", "--max-seconds", "4", doc=doc)
        self.cli("render", self.job, "v1", "--preview")
        out = next((self.job / "v1").glob("预览-*/输出.mp4"))
        data = subprocess.check_output([binary("ffmpeg"), "-v", "error", "-i", out,
                                        "-an", "-pix_fmt", "gray", "-f", "rawvideo", "-"])
        frames = np.frombuffer(data, np.uint8).reshape(120, 144, 256)
        # 每列的亮度应接近一致，检测多线程计算蒙版时可能产生的条纹。
        self.assertLess(frames[29].std(axis=0).max(), 6)
        self.assertGreater(frames[29, :, :20].mean() - frames[29, :, -20:].mean(), 180)
        curve = 255*(1-np.cos(np.pi*(np.arange(12)+0.5)/12))/2
        np.testing.assert_allclose(frames[54:66].mean((1, 2)), 255-curve, atol=5)
        np.testing.assert_allclose(frames[90:102].mean((1, 2)), curve, atol=5)
        pcm = np.fromfile(out.parent / "原声.pcm", "<f4").reshape(4*48000, 2)
        self.assertGreater(pcm[47520:48480].std(), 0.01)
        report = read(out.parent / "核验.json")
        self.assertEqual([v["at"] for v in report["joins"]], [30, 60, 90])
        self.assertEqual(report["video"], report["audio"])

    def test_reject_invalid_handles(self):
        a = {"id": "S001", "in": 3, "out": 4, "why": "素材结尾"}
        b = {"id": "S002", "in": 0, "out": 1, "why": "素材开头"}
        for extra in [{"transition": {"type": "soft", "duration": 0.4, "pre": 0.1}},
                      {"transition": {"type": "focus", "duration": 0.4, "post": 0.1}},
                      {"transition": {"type": "wipe", "duration": 0.5, "direction": "unknown"}},
                      {"audio_join": {"before_ms": 10}}, {"audio_join": {"after_ms": 10}}]:
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                compile_edit(self.job, self.sources, {"title": "越界", "clips": [a, {**b, **extra}]})


if __name__ == "__main__":
    unittest.main()
