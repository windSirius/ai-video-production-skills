import copy
import unittest

from audit_bgm_diversity import audit


class DiversityTest(unittest.TestCase):
    def setUp(self):
        self.catalog = {"tracks": [
            {"track_id": f"t{i}", "composition_id": f"work{i}",
             "sha256": f"{i:064x}", "palette": f"palette{i % 4}", "vocal_content": "instrumental"}
            for i in range(12)]}
        self.history = {"scope": "three actual episodes", "episodes": [
            {"candidate_track_ids": ["t0", "t1", "t2", "t3"], "selected_track_ids": ["t0"]}
            for _ in range(3)]}
        self.plan = {"shortlist": [{"track_id": f"t{i}", "fit_reason": "evaluated for this chapter"}
                                    for i in range(12)], "candidates": [
            {"candidate_id": letter, "lead_track_id": f"t{i}", "track_ids": [f"t{i}"],
             "rationale": "distinct narrative role", "evidence_strategy": "sparse bed",
             "turn_strategy": "shift at conclusion"}
            for i, letter in zip(range(4, 8), "ABCD")]}

    def test_fresh_sources_pass(self):
        result = audit(self.catalog, self.history, self.plan)
        self.assertEqual(result["status"], "PASS")
        self.assertEqual(result["fresh_lead_count"], 4)

    def test_different_bytes_same_composition_fail(self):
        self.catalog["tracks"][5]["composition_id"] = "work4"
        result = audit(self.catalog, self.history, self.plan)
        self.assertTrue(any("duplicate_lead_composition" in e for e in result["errors"]))

    def test_relabeling_recent_tracks_does_not_create_novelty(self):
        for row, i in zip(self.plan["candidates"], range(4)):
            row.update(lead_track_id=f"t{i}", track_ids=[f"t{i}"])
        result = audit(self.catalog, self.history, self.plan)
        self.assertEqual(result["fresh_lead_count"], 0)
        self.assertEqual(result["status"], "FAIL")

    def test_same_sha_different_identity_cannot_escape_history(self):
        self.catalog["tracks"][4]["sha256"] = self.catalog["tracks"][0]["sha256"]
        self.assertEqual(audit(self.catalog, self.history, self.plan)["status"], "FAIL")

    def test_source_swap_in_actual_audition_fails(self):
        manifest = {"source_receipts": [], "candidates": []}
        for i, letter in zip(range(4, 8), "ABCD"):
            digest = f"{i:064x}"
            manifest["source_receipts"].append({"source_id": letter, "sha256": digest})
            manifest["candidates"].append({"candidate_id": letter, "checkpoints": [
                {"source_id": letter, "source_sha256": digest}]})
        self.assertEqual(audit(self.catalog, self.history, self.plan, manifest)["status"], "PASS")
        manifest["candidates"][0]["checkpoints"][0]["source_sha256"] = f"{0:064x}"
        self.assertEqual(audit(self.catalog, self.history, self.plan, manifest)["status"], "FAIL")

    def test_editorial_exception_is_visible_not_approval(self):
        plan = copy.deepcopy(self.plan)
        plan["shortlist"] = plan["shortlist"][4:8]
        plan["exceptions"] = [{"code": "shortlist_too_small", "reason": "four mandatory diegetic themes"}]
        result = audit(self.catalog, self.history, plan)
        self.assertEqual(result["status"], "PASS")
        self.assertTrue(result["warnings"])
        self.assertNotIn("approval", result)

    def multi_track_plan(self):
        plan = copy.deepcopy(self.plan)
        plan.update(schema="bgm_discovery_v2", target_frame_count=900)
        for candidate in plan["candidates"]:
            candidate["track_ids"] += ["t8", "t9"]
            candidate["score_sections"] = [
                {"start_frame": i * 300, "end_frame": (i + 1) * 300,
                 "track_id": tid, "job": "advance this argument", "energy": "restrained then resolving",
                 "transition": {"kind": "crossfade", "duration_frames": 60, "reason": "new evidence"}}
                for i, tid in enumerate(candidate["track_ids"])]
        return plan

    def test_multitrack_timeline_passes_and_padding_track_list_fails(self):
        plan = self.multi_track_plan()
        self.assertEqual(audit(self.catalog, self.history, plan)["status"], "PASS")
        for section in plan["candidates"][0]["score_sections"]:
            section["track_id"] = "t4"
        self.assertEqual(audit(self.catalog, self.history, plan)["status"], "FAIL")

    def test_multitrack_cannot_count_alternate_versions_as_new_works(self):
        plan = self.multi_track_plan()
        self.catalog["tracks"][9]["composition_id"] = "work8"
        self.assertTrue(any("three works" in e for e in audit(self.catalog, self.history, plan)["errors"]))

    def test_multitrack_requires_complete_timing_and_transition(self):
        plan = self.multi_track_plan()
        plan["candidates"][0]["score_sections"][1]["start_frame"] += 1
        plan["candidates"][1]["score_sections"][1].pop("transition")
        errors = audit(self.catalog, self.history, plan)["errors"]
        self.assertTrue(any("gaps or overlaps" in e for e in errors))
        self.assertTrue(any("timed transition" in e for e in errors))

    def test_multitrack_audition_must_demonstrate_all_sources(self):
        plan = self.multi_track_plan()
        manifest = {"source_receipts": [{"source_id": t["track_id"], "sha256": t["sha256"]}
                                        for t in self.catalog["tracks"]], "candidates": []}
        for c in plan["candidates"]:
            manifest["candidates"].append({"candidate_id": c["candidate_id"],
                "source_ids": c["track_ids"],
                "checkpoints": [{"source_id": tid} for tid in c["track_ids"]]})
        self.assertEqual(audit(self.catalog, self.history, plan, manifest)["status"], "PASS")
        manifest["candidates"][0]["checkpoints"] = manifest["candidates"][0]["checkpoints"][:1]
        self.assertTrue(any("demonstrate every" in e for e in audit(self.catalog, self.history, plan, manifest)["errors"]))


if __name__ == "__main__":
    unittest.main()
