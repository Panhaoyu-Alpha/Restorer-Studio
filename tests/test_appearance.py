import tempfile
import unittest
from pathlib import Path
from restorer import appearance


class AppearanceTests(unittest.TestCase):
    def test_persistence(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "studio" / "appearance.json"
            self.assertEqual(appearance.read(path), appearance.DEFAULT)
            for mode in ("light", "dark", "system"):
                for theme in ("coast", "minimal", "grid"):
                    value = dict(mode=mode, theme=theme, color="#de1207")
                    self.assertEqual(appearance.save(path, {**value, "ignored": True}), value)
                    self.assertEqual(appearance.read(path), value)
            self.assertEqual(list(path.parent.iterdir()), [path])
            path.write_bytes(b"corrupt")
            self.assertEqual(appearance.read(path), appearance.DEFAULT)

    def test_invalid(self):
        for key, value in (("mode","auto"),("theme","other"),("color","#fff"),
                           ("color","</script>"),("mode",False),("color",12)):
            with self.assertRaises(ValueError):
                appearance.validate({**appearance.DEFAULT, key:value})
