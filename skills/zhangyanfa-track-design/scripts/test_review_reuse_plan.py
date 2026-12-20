import copy
import json
from pathlib import Path
import tempfile
import unittest
import review_reuse_plan as reuse


class ReusePlanTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        root = Path(self.tmp.name)
        proof = root / 'proof.bin'
        proof.write_bytes(b'proof fixture')
        self.fact = {'source_sha256': 'a'*64, 'source_in': 1, 'source_out': 4,
                     'view_config': {'frames': 3}, 'observation_scope': 'sampled_frames',
                     'review_status': 'verified', 'reviewer': 'test observer',
                     'reviewer_kind': 'human', 'reviewed_at': '2026-01-01',
                     'facts': {'subjects': ['person'], 'quote': 'visible quote'},
                     'correction_revision': reuse.digest([]),
                     'evidence': [{'path': str(proof), 'sha256': reuse.file_sha(proof),
                                   'source_seconds': 2, 'timestamp_basis': 'decoder_pts', 'decoder_pts': 2000}]}
        self.path = root / 'fact.json'
        self.path.write_text(json.dumps(self.fact))
        self.row = {'request_id': 'unit1-shot1', 'fact_path': str(self.path),
                    'fact_sha256': reuse.file_sha(self.path), 'correction_revision': self.fact['correction_revision'],
                    'source_sha256': self.fact['source_sha256'], 'source_in': 1, 'source_out': 4,
                    'view_config': {'frames': 3}, 'required_scope': 'sampled_frames',
                    'binding': {'project_id': 'episode', 'text': 'Narration', 'cue_ids': [1],
                                'start_frame': 0, 'end_frame': 60, 'relation': 'context',
                                'claim_type': 'abstract_context', 'requirements': 'person visible',
                                'context_before': '', 'context_after': 'following clause',
                                'treatment': {'crop': 'full', 'speed': 1}, 'checks': ['identity']}}
        self.prior = reuse.make_receipt(self.row, 'match', 'verified current use', 'observer', 'human', '2026-01-01')

    def route(self, row=None, priors=()):
        return reuse.plan([row or self.row], priors, corrections=[])['items'][0]['route']

    def test_fact_hit_is_not_use_approval(self):
        self.assertEqual(self.route(), 'current_use_review')
        report = reuse.plan([self.row], corrections=[])
        self.assertFalse(report['production_clearance'])
        self.assertFalse(report['user_approval'])

    def test_exact_resume_and_rejection_both_preserved(self):
        self.assertEqual(self.route(priors=[self.prior]), 'resume_same_internal_decision')
        rejected = reuse.make_receipt(self.row, 'mismatch', 'wrong person', 'o', 'human', 'date')
        report = reuse.plan([self.row], [rejected], corrections=[])
        self.assertEqual(report['items'][0]['previous_verdict'], 'mismatch')

    def test_each_use_dependency_invalidates(self):
        for field, value in [('text','different'), ('cue_ids',[2]), ('start_frame',1),
                             ('end_frame',61), ('relation','direct'), ('claim_type','text_evidence'),
                             ('requirements','other object'), ('project_id','other episode'),
                             ('context_before','new cause'), ('context_after','new consequence'),
                             ('treatment',{'crop':'close-up'}), ('checks',['quote'])]:
            with self.subTest(field=field):
                row = copy.deepcopy(self.row); row['binding'][field] = value
                self.assertEqual(self.route(row, [self.prior]), 'current_use_review')

    def test_changed_source_range_crop_need_source_review(self):
        for field, value in [('source_sha256','b'*64), ('source_in',1.1), ('source_out',4.1), ('view_config',{'frames':3,'crop':'tight'})]:
            with self.subTest(field=field):
                row = copy.deepcopy(self.row); row[field] = value
                self.assertEqual(self.route(row, [self.prior]), 'source_review_and_use')

    def test_correction_revision_blocks_stale_identity(self):
        row = copy.deepcopy(self.row); row['correction_revision'] = 'b'*64
        self.assertEqual(self.route(row, [self.prior]), 'source_review_and_use')

    def test_missing_correction_revision_in_fact(self):
        del self.fact['correction_revision']; self.path.write_text(json.dumps(self.fact))
        self.row['fact_sha256'] = reuse.file_sha(self.path)
        self.assertEqual(self.route(), 'source_review_and_use')

    def test_changed_fact_and_changed_proof(self):
        self.path.write_text(self.path.read_text()+' ')
        self.assertEqual(self.route(priors=[self.prior]), 'source_review_and_use')
        self.row['fact_sha256'] = reuse.file_sha(self.path)
        Path(self.fact['evidence'][0]['path']).write_bytes(b'changed proof')
        self.assertEqual(self.route(), 'source_review_and_use')

    def test_missing_proof(self):
        Path(self.fact['evidence'][0]['path']).unlink()
        self.assertEqual(self.route(), 'source_review_and_use')

    def test_scope_and_explicit_complete_action(self):
        row = copy.deepcopy(self.row); row['required_scope'] = 'continuous_clip'
        self.assertEqual(self.route(row, [self.prior]), 'deepen_source_and_use')
        for check in ('complete_action', 'watermark_clearance'):
            row = copy.deepcopy(self.row); row['binding']['checks'] = [check]
            self.assertEqual(self.route(row, [self.prior]), 'deepen_source_and_use')

    def test_missing_fields_nan_and_bool_fail(self):
        for field in ('binding', 'required_scope', 'view_config'):
            row = copy.deepcopy(self.row); del row[field]
            self.assertEqual(self.route(row), 'invalid_request')
        for value in (float('nan'), True, -1):
            row = copy.deepcopy(self.row); row['source_in'] = value
            self.assertEqual(self.route(row), 'invalid_request')

    def test_unknown_model_cannot_sign(self):
        with self.assertRaises(ValueError):
            reuse.make_receipt(self.row, 'match', 'x', 'model', 'model', 'date')
        self.prior['reviewer_kind'] = 'model'
        self.assertEqual(self.route(priors=[self.prior]), 'current_use_review')

    def test_tampered_or_conflicting_prior(self):
        bad = copy.deepcopy(self.prior); bad['binding_snapshot']['binding']['text'] = 'other'
        self.assertEqual(self.route(priors=[bad]), 'current_use_review')
        bad = copy.deepcopy(self.prior); bad['verdict'] = 'mismatch'
        self.assertEqual(self.route(priors=[bad,self.prior]), 'current_use_review')
        bad = copy.deepcopy(self.prior); bad['user_approval'] = True
        self.assertEqual(self.route(priors=[bad]), 'current_use_review')

    def test_uncertain_never_silently_cleared(self):
        self.prior['verdict'] = 'uncertain'
        self.assertEqual(self.route(priors=[self.prior]), 'current_use_review')

    def test_current_ledger_cannot_be_replaced_by_cached_revision(self):
        correction = {'source_sha256':'a'*64,'safe_in_s':1,'safe_out_s':3,'subject':'corrected person','identity_review_receipt_sha256':'b'*64}
        report = reuse.plan([self.row], [self.prior], corrections=[correction])
        self.assertEqual(report['items'][0]['route'], 'source_review_and_use')
        correction['safe_in_s'] = 5; correction['safe_out_s'] = 6
        report = reuse.plan([self.row], [self.prior], corrections=[correction])
        self.assertEqual(report['items'][0]['route'], 'resume_same_internal_decision')

    def test_unique_fact_validation_and_grouped_slots(self):
        second = copy.deepcopy(self.row); second['request_id'] = 'unit2-shot1'; second['binding']['text'] = 'different'
        report = reuse.plan([self.row, second], corrections=[])
        self.assertEqual(len(report['source_groups']), 1)
        self.assertEqual(report['counts'], {'current_use_review': 2})
        report = reuse.plan([self.row,self.row], corrections=[])
        self.assertEqual(report['counts']['invalid_request'], 1)


if __name__ == '__main__':
    unittest.main()
