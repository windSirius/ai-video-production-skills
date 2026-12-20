"""A new creator can bind their own reference without a model or private media."""
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import wave

ROOT = Path(__file__).resolve().parents[2]
VOICE = ROOT / "skills/voxcpm-batch-dubbing/scripts"
WORK = ROOT / "skills/zhangyanfa-video-production/scripts"


class IndependentCreator(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name).resolve()
        self.output = self.home / "outside repo"
        self.wav = self.home / "reference.wav"
        with wave.open(str(self.wav), "wb") as f:
            f.setparams((1, 2, 24000, 0, "NONE", ""))
            f.writeframes(b"\x00\x00" * 4000)
        self.transcript = self.home / "script.txt"
        self.transcript.write_text("录音校验示例。\n", encoding="utf-8")
        self.args = [ROOT / "tools/create_profile.py", "--name", "demo",
                     "--audio", self.wav, "--transcript-file", self.transcript,
                     "--font", "Example", "--signoff", "下回再说。",
                     "--output-dir", self.output, "--transparent-subtitles", "--confirm-rights"]

    def cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, *args], env=dict(os.environ, HOME=str(self.home)),
                                cwd=self.home, capture_output=True, text=True, timeout=20)
        self.assertEqual(result.returncode == 0, ok, result.stderr + result.stdout)

    def test_reference_and_frozen_episode(self):
        self.cli(*self.args)
        self.assertEqual(len(list(self.output.iterdir())), 4)
        self.assertFalse(list(self.output.glob("*.wav")))
        rule = self.output / "voice_reference.json"
        verify = [VOICE / "verify_voice_reference.py", "--rule", rule, "--source-manifest",
                  self.output / "source_manifest.json", "--phase", "reference"]
        self.cli(*verify)
        self.assertEqual(json.loads(rule.read_text())["transcript"], "录音校验示例。")
        self.assertEqual(json.loads((self.output / "source_manifest.json").read_text())["texts"], [])
        root = self.home / "workspace" / "01_项目" / "demo" / "01_test"
        self.cli(WORK / "workflow.py", "init", "--root", root, "--title", "演练",
                 "--theme", "测试", "--episode-key", "DEMO_EP001", "--fps", "60",
                 "--width", "2560", "--height", "1440", "--cut-policy", "semantic_hold",
                 "--house-style", self.output / "house_style.json", "--b-output-mode", "alpha",
                 "--media-root", self.home / "media", "--cache-root", self.home / "cache")
        self.cli(WORK / "workspace_layout.py", "doctor", "--root", root)
        data = json.loads((root / "request_contract.json").read_text())
        self.assertIs(data["delivery_spec"]["deliver_transparent_subtitles"], True)
        self.assertNotIn("C", data["delivery_spec"]["active_tracks"])
        self.assertEqual(data["delivery_spec"]["fixed_signoff"], "下回再说。")
        self.assertEqual(data["delivery_spec"]["voice_reference_sha256"],
                         hashlib.sha256(self.wav.read_bytes()).hexdigest())
        self.assertEqual(data["house_style"]["cover"]["default_style_variant"], "creator_custom")
        self.assertFalse((root / "approvals/approval_ledger.jsonl").read_text().strip())
        self.wav.write_bytes(b"changed")
        self.cli(*verify, ok=False)
        self.cli(*self.args, ok=False)

    def test_refuse_unsafe_or_empty_input(self):
        self.cli(*self.args[:-1], ok=False)
        self.cli(*self.args, "--name", "foxjiu", ok=False)
        self.cli(*self.args, "--output-dir", ROOT / "private", ok=False)
        self.transcript.write_text("\n")
        self.cli(*self.args, ok=False)
        self.transcript.write_text("test")
        self.wav.write_bytes(b"invalid")
        self.cli(*self.args, ok=False)
        self.assertFalse(self.output.exists())


if __name__ == "__main__":
    unittest.main()
