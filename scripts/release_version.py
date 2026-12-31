"""Read and validate the release version against the Android manifest."""
import argparse
import ast
import re
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ANDROID = "{http://schemas.android.com/apk/res/android}"

def version(root=ROOT):
    root = Path(root)
    tree = ast.parse((root / "restorer/__init__.py").read_text(encoding="utf-8"))
    values = [ast.literal_eval(node.value) for node in tree.body
              if isinstance(node, ast.Assign) and any(
                  isinstance(target, ast.Name) and target.id == "__version__"
                  for target in node.targets)]
    if len(values) != 1 or not isinstance(values[0], str) or not re.fullmatch(
            r"(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)", values[0]):
        raise ValueError("Expected exactly one stable X.Y.Z version in restorer/__init__.py")
    current = values[0]
    manifest = ET.parse(root / "android/AndroidManifest.xml").getroot()
    if manifest.attrib.get(ANDROID + "versionName") != current:
        raise ValueError("Android versionName differs from Python package version")
    code = manifest.attrib.get(ANDROID + "versionCode", "")
    if not code.isdecimal() or not 0 < int(code) <= 2100000000:
        raise ValueError("Android versionCode must be a positive integer")
    return current

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tag", help="Require this exact release tag")
    args = parser.parse_args()
    current = version()
    if args.tag is not None and args.tag != "v" + current:
        parser.error("Expected tag v" + current)
    print(current)
