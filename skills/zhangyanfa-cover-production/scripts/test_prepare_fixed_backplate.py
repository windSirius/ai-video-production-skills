"""Exercise a private mock package using synthetic bytes, never production media."""
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = Path(__file__).with_name("prepare_fixed_backplate.py")
PACKAGE = Path("assets/foxjiu-fixed-backplate-v1")
MANIFEST = SCRIPT.parents[1] / PACKAGE / "manifest.json"


class FixedBackplateTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        self.source = root / "private originals"
        self.output = root / "project" / "sources"
        self.script = root / "skill" / "scripts" / SCRIPT.name
        self.script.parent.mkdir(parents=True)
        shutil.copyfile(SCRIPT, self.script)
        self.source.mkdir()
        self.manifest = root / "skill" / PACKAGE / "manifest.json"
        self.manifest.parent.mkdir(parents=True)
        self.fixture = json.loads(MANIFEST.read_text())
        self.variants = list(self.fixture["variants"].values())
        for asset in [self.fixture["source"], *self.variants]:
            sample = ("synthetic bytes " + asset["file"]).encode()
            (self.source / asset["file"]).write_bytes(sample)
            asset["sha256"] = hashlib.sha256(sample).hexdigest()
        self.manifest.write_text(json.dumps(self.fixture))

    def invoke(self, *args, expected=0, script=None):
        cmd = [sys.executable, str(script or self.script), "--asset-dir", str(self.source), *args]
        result = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(result.returncode, expected, result.stdout + result.stderr)
        return json.loads(result.stdout) if not expected else result.stderr

    def test_packaged_hashes_match_catalog(self):
        manifest = json.loads(MANIFEST.read_text())
        config = json.loads((MANIFEST.parents[1] / "foxjiu-cover-style.json").read_text())
        self.assertEqual(config["fixed_backplate"]["source_sha256"], manifest["source"]["sha256"])
        self.assertEqual(config["fixed_backplate"]["id"], manifest["id"])
        self.assertEqual(set(manifest["variants"]), {"16:9", "4:3", "3:4"})
        for ratio, asset in manifest["variants"].items():
            layout = config["layout_presets"][ratio]
            self.assertEqual(layout["size"], asset["size"])
            self.assertEqual(layout["backplate"], asset["file"])
            self.assertRegex(asset["sha256"], "^[a-f0-9]{64}$")

    def test_untrusted_external_manifest_cannot_override_pinned_hashes(self):
        shutil.copyfile(self.manifest, self.source / "manifest.json")
        self.assertIn("SHA-mismatched", self.invoke("--check-only", script=SCRIPT, expected=1))
        (self.source / "source.png").write_bytes(b"wrong")
        self.fixture["source"]["sha256"] = hashlib.sha256(b"wrong").hexdigest()
        (self.source / "manifest.json").write_text(json.dumps(self.fixture))
        self.assertIn("source.png", self.invoke("--output-dir", self.output, expected=1))
        self.assertFalse(self.output.exists())

    def test_exact_copy_idempotent_and_read_only_check(self):
        self.invoke("--check-only")
        self.invoke("--output-dir", self.output, "--check-only", expected=1)
        self.assertFalse(self.output.exists())
        report = self.invoke("--output-dir", self.output)
        self.assertEqual(report["asset_origin"], "external")
        self.assertIs(report["visual_composite_audited"], False)
        expected = {a["file"] for a in self.variants} | {"fixed_backplate_manifest.json"}
        self.assertEqual({p.name for p in self.output.iterdir()}, expected)
        for asset in self.variants:
            self.assertEqual((self.source / asset["file"]).read_bytes(), (self.output / asset["file"]).read_bytes())
        receipt = self.output / "fixed_backplate_manifest.json"
        self.assertEqual(receipt.read_bytes(), self.manifest.read_bytes())
        self.invoke("--output-dir", self.output)
        self.invoke("--output-dir", self.output, "--check-only")
        receipt.write_bytes(b"other receipt")
        self.invoke("--output-dir", self.output, "--check-only", expected=1)
        self.invoke("--output-dir", self.output, expected=1)
        self.assertEqual(receipt.read_bytes(), b"other receipt")

    def test_missing_or_conflicting_variant_never_starts_copy(self):
        name = self.variants[-1]["file"]
        original = self.source / name
        saved = original.read_bytes()
        original.unlink()
        self.invoke("--output-dir", self.output, expected=1)
        self.assertFalse(self.output.exists())
        original.write_bytes(saved)
        self.output.mkdir(parents=True)
        dst = self.output / name
        dst.write_bytes(b"different")
        self.invoke("--output-dir", self.output, expected=1)
        self.assertEqual(list(self.output.iterdir()), [dst])
        self.assertEqual(dst.read_bytes(), b"different")
        dst.unlink()
        dst.symlink_to(original)
        self.invoke("--output-dir", self.output, expected=1)
        self.assertEqual(list(self.output.iterdir()), [dst])

    def test_installed_authorized_files_remain_usable(self):
        for source in self.source.iterdir():
            shutil.copyfile(source, self.manifest.parent / source.name)
        output = subprocess.check_output([sys.executable, self.script, "--check-only"])
        self.assertEqual(json.loads(output)["asset_origin"], "installed")


if __name__ == "__main__":
    unittest.main()
