"""Offline tests for the bounded CLI/MCP analyzer. No live project or cloud requests."""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parent))
from fox_library import Library
import fox_cine_read as read


class ReadTests(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        root = Path(td.name).resolve()
        workspace = root / "视频工作区"
        catalog = root / "00_制作管理" / "项目索引.json"
        catalog.parent.mkdir()
        catalog.write_text('{"projects":[]}')
        self.lib = Library(workspace)
        self.lib.cache.mkdir(parents=True)
        self.file = self.lib.cache / "demo.mp4"
        self.file.touch()
        self.item = dict(ref=str(self.file), start_s=0, end_s=0.5)

    @patch("fox_cine_read._run")
    def test_limits_before_worker(self, run):
        for update in [
            dict(candidates=[self.item] * 5),
            dict(look="unknown"),
            dict(start_s=True),
            dict(end_s=float("nan")),
            dict(end_s=30.01),
            dict(end_s=0.05),
            dict(candidates=[dict(self.item, extra=True)]),
            dict(candidates=[dict(self.item, end_s=26)] * 2),
        ]:
            with self.assertRaises(ValueError):
                read.analyze_sequence(self.lib, **{**self.item, **update})
        run.assert_not_called()

    @patch("fox_cine_read._run")
    def test_no_outside_refs(self, run):
        outside = self.lib.root.parent / "outside.mp4"
        outside.touch()
        sym = self.lib.cache / "leak.mp4"
        sym.symlink_to(outside)
        for source in (outside, sym):
            with self.assertRaises(ValueError):
                read.analyze_sequence(self.lib, str(source), 0, 1)
            with self.assertRaises(ValueError):
                read.analyze_sequence(
                    self.lib, **self.item, candidates=[dict(self.item, ref=str(source))]
                )
        run.assert_not_called()

    @patch("fox_cine_read._run")
    def test_index_ref(self, run):
        with patch.object(
            self.lib, "get", return_value=dict(episode="X", path=str(self.file))
        ):
            read.analyze_sequence(self.lib, "indexed", 0, 1)
        payload = run.call_args.args[0]
        self.assertEqual(payload["files"][0]["path"], str(self.file))

    def test_optional_runtime(self):
        with patch.dict("os.environ", FOXJIU_CINE_PYTHON="relative"):
            with self.assertRaisesRegex(ValueError, "视觉环境"):
                read.analyze_sequence(self.lib, **self.item)

    def test_cli(self):
        try:
            read._python()
        except ValueError:
            self.skipTest("optional cine runtime missing")
        if not shutil.which("ffprobe") or not shutil.which("ffmpeg"):
            self.skipTest("ffmpeg suite missing")
        subprocess.run(
            [
                "ffmpeg",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "testsrc2=s=320x180:r=30:d=2",
                "-pix_fmt",
                "yuv420p",
                str(self.file),
            ],
            check=True,
        )
        before = self.file.stat().st_mtime_ns
        r = subprocess.check_output(
            [
                sys.executable,
                "-B",
                str(Path(__file__).with_name("workflow.py")),
                "library",
                "--workspace",
                str(self.lib.root),
                "cine",
                str(self.file),
                "--start-s",
                "0",
                "--end-s",
                ".5",
                "--look",
                "memory",
                "--candidates",
                json.dumps(
                    [
                        dict(self.item, start_s=0.5, end_s=1),
                        dict(self.item, start_s=1, end_s=1.8),
                    ]
                ),
            ]
        )
        data = json.loads(r)
        self.assertEqual(data["reference"]["grade"]["look"], "memory")
        a, b = data["ranked"]
        self.assertGreaterEqual(a["score"], b["score"])
        self.assertTrue(a["grade"]["matched"])
        self.assertEqual(before, self.file.stat().st_mtime_ns)


if __name__ == "__main__":
    unittest.main()
