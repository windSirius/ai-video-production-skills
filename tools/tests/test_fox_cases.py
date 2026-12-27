"""Isolated catalog fixtures. No production footage or approvals are changed."""

import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "skills/zhangyanfa-video-production/scripts"))
from fox_cases import records


class HistoricalCases(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.project = self.root / "example"
        self.b = self.project / "08_配画与BGM/v001/B"
        self.b.mkdir(parents=True)
        self.item = {
            "id": "B000",
            "title": "时间",
            "cue_first": 1,
            "cue_last": 4,
            "start_frame": 0,
            "end_frame": 144,
            "steps": [{"phrase": "过去"}, {"phrase": "未来"}],
        }

    def cases(self):
        return list(records(self.project, "EP001"))

    def write_json(self, path, data):
        path.parent.mkdir(parents=True, exist_ok=True)
        raw = json.dumps(data).encode()
        path.write_bytes(raw)
        return {"path": str(path.relative_to(self.project)), "sha256": hashlib.sha256(raw).hexdigest()}

    def approve(self, artifact):
        self.write_json(
            self.project / "deliverables.json",
            {
                "items": {
                    "b_review": {
                        "role": "b_review",
                        "state": "current",
                        "approval_id": "old-only",
                        "approved_at": "2025-01-01T00:00:00Z",
                        **artifact,
                    }
                }
            },
        )

    def test_dry_run_and_edits(self):
        self.write_json(self.b / "plan.json", [self.item])
        folder = self.b.parent.parent / "v002/B"
        plan = folder / "plan.json"
        self.write_json(plan, {"segments": [dict(self.item, motion={"mode": "hold"})], "fps": 60})
        (folder / "图解动效.tsv").write_text("编号\t动效说明\nB000\t两个时钟\n", encoding="utf-8-sig")
        self.write_json(folder / "B000修订.json", {"change": "修正指针位置"})
        (case,) = self.cases()
        self.assertEqual(case["review_status"], "unverified")
        self.assertEqual((case["end_s"], case["previous_version"]), (2.4, "v001"))
        for s in ("过去 → 未来", "两个时钟", "修正指针位置", "hold"):
            self.assertIn(s, case["text"])
        self.assertNotIn("approval_id", case)

    def test_approval_binding_and_mutation(self):
        plan = self.b / "timing.json"
        evidence = self.write_json(plan, [self.item])
        artifact = self.write_json(self.b / "plan.json", {"layout": evidence, "fps": 60})
        self.approve(artifact)
        (case,) = self.cases()
        self.assertEqual(case["review_status"], "verified_approval")
        self.assertEqual(case["approval_id"], "old-only")
        self.write_json(plan, [dict(self.item, title="新内容")])
        self.assertEqual(self.cases()[0]["review_status"], "unverified")

    def test_frozen_plan_preferred_and_external_paths_skipped(self):
        secret = self.root / "other.png"
        secret.write_bytes(b"not for the project")
        item = dict(self.item, alpha={"path": str(secret)})
        artifact = self.write_json(self.b / "plan.json", [item])
        self.approve(artifact)
        second = self.b.parent.parent / "v002/B/plan.json"
        self.write_json(second, [dict(item, title="未审")])
        (case,) = self.cases()
        self.assertNotIn("proof", case)
        self.assertEqual((case["version"], case["newer_unverified_version"]), ("v001", "v002"))
        self.assertNotIn("未审", case["text"])
        (self.b / "plan.json").unlink()
        (self.b / "plan.json").symlink_to(secret)
        second.unlink()
        self.assertEqual(self.cases(), [])

    def test_tsv_and_unknown_fps(self):
        (self.b / "逐句聚焦.tsv").write_text(
            "编号\t标题\t字幕\t起帧\t止帧不含\t强调\nB012\t书页\t4\t120\t144\t早晨\nB012\t书页\t6\t144\t199\t傍晚\n",
            encoding="utf-8-sig",
        )
        (case,) = self.cases()
        self.assertEqual((case["start_frame"], case["end_frame"]), (120, 199))
        self.assertIn("早晨 → 傍晚", case["text"])
        self.assertNotIn("start_s", case)

    def test_layered_events_and_sidecar(self):
        self.write_json(
            self.b / "events.json",
            [
                {
                    "id": "B017",
                    "i": 3,
                    "j": 9,
                    "s": 90,
                    "e": 540,
                    "type": "poll",
                    "why": "投票",
                    "focus": [[3, "过去比例"], [9, "现在比例"]],
                }
            ],
        )
        (self.b / "改动.tsv").write_text("id\treason\nB017\t从零加载\n", encoding="utf-8")
        self.write_json(
            self.project / "deliverables.json",
            {"items": {"timing_contract": {"meta": {"fps": 30}, "state": "current"}}},
        )
        (case,) = self.cases()
        self.assertEqual(case["start_s"], 3)
        self.assertEqual(case["changes"], "从零加载")
        self.assertIn("过去比例 → 现在比例", case["text"])

    def test_no_cloud_or_quarantine_reads(self):
        f = self.b / "plan.json"
        self.write_json(f, [self.item])
        info = f.stat()

        class Remote:
            st_flags = 0x40000000
            st_mode = info.st_mode
            st_size = info.st_size

        original = Path.stat
        with patch.object(Path, "stat", lambda p, **kw: Remote() if p == f and not kw else original(p, **kw)):
            self.assertEqual(self.cases(), [])
        bad = self.b / "quarantine" / "plan.json"
        bad.parent.mkdir()
        f.rename(bad)
        f.symlink_to(bad)
        self.assertEqual(self.cases(), [])


if __name__ == "__main__":
    unittest.main()
