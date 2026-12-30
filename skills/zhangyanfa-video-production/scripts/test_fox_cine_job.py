import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import fox_cine as cine
import heavy_job


class CineJobTest(unittest.TestCase):
    def test_reject_invisible_flow_or_cut_outside(self):
        ok = dict(nodes=[{}, {"start": 2}], edges=[dict(start=4, end=6, cut=9)])
        cine.validate_flow_timing(ok, 10)
        for row in (
            dict(nodes=[], edges=[]),
            dict(nodes=[{"start": 10}], edges=[]),
            ok,
        ):
            with self.assertRaises(ValueError):
                cine.validate_flow_timing(row, 9)

    def test_changed_source_or_mask(self):
        with tempfile.TemporaryDirectory() as d:
            for key, prefix in (("source", ""), ("mask_path", "mask_")):
                f = Path(d) / key
                f.write_bytes(b"file")
                item = {
                    key: str(f),
                    prefix + "size": 4,
                    prefix + "mtime_ns": f.stat().st_mtime_ns,
                }
                cine.verify_local(item)
                f.write_bytes(b"changed")
                with self.assertRaises(ValueError):
                    cine.verify_local(item)
                f.unlink()
                with self.assertRaises(ValueError):
                    cine.verify_local(item)

    def test_inherited_job_lock(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "cine.lock"
            with patch.object(heavy_job, "DEFAULT_LOCK", p):
                self.assertIsNone(cine.owned_lock())
                with heavy_job.heavy_lock(p) as fd:
                    self.assertTrue(
                        os.path.samestat(os.fstat(cine.owned_lock()), p.stat())
                    )
                    child = "import heavy_job,fox_cine,sys;from pathlib import Path;heavy_job.DEFAULT_LOCK=Path(sys.argv[1]);assert fox_cine.owned_lock()==int(sys.argv[2])"
                    subprocess.run(
                        [sys.executable, "-B", "-c", child, str(p), str(fd)],
                        cwd=Path(cine.__file__).parent,
                        pass_fds=(fd,),
                        check=True,
                    )
                    with self.assertRaises(RuntimeError):
                        with heavy_job.heavy_lock(p):
                            pass
                self.assertIsNone(cine.owned_lock())
