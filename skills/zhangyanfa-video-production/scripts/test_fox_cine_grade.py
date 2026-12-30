"""Run with the cine Python environment. No project footage or network needed."""

import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import patch

try:
    import numpy as np
    import fox_cine_grade as grade
except ModuleNotFoundError as exc:
    if exc.name not in ("cv2", "numpy"):
        raise
    grade = None


@unittest.skipUnless(
    grade and shutil.which("ffmpeg") and shutil.which("ffprobe"),
    "requires cine environment and FFmpeg",
)
class GradeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.file = Path(tmp.name) / "曝光变化.mkv"
        ramp = np.broadcast_to(
            np.arange(144, dtype=np.uint8)[None, :, None], (80, 144, 3)
        )
        dark = ramp + np.array([28, 20, 20], np.uint8)
        bright = ramp + 56
        raw = b"".join(x.tobytes() * 12 for x in (dark, bright, np.zeros_like(dark)))
        subprocess.run(
            [
                "ffmpeg",
                "-v",
                "error",
                "-f",
                "rawvideo",
                "-s",
                "144x80",
                "-pix_fmt",
                "bgr24",
                "-r",
                "12",
                "-i",
                "-",
                "-c:v",
                "ffv1",
                str(cls.file),
            ],
            input=raw,
            check=True,
        )
        cls.dark = dark
        cls.p = grade.plan(cls.file, 0, 1, look="myth")

    def test_reference_matches_and_has_bounds(self):
        p1 = grade.plan(self.file, 0, 1)
        p2 = grade.plan(self.file, 1, 2)
        self.assertLess(p1["stats"]["median"] + 25, p2["stats"]["median"])
        p3 = grade.plan(self.file, 0, 1, reference=p2)
        self.assertTrue(p3["matched"])
        self.assertGreater(
            p3["adjustments"]["exposure_code"], p1["adjustments"]["exposure_code"]
        )
        self.assertLessEqual(p3["adjustments"]["exposure_code"], 10)
        self.assertLess(p3["adjustments"]["balance_bgr"][0], 0)
        before = grade.apply(self.dark, p1)
        after = grade.apply(self.dark, p3)
        self.assertGreater(float(after.mean()), float(before.mean()))

    def test_roundtrip_masks_and_reproducibility(self):
        p = json.loads(json.dumps(self.p, allow_nan=False))
        src = self.dark.copy()
        out = grade.apply(src, p)
        self.assertFalse(np.array_equal(out, src))
        self.assertTrue(np.array_equal(src, self.dark))
        self.assertTrue(np.array_equal(out, grade.apply(src, self.p)))
        matte = np.zeros(src.shape[:2], np.uint8)
        matte[:20] = 255
        for alpha in (0, 128):
            matte[20:40] = alpha
            protected = grade.apply(src, p, matte)
            self.assertTrue(np.array_equal(protected[:20], src[:20]))
            self.assertTrue(np.array_equal(protected[40:], out[40:]))
            expected = (
                src.astype(float) * alpha + out.astype(float) * (255 - alpha)
            ) / 255
            np.testing.assert_allclose(protected[20:40], expected[20:40], atol=1)
        with self.assertRaises(ValueError):
            grade.apply(src, p, matte[:2])

    def test_monotone_presets_and_extreme_levels(self):
        ramp = np.tile(np.arange(256, dtype=np.uint8)[None, :, None], (2, 1, 3))
        for look in grade.LOOKS:
            p = grade.plan(self.file, 0, 1, look=look)
            out = grade.apply(ramp, p)
            self.assertTrue(np.all(np.diff(out.astype(float), axis=1) >= 0), look)
            self.assertTrue(np.all(out[:, 0] == 0), look)
            self.assertTrue(np.all(out[:, -1] == 255), look)
        black = grade.plan(self.file, 2, 3, reference=self.p)
        self.assertEqual(black["adjustments"]["exposure_code"], 0)
        self.assertFalse(black["stats"]["wb_reliable"])
        self.assertTrue(black["warnings"])

    def test_reject_time_look_hdr_cloud(self):
        for s, e in [(-1, 0), (2, 1), (0, float("inf")), (3, 4)]:
            with self.assertRaises(ValueError):
                grade.plan(self.file, s, e)
        with self.assertRaises(ValueError):
            grade.plan(self.file, 0, 1, look="bad")
        with patch.object(
            grade, "_run", return_value=b'{"streams":[{"color_transfer":"smpte2084"}]}'
        ) as run:
            with self.assertRaisesRegex(ValueError, "SDR"):
                grade.plan(self.file, 0, 1)
            self.assertEqual(run.call_count, 1)
        with patch.object(Path, "stat") as st, patch.object(grade, "_run") as run:
            st.return_value.st_flags = 0x40000000
            st.return_value.st_mode = 0o100644
            with self.assertRaisesRegex(ValueError, "下载"):
                grade.plan(self.file, 0, 1)
            run.assert_not_called()


if __name__ == "__main__":
    unittest.main()
