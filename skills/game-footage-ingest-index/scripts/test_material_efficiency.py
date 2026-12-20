import copy
import hashlib
import tempfile
import unittest
import subprocess
import sys
import json
from types import SimpleNamespace
from unittest.mock import patch
from pathlib import Path
from material_efficiency import queue, summarize, handoff

class WorkQueueTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        p = Path(self.temp.name)/'proof.txt';p.write_text('actual test bytes')
        self.ref = {'path':str(p),'sha256':hashlib.sha256(p.read_bytes()).hexdigest()}
    def item(self, **kw):
        d={'id':'D1','cue_ids':[1,2],'lane':'direct_shot','priority':'opening','status':'search','requirement':'phone call and visible threads'};d.update(kw);return d
    def test_resolved_leaves_search_without_production_approval(self):
        q=queue({'items':[self.item(status='resolved',resolution='shot',asset_refs=[self.ref])]})
        self.assertEqual(q['queue'],[]);self.assertEqual(len(q['covered']),1);self.assertFalse(q['production_clearance'])
    def test_changed_evidence_returns_to_review(self):
        ref=dict(self.ref,sha256='0'*64)
        q=queue({'items':[self.item(status='resolved',resolution='shot',asset_refs=[ref])]})
        self.assertEqual(q['queue'][0]['status'],'review');self.assertEqual(q['covered'],[])
    def test_native_text_fallback_needs_text_and_record(self):
        t=self.item(lane='native_evidence',status='resolved',resolution='transcript',asset_refs=[self.ref])
        self.assertEqual(queue({'items':[t]})['counts']['remaining'],1)
        t.update(text_verified=True,fallback_record=self.ref)
        self.assertEqual(queue({'items':[t]})['counts']['remaining'],0)
    def test_b_transcript_cannot_close_direct_a_shot(self):
        t=self.item(status='resolved',resolution='transcript',text_verified=True,fallback_record=self.ref,asset_refs=[self.ref])
        self.assertEqual(queue({'items':[t]})['counts']['remaining'],1)
    def test_search_limit_does_not_close_missing_evidence(self):
        t=self.item(search_rounds_without_gain=2)
        q=queue({'items':[t]});self.assertIn('reassess_route',q['queue'][0]['action']);self.assertEqual(q['counts']['remaining'],1)
    def test_blocked_stays_blocked_and_ready_opening_first(self):
        a=self.item(id='blocked',status='blocked',active_search_seconds=10000)
        b=self.item(id='context',priority='normal',lane='context_shot')
        c=self.item(id='opening')
        q=queue({'items':[a,b,c]});self.assertEqual([r['id'] for r in q['queue']],['opening','context','blocked']);self.assertEqual(q['counts']['blocked'],1)
    def test_duplicate_id_rejected(self):
        with self.assertRaises(ValueError):queue({'items':[self.item(),self.item()]})
    def test_bad_selection_reference_explicit(self):
        q=queue({'items':[],'selection_ref':dict(self.ref,sha256='1'*64)})
        self.assertIsNotNone(q['selection_ref_error']);self.assertFalse(q['production_clearance'])
    def test_overlap_not_summed_as_wall_clock(self):
        events=[{'event':'begin','id':'a','at':'2026-10-30T00:00:00+00:00','category':'download'},
                {'event':'begin','id':'b','at':'2026-10-30T00:00:05+00:00','category':'index'},
                {'event':'end','id':'a','at':'2026-10-30T00:00:10+00:00'},
                {'event':'end','id':'b','at':'2026-10-30T00:00:15+00:00'},
                {'event':'begin','id':'open','at':'2026-10-30T00:00:16+00:00','category':'visual_review'}]
        s=summarize(events);self.assertEqual(s['recorded_interval_union_seconds'],15);self.assertEqual(sum(s['category_accumulated_seconds'].values()),20);self.assertEqual(s['open_sessions'],['open'])
    def test_missing_or_reversed_intervals_are_not_counted(self):
        s=summarize([{'event':'end','id':'orphan','at':'2026-10-30T00:00:00+00:00'},
                     {'event':'begin','id':'bad','at':'2026-10-30T00:00:02+00:00','category':'index'},
                     {'event':'end','id':'bad','at':'2026-10-30T00:00:01+00:00'}])
        self.assertEqual(s['completed_sessions'],0);self.assertEqual(len(s['errors']),2)

    def test_provider_metadata_change_gets_one_stable_retry(self):
        a=SimpleNamespace(st_size=17,st_mtime_ns=1,st_ino=1)
        b=SimpleNamespace(st_size=17,st_mtime_ns=2,st_ino=2)
        from material_efficiency import check_ref
        with patch('material_efficiency.Path.stat',side_effect=[a,b,b,b]):
            self.assertIsNone(check_ref(self.ref))
        with patch('material_efficiency.Path.stat',side_effect=[a,b,a,b]):
            self.assertIn('both reads',check_ref(self.ref))
    def test_cli_logs_failed_command_without_command_contents(self):
        log=Path(self.temp.name)/'events.jsonl'
        script=Path(__file__).with_name('material_efficiency.py')
        cmd=[sys.executable,str(script),'run','--log',str(log),'--category','index','--label','test','--',sys.executable,'-c','import sys; sys.exit(7)']
        r=subprocess.run(cmd,capture_output=True)
        self.assertEqual(r.returncode,7)
        raw=log.read_text();self.assertNotIn('sys.exit',raw)
        report=summarize([json.loads(x) for x in raw.splitlines()])
        self.assertEqual(len(report['failed_sessions']),1);self.assertEqual(report['open_sessions'],[])

    def test_handoff_rejects_count_only_selection(self):
        p=Path(self.temp.name)/'selection.json'
        p.write_text(json.dumps([{'cue_id':1,'source_id':'s','source_sha256':'f'*64,'physical_group_id':'g','source_in':0,'source_out':2}]))
        r=handoff(p);self.assertFalse(r['ready_to_continue_same_draft']);self.assertEqual(r['row_count'],1)
    def test_handoff_binds_exact_file_without_second_assignment(self):
        p=Path(self.temp.name)/'selection.json'
        p.write_text(json.dumps([{'cue_id':1,'source_id':'s','source_sha256':'f'*64,'physical_group_id':'g','source_in':0,'source_out':2,'requirement':'visible phone and threads'}]))
        r=handoff(p);self.assertTrue(r['ready_to_continue_same_draft']);self.assertFalse(r['production_clearance']);self.assertFalse(r['copies_selection']);self.assertEqual(r['selection_ref']['sha256'],hashlib.sha256(p.read_bytes()).hexdigest())

if __name__=='__main__':unittest.main()
