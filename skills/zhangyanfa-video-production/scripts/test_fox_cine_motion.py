"""Synthetic, offline integration tests for shot analysis + continuity scoring."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

try:
    import cv2
    import numpy as np
    import fox_cine_motion as m
except ModuleNotFoundError as exc:
    if exc.name not in ("numpy", "cv2"):
        raise
    raise unittest.SkipTest("optional cine dependencies not installed") from exc


@unittest.skipUnless(
    shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg required"
)
class MotionTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.path = Path(cls.tmp.name) / "motion-fixture.mp4"
        rng = np.random.default_rng(331)
        w, h = 320, 192
        with subprocess.Popen(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-s",
                "320x192",
                "-pix_fmt",
                "bgr24",
                "-r",
                "10",
                "-i",
                "-",
                "-c:v",
                "libx264",
                "-pix_fmt",
                "yuv420p",
                "-crf",
                "13",
                str(cls.path),
            ],
            stdin=subprocess.PIPE,
        ) as p:
            for mode in ("right", "right", "left", "in", "static", "local", "blank"):
                base = cv2.GaussianBlur(
                    rng.integers(0, 256, (h, w, 3), np.uint8), (3, 3), 0.5
                )
                for t in range(10):
                    dx = 3 * t if mode == "right" else -3 * t if mode == "left" else 0
                    mat = cv2.getRotationMatrix2D(
                        (160, 96), 0, 1 + t * 0.012 if mode == "in" else 1
                    )
                    mat[0, 2] += dx
                    im = cv2.warpAffine(
                        base, mat, (w, h), borderMode=cv2.BORDER_REFLECT
                    )
                    if mode == "local":
                        im[60:130, 80 + t * 5 : 160 + t * 5] = 255
                    if mode == "blank":
                        im.fill(0)
                    p.stdin.write(im.tobytes())
        assert p.returncode == 0
        cls.data = m.analyze(cls.path, 0.2, 6.7, width=320)
        cls.shots = cls.data["shots"]

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_interval(self):
        self.assertEqual(self.data["cuts_s"], [1, 2, 3, 4, 5, 6])
        self.assertEqual(
            (self.shots[0]["start_s"], self.shots[-1]["end_s"]), (0.2, 6.7)
        )
        self.assertEqual(sum(s["samples"] for s in self.shots), 65)
        json.dumps(self.data, allow_nan=False)
        with self.assertRaises(ValueError):
            m.analyze(self.path, 0, 7.5)
        with self.assertRaises(ValueError):
            m.analyze(self.path, 0, 3, fps=0)

    def test_motion(self):
        self.assertAlmostEqual(self.shots[0]["dx_s"], 3 * 10 / 320, delta=0.015)
        self.assertIn("左移", self.shots[2]["motion"])
        self.assertIn("推进", self.shots[3]["motion"])
        self.assertEqual(self.shots[4]["motion"], "近静止")
        self.assertEqual(self.shots[5]["motion"], "近静止")
        self.assertEqual(self.shots[6]["confidence"], 0)
        self.assertEqual(self.shots[6]["head"]["focus_confidence"], 0)

    def test_rapid_changes(self):
        self.assertEqual(
            m._cut_peaks([(1, 43.0), (2, 55.0), (3, 50.0), (7, 64.0)]), [2, 7]
        )
        short = m.analyze(self.path, 0.11, 0.16, width=320)
        self.assertEqual(short["shots"][0]["samples"], 1)
        self.assertEqual(short["shots"][0]["confidence"], 0)

    def test_low_confidence_and_focus(self):
        a = np.zeros((180, 320, 3), np.uint8)
        a[60:95, 200:240] = 210
        right, _ = m._appearance(a)
        left, _ = m._appearance(a[:, ::-1].copy())
        self.assertLess(left["focus_xy"][0], 0.4)
        self.assertGreater(right["focus_xy"][0], 0.6)
        self.assertLess(right["focus_xy"][1], 0.5)
        self.assertIn("需看原片", m.match(self.shots[1], self.shots[-1])["reasons"][0])

    def test_rank(self):
        a, b, c = self.shots[:3]
        follows = m.match(a, b)
        opposes = m.match(a, c)
        self.assertGreater(follows["score"], opposes["score"] + 20)
        self.assertIn("反向", opposes["reasons"][0])
        json.dumps(follows, allow_nan=False)


if __name__ == "__main__":
    unittest.main()
