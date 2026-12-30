"""Device-wide appearance, independent of the random local HTTP port."""
import json
import os
import re
import tempfile

DEFAULT = dict(mode="system", theme="coast", color="#198565")


def validate(value):
    if (not isinstance(value, dict) or value.get("mode") not in ("system", "light", "dark")
            or value.get("theme") not in ("coast", "minimal", "grid")
            or not isinstance(value.get("color"), str)
            or not re.fullmatch("#[a-fA-F0-9]{6}", value["color"])):
        raise ValueError("无效的外观参数")
    return {k: value[k].lower() for k in DEFAULT}


def read(path):
    try:
        with path.open("rb") as stream:
            return validate(json.loads(stream.read(1024)))
    except (OSError, ValueError, RecursionError):
        return DEFAULT.copy()


def save(path, value):
    prefs = validate(value)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf8") as file:
            json.dump(prefs, file)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)
    return prefs
