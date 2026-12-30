"""Cross-module tests against temporary projects only."""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from PIL import Image

SCRIPTS = Path(__file__).resolve().parents[2] / "skills/zhangyanfa-video-production/scripts"
sys.path.insert(0, str(SCRIPTS))
import fox_library as lib
import fox_production as api
import fox_cases

sys.path.pop(0)


class StandaloneTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.ws = Path(tmp.name).resolve() / "Video Workspace"
        self.media = self.ws / "02_素材库/00_原始素材库"
        self.project = self.ws / "01_项目/我的系列/01_示例"
        module_path = patch.object(sys, "path", [str(SCRIPTS), *sys.path])
        module_path.start()
        self.addCleanup(module_path.stop)

    def test_first_project_without_shared_catalog(self):
        import workspace_layout

        workspace_layout.create(self.project, "DEMO_EP001", self.media, self.ws / "03_制作缓存")
        layout = self.project / "workspace_paths.json"
        original = layout.read_bytes()
        command = [sys.executable, str(SCRIPTS / "workflow.py"), "library", "--workspace", str(self.ws)]
        self.assertTrue(json.loads(subprocess.check_output([*command, "register", str(self.project)]))["created"])
        self.assertFalse(lib.Library(self.ws).register(self.project)["created"])
        self.assertEqual(layout.read_bytes(), original)
        self.assertFalse(lib.Library(self.ws).catalog.exists())
        sample = self.project / "07_素材/示例.png"
        Image.new("RGB", (160, 90), "black").save(sample)
        self.assertTrue(api.inspect(lib.Library(self.ws), str(sample), native=False)["samples"])
        track = self.project / "08_配画与BGM/v001"
        (track / "A").mkdir(parents=True)
        (track / "B").mkdir()
        (track / "A/selected_segments.json").write_text(json.dumps([
            dict(id="A001", action="魈拔刀", source_path=str(sample), source_in=1, source_out=2)
        ]))
        (track / "B/plan.json").write_text(json.dumps(dict(
            fps=60, segments=[dict(id="B001", title="原文对读", start_frame=0, end_frame=120)]
        )))
        subprocess.check_output([*command, "build"])
        self.assertEqual(json.loads(subprocess.check_output([*command, "media", "魈"]))["returned"], 1)
        self.assertEqual(json.loads(subprocess.check_output([*command, "cases", "原文对读"]))["returned"], 1)
        self.assertEqual(lib.refresh_after_stage(self.project, "08_track_design")["updated"], "DEMO_EP001")

    def test_unregistered_and_mismatched_paths(self):
        self.project.mkdir(parents=True)
        library = lib.Library(self.ws)
        with self.assertRaises(ValueError):
            library.register(self.ws.parent)
        (self.project / "workspace_paths.json").write_text(json.dumps(dict(
            schema="episode_workspace_paths_v1", episode_key="DEMO_EP001",
            project_root=str(self.project), media_root=str(self.ws.parent)
        )))
        with self.assertRaises(ValueError):
            library.register(self.project)
        self.assertFalse(library.folder.exists())

    def test_registry_only(self):
        self.media.mkdir(parents=True)
        data = {"assets": {"a" * 64: {"asset_id": "S1", "primary_path": str(self.media / "片段.mp4")}}}
        (self.media / "registry.json").write_text(json.dumps(data))
        library = lib.Library(self.ws)
        library.build()
        self.assertEqual(library.search("media", "片段")["returned"], 1)


class LibraryTests(unittest.TestCase):
    def setUp(self):
        module_path = patch.object(sys, "path", [str(SCRIPTS), *sys.path])
        module_path.start()
        self.addCleanup(module_path.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.ws = self.root / "视频工作区"
        self.ws.mkdir()
        catalog = []
        for key in ("EP1", "EP2"):
            project = self.root / key
            catalog.append(dict(episode_key=key, original_root=str(project)))
            a = project / "08_配画与BGM/v001/A"
            b = a.parent / "B"
            a.mkdir(parents=True)
            b.mkdir()
            self.media = project / "07_素材/v001/画面.png"
            self.media.parent.mkdir(parents=True)
            Image.new("RGB", (320, 180), "navy").save(self.media)
            (a / "selected_segments.json").write_text(
                json.dumps(
                    [
                        dict(
                            id="A031",
                            action="魈拔刀击中金色符文",
                            dialogue="等我回家",
                            source_in=5.1,
                            source_out=8.2,
                            width=1920,
                            height=1080,
                            source_sha256="a" * 64,
                            source_path=str(self.media),
                            rights_status="old_only",
                        )
                    ]
                )
            )
            self.plan = b / "plan.json"
            self.plan.write_text(
                json.dumps(
                    dict(
                        fps=60,
                        segments=[
                            dict(
                                id="B007",
                                title="连线",
                                start_frame=4,
                                end_frame=92,
                                steps=[dict(phrase="比例")],
                            )
                        ],
                    )
                )
            )
            (project / "workspace_paths.json").write_text(
                json.dumps(dict(episode_key=key, media_root=str(self.ws / "02_素材库/00_原始素材库")))
            )
        cat = self.root / "00_制作管理/项目索引.json"
        cat.parent.mkdir()
        cat.write_text(json.dumps(dict(projects=catalog)))
        self.store = lib.Library(self.ws)
        self.store.folder.mkdir(parents=True)
        (self.store.folder / "case_notes.json").write_text(
            json.dumps([dict(episode="EP2", cue="B007", text="沿着角色中心线对齐")])
        )
        self.store.build()

    def test_search_modes_no_inherited_rights(self):
        hit = self.store.search("media", "魈", episode="EP1", min_height=1080, local_only=True)["results"][0]
        self.assertEqual(hit["rights_episode"], "EP1")
        self.assertEqual(hit["usage"], "candidate_only")
        self.assertEqual(len(hit["overlapping_plans"]), 2)
        self.assertEqual(hit["file_timecode"], "00:00:05.100")
        self.assertEqual(self.store.search("media", "完全无关内容")["results"], [])
        self.assertEqual(self.store.search("media", "等我回家", mode="action")["results"], [])
        self.assertEqual(self.store.search("media", "等我回家", mode="dialogue")["returned"], 2)
        self.assertEqual(self.store.search("media", "击中 符文", min_height=1440)["returned"], 0)
        self.assertEqual(self.store.search("media", "魈 不相关")["returned"], 0)
        with self.assertRaises(ValueError):
            self.store.search("media", "？？？")

    def test_notes_do_not_promote(self):
        hit = self.store.search("case", "中心线")["results"][0]
        self.assertEqual((hit["episode"], hit["cue"]), ("EP2", "B007"))
        self.assertEqual(hit["review_status"], "unverified")
        self.assertFalse(self.store.search("case", "连线", verified_only=True)["results"])
        with self.assertRaises(ValueError):
            api.target(self.store, hit["ref"], "timeline")

    def test_atomically_refresh(self):
        row = self.store.search("case", "连线", episode="EP2")["results"][0]
        self.plan.write_text(self.plan.read_text().replace(json.dumps("连线"), json.dumps("镜头")))
        result = lib.refresh_after_stage(self.root / "EP2", "08_track_design")
        self.assertEqual(result["updated"], "EP2")
        self.assertEqual(self.store.search("case", "连线")["returned"], 1)
        with self.assertRaises(ValueError):
            self.store.get(row["ref"])
        before = hashlib.sha256(self.store.db.read_bytes()).hexdigest()
        with patch.object(fox_cases, "records", side_effect=ValueError("bad input")):
            with self.assertRaises(ValueError):
                self.store.build("EP2")
        self.assertEqual(hashlib.sha256(self.store.db.read_bytes()).hexdigest(), before)
        self.assertFalse(list(self.store.folder.glob("*.building")))

    def test_cloud_exclusion_and_symlink_escape(self):
        secret = self.root / "outside.jpg"
        Image.new("RGB", (80, 90), "red").save(secret)
        link = self.media.parent / "external.jpg"
        link.symlink_to(secret)
        for f in (secret, link, self.plan):
            with self.assertRaises(ValueError):
                api.preview(self.store, str(f))
        self.assertTrue(api.preview(self.store, str(self.media)).startswith(bytes([255, 216])))
        with patch.object(lib, "resident", return_value=False):
            self.assertEqual(self.store.location(str(self.media)), "cloud")
            with self.assertRaises(ValueError):
                api.target(self.store, str(self.media))

    def test_live_quarantine(self):
        old = self.store.search("media", "魈")["results"][0]
        f = self.store.admin / "素材标签纠错索引.json"
        f.write_text(json.dumps(dict(entries=[dict(source_sha256="a" * 64, safe_in_s=6, safe_out_s=7)])))
        fresh = lib.Library(self.ws)
        self.assertEqual(fresh.search("media", "魈")["returned"], 0)
        with self.assertRaises(ValueError):
            fresh.get(old["ref"])

    def test_actual_workflow_cli(self):
        text = subprocess.check_output(
            [
                sys.executable,
                str(SCRIPTS / "workflow.py"),
                "library",
                "--workspace",
                str(self.ws),
                "cases",
                "--episode",
                "EP2",
                "--cue",
                "B007",
            ]
        )
        self.assertEqual(json.loads(text)["returned"], 1)

    @unittest.skipUnless(importlib.util.find_spec("mcp"), "optional MCP SDK")
    def test_mcp_stdio(self):
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def run():
            params = StdioServerParameters(
                command=sys.executable,
                args=["-B", str(SCRIPTS / "fox_production.py"), "--workspace", str(self.ws), "serve"],
            )
            async with stdio_client(params) as streams, ClientSession(*streams) as session:
                await session.initialize()
                tools = (await session.list_tools()).tools
                self.assertEqual(
                    {t.name for t in tools},
                    {
                        "library_status",
                        "search_footage",
                        "search_cases",
                        "inspect_visual",
                        "preview_frames",
                        "check_focus_sequence",
                        "analyze_sequence",
                    },
                )
                self.assertTrue(all(t.annotations.readOnlyHint for t in tools))
                hits = await session.call_tool("search_footage", {"query": "魈"})
                self.assertEqual(hits.structuredContent["returned"], 2)
                visual = await session.call_tool("inspect_visual", {"ref": str(self.media), "native": False})
                self.assertFalse(visual.isError)
                frame = await session.call_tool("preview_frames", {"ref": str(self.media)})
                self.assertEqual(frame.content[0].type, "image")
                if importlib.util.find_spec("cv2") and importlib.util.find_spec("numpy"):
                    clip = self.media.with_name("motion.mp4")
                    subprocess.run([
                        "ffmpeg", "-nostdin", "-v", "error", "-f", "lavfi",
                        "-i", "testsrc2=s=320x180:r=24:d=1", "-pix_fmt", "yuv420p", str(clip),
                    ], check=True, timeout=30)
                    result = await session.call_tool("analyze_sequence", {
                        "ref": str(clip), "start_s": 0, "end_s": 0.5, "look": "memory",
                        "candidates": [dict(ref=str(clip), start_s=0.5, end_s=1)],
                    })
                    self.assertFalse(result.isError, result.content)
                    self.assertEqual(result.structuredContent["reference"]["grade"]["look"], "memory")
                    self.assertEqual(len(result.structuredContent["ranked"]), 1)
                denied_analysis = await session.call_tool("analyze_sequence", {
                    "ref": str(self.root / "file.mp4"), "start_s": 0, "end_s": 1,
                })
                self.assertTrue(denied_analysis.isError)
                denied = await session.call_tool("preview_frames", {"ref": str(self.root / "file")})
                self.assertTrue(denied.isError)

        asyncio.run(run())
