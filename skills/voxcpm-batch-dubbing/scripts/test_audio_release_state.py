#!/usr/bin/env python3

from __future__ import annotations

import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from audio_release_state import machine_verified, release, sha256, transition_to_audition, validate


class AudioReleaseStateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.root = Path(tempfile.mkdtemp())
        self.canonical = self.root / "canonical.txt"
        self.master = self.root / "master.wav"
        self.qa = self.root / "audio_qa.json"
        self.audition = self.root / "human_audition.json"
        self.canonical.write_text("这是正典文字", encoding="utf-8")
        with wave.open(str(self.master), "wb") as handle:
            handle.setnchannels(1)
            handle.setsampwidth(2)
            handle.setframerate(16000)
            handle.writeframes(b"\0\0" * 3200)
        self.write_machine_qa()
        self.write_audition_receipt()

    def write_machine_qa(self, **overrides: object) -> None:
        value = {
            "status": "pass",
            "canonical_sha256": sha256(self.canonical),
            "master_sha256": sha256(self.master),
            "machine_checks": {
                "lexical": "pass",
                "signal": "pass",
                "joins": "pass",
                "pronunciation": "pass",
                "full_decode": "pass",
            },
        }
        value.update(overrides)
        self.qa.write_text(
            json.dumps(value),
            encoding="utf-8",
        )

    def write_audition_receipt(self, **overrides: object) -> None:
        value = {
            "schema_version": "human_audition_v1",
            "status": "approved",
            "master_path": str(self.master),
            "master_sha256": sha256(self.master),
            "canonical_sha256": sha256(self.canonical),
            "full_speed_1x_audition": True,
            "complete_master_audition": True,
            "reviewer": "user",
            "approval_ref": "audition-approval-1",
            "approved_at": "2026-08-30T00:00:00Z",
        }
        value.update(overrides)
        self.audition.write_text(json.dumps(value), encoding="utf-8")

    def test_release_requires_audition_state_and_matching_sha(self) -> None:
        machine = machine_verified(self.canonical, self.master, self.qa)
        self.assertEqual(machine["state"], "machine_verified")
        self.assertFalse(machine["release_ready"])
        with self.assertRaises(ValueError):
            release(machine, self.master, self.audition)

        awaiting = transition_to_audition(machine)
        self.assertEqual(awaiting["state"], "awaiting_human_audition")
        released, receipt = release(awaiting, self.master, self.audition)
        self.assertEqual(released["state"], "released")
        self.assertTrue(released["release_ready"])
        self.assertEqual(receipt["master_sha256"], released["master_sha256"])
        self.assertEqual(receipt["audition_receipt_sha256"], sha256(self.audition))
        self.assertEqual(validate(released)["status"], "pass")

    def test_master_mutation_invalidates_release(self) -> None:
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        released, _ = release(awaiting, self.master, self.audition)
        self.master.write_bytes(b"RIFF-mutated")
        self.assertEqual(validate(released)["status"], "fail")

    def test_status_pass_cannot_hide_missing_required_checks(self) -> None:
        self.write_machine_qa(machine_checks={"lexical": "pass"})
        with self.assertRaisesRegex(ValueError, "missing required checks"):
            machine_verified(self.canonical, self.master, self.qa)

    def test_machine_qa_must_bind_canonical_and_master(self) -> None:
        self.write_machine_qa(master_sha256="0" * 64)
        with self.assertRaisesRegex(ValueError, "does not bind the actual narration master"):
            machine_verified(self.canonical, self.master, self.qa)

    def test_machine_verify_actually_probes_audio(self) -> None:
        self.master.write_bytes(b"not-audio")
        self.write_machine_qa()
        with self.assertRaisesRegex(ValueError, "failed audio probe/decode"):
            machine_verified(self.canonical, self.master, self.qa)

    def test_unknown_state_fails_validation(self) -> None:
        manifest = machine_verified(self.canonical, self.master, self.qa)
        manifest["state"] = "banana"
        self.assertEqual(validate(manifest)["status"], "fail")
        self.assertTrue(any("unknown audio release state" in error for error in validate(manifest)["errors"]))

    def test_mutated_machine_qa_receipt_invalidates_manifest(self) -> None:
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        self.write_machine_qa(status="fail")
        result = validate(awaiting)
        self.assertEqual(result["status"], "fail")
        self.assertIn("machine QA path/SHA binding is invalid", result["errors"])

    def test_release_requires_independent_complete_1x_receipt(self) -> None:
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        self.write_audition_receipt(full_speed_1x_audition=False)
        with self.assertRaisesRegex(ValueError, "full_speed_1x_audition"):
            release(awaiting, self.master, self.audition)

    def contextual_receipt(self, request="请以1×速度完整试听", approval="配音听完没问题") -> None:
        messages = [
            {"message_id":"request", "role":"assistant", "timestamp":"2026-08-30T00:00:00Z", "text":request},
            {"message_id":"presentation", "role":"assistant", "timestamp":"2026-08-30T00:01:00Z", "text":"完整母带："+str(self.master)},
            {"message_id":"approval", "role":"user", "timestamp":"2026-08-30T00:02:00Z", "text":approval},
        ]
        capture = self.root / "capture.json"
        capture.write_text(json.dumps({"messages":messages}), encoding="utf-8")
        context = {"schema":"contextual_full_audition_v1", "master_sha256":sha256(self.master),
                   "canonical_sha256":sha256(self.canonical), "complete_master_scope_reviewed":True,
                   "scope_review_notes":"Same unchanged complete master was presented then approved.",
                   "conversation_capture":{"path":str(capture),"sha256":sha256(capture)}}
        for key, message in zip(("speed_request","master_presentation","full_approval"), messages):
            context[key] = {"message_id":message["message_id"],"timestamp":message["timestamp"],"quote":message["text"]}
        path = self.root / "context.json"
        path.write_text(json.dumps(context), encoding="utf-8")
        self.write_audition_receipt(speed_confirmation_basis="contextual_requested_1x",
                                   audition_context={"path":str(path),"sha256":sha256(path)})

    def test_aac_minus_one_db_proxy_is_reproducible_and_profile_strict(self) -> None:
        import subprocess
        from audio_release_state import validate_audition_receipt
        self.contextual_receipt()
        proxy = self.root / "review.m4a"
        subprocess.run(["ffmpeg", "-v", "error", "-i", str(self.master), "-af", "volume=-1dB", "-c:a", "aac", "-b:a", "192k", str(proxy)], check=True)
        page = self.root / "review.html"
        page.write_text('<audio id="audio" src="review.m4a"></audio>')
        capture_path = self.root / "capture.json"
        capture = json.loads(capture_path.read_text())
        capture["messages"][1]["text"] = "完整母带：" + str(page)
        capture_path.write_text(json.dumps(capture))
        context_path = self.root / "context.json"
        context = json.loads(context_path.read_text())
        context["master_presentation"]["quote"] = capture["messages"][1]["text"]
        context["conversation_capture"]["sha256"] = sha256(capture_path)
        context["review_page"] = {"path":str(page),"sha256":sha256(page)}
        context["review_audio_element_id"] = "audio"
        context["review_proxy"] = {"schema":"reproducible_aac_audition_v1","encoding":"aac_192k_volume_minus1db","path":str(proxy),"sha256":sha256(proxy),"source_master":{"path":str(self.master),"sha256":sha256(self.master)},"verification_cache_dir":str(self.root)}
        context_path.write_text(json.dumps(context))
        self.write_audition_receipt(speed_confirmation_basis="contextual_requested_1x",audition_context={"path":str(context_path),"sha256":sha256(context_path)})
        validate_audition_receipt(self.audition,self.master,sha256(self.canonical))
        context["review_proxy"]["encoding"] = "aac_arbitrary_filter"
        context_path.write_text(json.dumps(context))
        self.write_audition_receipt(speed_confirmation_basis="contextual_requested_1x",audition_context={"path":str(context_path),"sha256":sha256(context_path)})
        with self.assertRaisesRegex(ValueError,"profile"):
            validate_audition_receipt(self.audition,self.master,sha256(self.canonical))

    def test_review_page_must_bind_exact_local_audio(self) -> None:
        from audio_release_state import validate_audition_receipt
        self.contextual_receipt()
        page = self.root / "review.html"
        page.write_text('<audio src="master.wav" controls></audio>')
        capture_path = self.root / "capture.json"
        capture = json.loads(capture_path.read_text())
        capture["messages"][1]["text"] = "完整试听页：" + str(page)
        capture_path.write_text(json.dumps(capture))
        context_path = self.root / "context.json"
        context = json.loads(context_path.read_text())
        context["master_presentation"]["quote"] = capture["messages"][1]["text"]
        context["conversation_capture"]["sha256"] = sha256(capture_path)
        context["review_page"] = {"path":str(page),"sha256":sha256(page)}
        context_path.write_text(json.dumps(context))
        receipt = json.loads(self.audition.read_text())
        receipt["audition_context"]["sha256"] = sha256(context_path)
        self.audition.write_text(json.dumps(receipt))
        validate_audition_receipt(self.audition,self.master,sha256(self.canonical))
        page.write_text('<audio src="other.wav"></audio>')
        with self.assertRaises(ValueError):
            validate_audition_receipt(self.audition,self.master,sha256(self.canonical))
        context["review_page"]["sha256"] = sha256(page)
        context_path.write_text(json.dumps(context))
        receipt["audition_context"]["sha256"] = sha256(context_path)
        self.audition.write_text(json.dumps(receipt))
        with self.assertRaises(ValueError):
            validate_audition_receipt(self.audition,self.master,sha256(self.canonical))

    def test_contextual_complete_audition_is_accepted(self) -> None:
        self.contextual_receipt()
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        released, _ = release(awaiting, self.master, self.audition)
        self.assertEqual(validate(released)["status"], "pass")

    def test_alignment_handoff_preserves_approval_and_scope(self) -> None:
        quote = "审核通过，请继续匹配字幕并对齐配音"
        self.contextual_receipt(approval=quote)
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        released, _ = release(awaiting, self.master, self.audition)
        self.assertEqual(validate(released)["status"], "pass")
        for request, reply in (("请以1×试听开场", quote),
                               ("请完整试听", quote),
                               ("请以1×完整试听", "我需要你匹配字幕"),
                               ("请以1×完整试听", quote + "，但还没听完"),
                               ("请以1×完整试听", "仅开场审核通过，请匹配字幕")):
            self.contextual_receipt(request, reply)
            with self.assertRaises(ValueError):
                release(awaiting, self.master, self.audition)

    def test_hearing_or_negating_is_not_approval(self) -> None:
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        for reply in ("听完再说", "听完了", "全篇未通过", "整篇通过了吗？", "配音听完了，需要重配"):
            with self.subTest(reply=reply):
                self.contextual_receipt(approval=reply)
                with self.assertRaises(ValueError):
                    release(awaiting, self.master, self.audition)

    def test_contextual_partial_or_unrequested_speed_is_rejected(self) -> None:
        for request, approval in (("请完整试听", "配音听完没问题"), ("请以1×速度完整试听", "这两段没问题")):
            self.contextual_receipt(request, approval)
            awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
            with self.assertRaises(ValueError):
                release(awaiting, self.master, self.audition)

    def test_subtitle_handoff_approval_requires_complete_context(self) -> None:
        quote = "音频没问题，这是字幕，开始修字幕吧"
        self.contextual_receipt(approval=quote)
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        released, _ = release(awaiting, self.master, self.audition)
        self.assertEqual(validate(released)["status"], "pass")
        for request, approval in (("请以1×试听开头", quote),
                                  ("请完整试听", quote),
                                  ("请以1×完整试听", "这是字幕，开始修字幕吧"),
                                  ("请以1×完整试听", "音频没问题，这是字幕，开始修字幕吧，但还没听完")):
            self.contextual_receipt(request, approval)
            with self.assertRaises(ValueError):
                release(awaiting, self.master, self.audition)

    def test_contextual_affirmative_continuation_requires_full_request(self) -> None:
        self.contextual_receipt(approval="没问题，进入下一步")
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        released, _ = release(awaiting, self.master, self.audition)
        self.assertEqual(validate(released)["status"], "pass")
        for request, approval in (("请以1×速度试听这段", "没问题，进入下一步"),
                                  ("请以1×速度完整试听", "进入下一步"),
                                  ("请以1×速度完整试听", "这段没问题，进入下一步"),
                                  ("请以1×速度完整试听", "还没听完，进入下一步")):
            self.contextual_receipt(request, approval)
            with self.assertRaises(ValueError):
                release(awaiting, self.master, self.audition)

    def test_version_approval_requires_complete_context(self) -> None:
        self.contextual_receipt(approval="非常好，这一版审核通过")
        awaiting = transition_to_audition(machine_verified(self.canonical, self.master, self.qa))
        released, _ = release(awaiting, self.master, self.audition)
        self.assertEqual(validate(released)["status"], "pass")
        for request, approval in (("请以1×试听开头", "这一版审核通过"),
                                  ("请以1×完整试听", "这一版审核通过，但是还没听完"),
                                  ("请以1×完整试听", "这段审核通过")):
            self.contextual_receipt(request, approval)
            with self.assertRaises(ValueError):
                release(awaiting, self.master, self.audition)

    def test_human_adjudication_preserves_machine_uncertainty(self) -> None:
        self.contextual_receipt()
        raw = self.root / "raw.json"
        raw.write_text(json.dumps({"text":"正店", "expected":"正典", "master":{"sha256":sha256(self.master)},
                                   "canonical":{"sha256":sha256(self.canonical)}}), encoding="utf-8")
        recognition = self.root / "recognition.json"
        recognition.write_text(json.dumps({"status":"human_accepted_recognition_ambiguities",
            "master_sha256":sha256(self.master),"canonical_sha256":sha256(self.canonical),
            "raw_asr_evidence":[{"path":str(raw),"sha256":sha256(raw)}],
            "notes":"Raw recognition difference retained; user accepted actual full master.",
            "machine_zero_error_claimed":False}), encoding="utf-8")
        self.write_machine_qa(machine_checks={"lexical":"human_adjudicated","pronunciation":"human_adjudicated",
            "signal":"pass","joins":"pass","full_decode":"pass"},
            human_adjudication={"path":str(self.audition),"sha256":sha256(self.audition)},
            recognition_review={"path":str(recognition),"sha256":sha256(recognition)})
        machine = machine_verified(self.canonical, self.master, self.qa)
        released, _ = release(transition_to_audition(machine), self.master, self.audition)
        self.assertEqual(validate(released)["status"], "pass")
        self.assertEqual(released["machine_checks"]["lexical"], "human_adjudicated")
        self.write_audition_receipt(complete_master_audition=False)
        self.assertEqual(validate(released)["status"], "fail")


if __name__ == "__main__":
    unittest.main()
