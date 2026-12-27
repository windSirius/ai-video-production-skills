"""Synthetic production metadata only. No installed skills or private data required."""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from types import SimpleNamespace

SKILLS = Path(__file__).resolve().parents[2] / "skills"
sys.path.insert(0, str(SKILLS / "game-footage-ingest-index" / "scripts"))
sys.path.insert(0, str(SKILLS / "zhangyanfa-video-production" / "scripts"))
import active_search
import fox_media


class MediaTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.project = Path(tmp.name).resolve() / "episode"
        self.source = self.project / "07_素材" / "v001"
        self.source.mkdir(parents=True)
        self.track = self.project / "08_配画与BGM" / "v002" / "A"
        self.track.mkdir(parents=True)

    def write(self, path, value):
        path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")

    def read(self):
        return list(fox_media.records(self.project, "EP01"))

    def test_character_and_pairs(self):
        data = [dict(subject=s) for s in ("空", "钟离", "荧", "魈", "降魔大圣·魈")]
        index = active_search.Index(data)
        self.assertEqual([r["subject"] for r in index.search(" 魈！")], ["魈", "降魔大圣·魈"])
        self.assertEqual([r["subject"] for r in index.search("钟离")], ["钟离"])
        for query in ("查无此人", "🐾", "", None):
            self.assertEqual(index.search(query), [])
        self.assertEqual(active_search.Index([]).search("空"), [])
        self.assertEqual(index.search("魈", -1), [])
        self.assertEqual(active_search.Index([{"subject": "辰", "action": "夜"}]).search("辰夜"), [])

    def test_active_manifest_checksum(self):
        m = self.source / "active_manifest.json"
        f = self.source / "current.json"
        self.write(f, [{"subject": "魈", "source_id": "S1"}])
        self.write(
            m,
            {
                "index_path": "current.json",
                "index_sha256": hashlib.sha256(f.read_bytes()).hexdigest(),
                "revision": "r1",
                "search_fields": ["subject"],
            },
        )
        self.assertEqual(active_search.load_manifest(m)[0].search("魈")[0]["source_id"], "S1")
        self.assertEqual(self.read()[0]["title"], "魈")
        self.write(f, [{"subject": "不应入库"}])
        with self.assertRaises(ValueError):
            active_search.load_manifest(m)
        self.assertEqual(self.read(), [])

    def test_bound_receipt_and_ledger(self):
        src = self.project / "raw.mp4"
        self.write(
            self.source / "source_manifest.jsonl",
            dict(
                path=str(src),
                id="S1",
                rights_status="licensed",
                sha256="abc",
                probe={"streams": [dict(codec_type="video", width=1920, height=1080)]},
            ),
        )
        base = dict(segment_id="A001", source_in=10, source_out=12, source_sha256="abc")
        self.write(self.track / "selected_segments.json", [dict(**base, cue_ids=[1, 2], source_id="S1")])
        self.write(
            self.track / "semantic_receipts.json",
            [
                dict(
                    **base,
                    parent_in=160,
                    parent_out=162,
                    visible_facts="雷电闪过",
                    caption="影为何挥刀",
                    evidence=[dict(path="proof.jpg")],
                )
            ],
        )
        row = self.read()[-1]
        self.assertEqual((row["path"], row["cue_ids"], row["resolution"]), (str(src), "1,2", "1920×1080"))
        self.assertEqual((row["rights_episode"], row["rights"]), ("EP01", "licensed"))
        self.assertEqual((row["start_s"], row["original_start_s"]), (10, 160))
        self.assertEqual(row["action"], "雷电闪过")
        self.assertEqual(row["proof"], str(self.project / "proof.jpg"))
        self.write(self.track / "semantic_receipts.json", [dict(base, source_sha256="stale", title="旧")])
        self.assertEqual(self.read()[-1]["rights"], "unknown")
        self.assertEqual(self.read()[-1]["cue_ids"], "")

    def test_table_times_and_ocr(self):
        (self.source / "实录证据定位.tsv").write_text(
            "文本键\t原文\t原片时间码\t文件秒数\t证据帧\nK1\t星空\t01:02:03.20\t5.20\tproof.png\n",
            encoding="utf-8-sig",
        )
        (self.source / "shot_index.tsv").write_text(
            "shot_id\tsource_id\tstart_s\tend_s\taction\ns\tv\t5\t8\t朝天\n", encoding="utf-8"
        )
        (self.source / "ocr_asr_index.tsv").write_text(
            "shot_id\tsource_id\tocr_text\ns\tv\t屏显 字 UID:123456789\ns\tx\t另一个源\n", encoding="utf-8"
        )
        proof, shot, other = self.read()
        self.assertEqual((proof["start_s"], proof["original_start_s"]), (5.2, 3723.2))
        self.assertEqual((shot["ocr"], shot["dialogue"]), ("屏显 字", ""))
        self.assertEqual(other["source_id"], "x")

    def test_no_follow_no_hydrate_no_quarantine(self):
        raw = self.project.parent / "outside.json"
        self.write(raw, [{"subject": "不可越界"}])
        (self.source / "证据索引.json").symlink_to(raw)
        self.write(
            self.track / "plan.json",
            [
                dict(source_path="quarantine/source.mp4", title="已隔离"),
                dict(source_path="source.mp4", title="旁白", id="A004", source_in=0, source_out=3),
            ],
        )
        self.assertEqual(len(self.read()), 1)
        row = self.read()[0]
        self.assertEqual((row["segment_id"], row["kind"], row["action"]), ("A004", "plan", ""))
        with patch.object(
            Path, "stat", return_value=SimpleNamespace(st_flags=0x40000000, st_mode=0o100644, st_size=123)
        ):
            self.assertFalse(fox_media._local(raw, self.project.parent))

    def test_old_metadata_and_invalid_rows(self):
        self.write(self.source / "全片选镜.json", {"rows": [None, 1, "foo", dict(id="A009", title="旧方案")]})
        self.write(self.track / "plan.json", [{"id": "A009", "title": "新版"}])
        self.assertEqual([r["title"] for r in self.read()], ["新版"])


if __name__ == "__main__":
    unittest.main()
