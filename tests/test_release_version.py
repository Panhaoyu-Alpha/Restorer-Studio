"""Release guards are independent of network services or real signing keys."""
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from scripts.release_version import ROOT, version

class ReleaseVersionTests(unittest.TestCase):
    def test_source_and_manifest_agree(self):
        self.assertRegex(version(), r"^\d+\.\d+\.\d+$")

    def test_tag_must_match(self):
        command = [sys.executable, str(ROOT / "scripts/release_version.py"), "--tag"]
        good = subprocess.run(command + ["v" + version()], capture_output=True, text=True)
        self.assertEqual(good.returncode, 0, good.stderr)
        bad = subprocess.run(command + ["v999.999.999"], capture_output=True, text=True)
        self.assertNotEqual(bad.returncode, 0)

    def test_manifest_mismatch_and_invalid_version_rejected(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            (root / "restorer").mkdir()
            (root / "android").mkdir()
            package = root / "restorer/__init__.py"
            manifest = root / "android/AndroidManifest.xml"
            package.write_text('__version__ = "1.2.3"')
            template = '<manifest xmlns:android="http://schemas.android.com/apk/res/android" android:versionName="{}" android:versionCode="{}"/>'
            manifest.write_text(template.format("1.2.2", 100))
            with self.assertRaises(ValueError):
                version(root)
            manifest.write_text(template.format("1.2.3", 0))
            with self.assertRaises(ValueError):
                version(root)
            manifest.write_text(template.format("1.2.3", 100))
            self.assertEqual(version(root), "1.2.3")
            package.write_text('__version__ = "1.2.3-rc1"')
            with self.assertRaises(ValueError):
                version(root)
