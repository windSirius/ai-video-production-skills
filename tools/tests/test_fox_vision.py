"""Offline synthetic media tests. No access to private projects or models."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/zhangyanfa-video-production/scripts"))
import fox_vision as vision

sys.path.pop(0)


class VisionTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.path = self.root / "预览.png"
        self.image = Image.new("RGB", (960, 540), "#8490AF")
        self.draw = ImageDraw.Draw(self.image)

    def read(self, **kwargs):
        self.image.save(self.path)
        report = vision.analyze(self.path, native=False, **kwargs)
        json.dumps(report, allow_nan=False)
        return report["samples"][0]

    def test_early_validation(self):
        for times in ([], [-1], [float("nan")], [1, 0], ["0"], list(range(9))):
            with self.assertRaises(ValueError):
                vision.analyze(self.path, times)
        for regions in ([], {"foo": []}, {"focus": [0.8, 0, 0.4, 0.1]}, {"portrait": [0, 0, 0, 0]}):
            with self.assertRaises(ValueError):
                vision.analyze(self.path, regions=regions)
        self.image.save(self.path)
        with self.assertRaises(ValueError):
            vision.analyze(self.path, times=[1])

    def test_overlay_and_localized_outline_failure(self):
        self.draw.text((804, 10), "MARK", fill="white", font=ImageFont.load_default(size=27))
        font = ImageFont.load_default(size=42)
        self.draw.text(
            (150, 455), "TEST 123456789", font=font, fill="white", stroke_width=3, stroke_fill="black"
        )
        before = self.read()
        self.assertIn("top_right_watermark_candidate", before["issues"])
        self.assertNotIn("subtitle_outline_review", before["issues"])
        self.assertGreater(before["subtitle"]["rim"]["dark_coverage"], 0.93)
        self.draw.text((545, 455), "abc", font=font, fill="#ff3040")
        after = self.read()
        self.assertIn("subtitle_outline_review", after["issues"])
        self.assertGreater(after["subtitle"]["rim"]["worst_gap"], 0.4)

    def test_rectangle_target(self):
        target = {"focus": [0.25, 0.2, 0.25, 0.1]}
        self.assertIn("focus_box_missing", self.read(regions=target)["issues"])
        self.draw.rectangle((235, 104, 485, 165), outline="#ef2647", width=3)
        blank = self.read(regions=target)
        self.assertIn("empty_box_candidate", blank["issues"])
        self.assertNotIn("focus_misaligned", blank["issues"])
        self.assertEqual(blank["target_coverage"], 1.0)
        self.draw.text((250, 111), "TEST 123", fill="white", font=ImageFont.load_default(size=40))
        after = self.read(regions={"focus": [0.4, 0.2, 0.18, 0.1]})
        self.assertIn("focus_misaligned", after["issues"])
        self.assertNotIn("empty_box_candidate", after["issues"])

    def test_only_boxed_ocr_may_match(self):
        self.draw.rectangle((230, 80, 490, 210), outline="#ef2647", width=3)
        self.assertEqual(self.read(expected_text="两个人")["expected_text_status"], "undetermined")
        with self.assertRaises(ValueError):
            vision.analyze(self.path, expected_text="ab" * 61)
        records = [
            {
                "words": [
                    {"text": "两个人，", "rect": [0.26, 0.17, 0.20, 0.08]},
                    {"text": "便消失了。", "rect": [0.26, 0.28, 0.20, 0.08]},
                    {"text": "字幕内容", "rect": [0.31, 0.85, 0.30, 0.08]},
                ]
            }
        ]
        with patch.object(vision, "_observations", return_value=records):
            good = vision.analyze(self.path, expected_text="两个人便消失了")
            self.assertEqual(good["samples"][0]["expected_text_status"], "hit")
            bad = vision.analyze(self.path, expected_text="字幕内容")
            self.assertEqual(bad["samples"][0]["expected_text_status"], "review")
        full = [{"words": [{"text": "完整行包含错误匹配", "rect": [0.11, 0.17, 0.6, 0.08]}]}]
        clipped = [{"words": [{"text": "包含", "rect": [0.26, 0.17, 0.20, 0.08]}]}]
        with patch.object(vision, "_observations", side_effect=[full, clipped]):
            result = vision.analyze(self.path, expected_text="错误匹配")
            self.assertEqual(result["samples"][0]["expected_text_status"], "review")

    def test_off_center_and_unknown_faces(self):
        regions = {"portrait": [0.2, 0.2, 0.5, 0.6]}
        self.assertIn("portrait_unverified", self.read(regions=regions)["issues"])
        with patch.object(
            vision, "_observations", return_value=[{"words": [], "faces": [{"rect": [0.21, 0.3, 0.14, 0.2]}]}]
        ):
            sample = vision.analyze(self.path, regions=regions)["samples"][0]
            self.assertIn("portrait_center_review", sample["issues"])
            self.assertLess(sample["portrait_center_offset"][0], -0.20)

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"), "ffmpeg needed")
    def test_video_measurements_and_no_side_effects(self):
        path = self.root / "samples.mp4"
        subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-v",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=black:s=320x180:r=10:d=2",
                "-vf",
                "drawbox=0:0:iw:ih:white:t=fill:enable='between(t,0.5,1.2)'",
                "-c:v",
                "mpeg4",
                str(path),
            ],
            check=True,
        )
        result = vision.analyze(path, times=[0.1, 0.3, 0.7, 1.4], native=False)
        self.assertEqual(result["source_size"], [320, 180])
        self.assertEqual(len(result["samples"]), 4)
        codes = {i["code"] for i in result["issues"]}
        for expected in (
            "near_black",
            "near_white",
            "similar_adjacent_samples",
            "large_scene_change",
            "repeated_sample_candidate",
        ):
            self.assertIn(expected, codes)
        self.assertEqual(list(self.root.iterdir()), [path])
        with self.assertRaises(ValueError):
            vision.analyze(path, times=[100])

    @unittest.skipUnless(shutil.which("ffprobe"), "ffprobe needed")
    def test_disguised_playlist_rejected(self):
        path = self.root / "bad.mp4"
        path.write_text("#EXTM3U\n#EXT-X-VERSION:3\n#EXTINF:10,\nother.ts\n#EXT-X-ENDLIST\n")
        with self.assertRaises(ValueError):
            vision.analyze(path, native=False)
