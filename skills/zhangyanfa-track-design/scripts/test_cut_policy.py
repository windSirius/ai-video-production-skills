import csv
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from audit_track_plan import REQUIRED


class CutPolicyTest(unittest.TestCase):
    def check_plan(self, source_in, start, *flags):
        with tempfile.TemporaryDirectory() as folder:
            plan = Path(folder) / "synthetic.tsv"
            with plan.open("w", newline="") as f:
                writer = csv.DictWriter(f, sorted(REQUIRED), delimiter="\t")
                writer.writeheader()
                for i, t0, src in [(1, 0, 0), (2, start, source_in)]:
                    writer.writerow(dict(
                        cue_id=i, track="A", start_frame=t0, end_frame=t0+60, source_in=src,
                        source_out=src+1, candidate_id='candidate', shot_id='one', source_id='source',
                        visual_family_id='same', match_class='strong', match_reason='sample',
                        text='sample', identity_required='no', refresh_from_previous='no',
                    ))
            result = subprocess.run([sys.executable, str(Path(__file__).with_name("audit_track_plan.py")),
                                     str(plan), "--stage", "proposed", *flags], capture_output=True, text=True)
            return json.loads(result.stdout)["status"]

    def test_explicit_forward_hold_only(self):
        self.assertEqual(self.check_plan(1, 60), "FAIL")
        flags = ["--cut-policy", "semantic_hold"]
        self.assertEqual(self.check_plan(1, 60, *flags), "PASS")
        self.assertEqual(self.check_plan(.9, 60, *flags), "FAIL")
        self.assertEqual(self.check_plan(1, 66, *flags), "FAIL")
