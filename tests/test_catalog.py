import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from restorer.catalog import Catalog, BUNDLED, RELEASES


class CatalogTests(unittest.TestCase):
    def test_offline(self):
        c = Catalog()
        with patch("restorer.catalog.fetch", side_effect=TimeoutError):
            c.refresh()
        self.assertEqual(c.state, "offline")
        self.assertEqual(len(c.rows), 78)
        self.assertEqual(len(RELEASES), 7)
        self.assertEqual(c.resolve("26.4.1-rc-4"), (5140, 1073742181))

    def test_new_snapshot_and_release(self):
        versions = [{"id": k, "type": row[1], "releaseTime": row[0], "sha1":"a"*40}
                    for k, row in BUNDLED.items()]
        records = []
        for i, (key, kind) in enumerate([("27.1-snapshot-1", "snapshot"), ("27.1", "release")]):
            new = dict(id=key,type=kind,releaseTime=f"2027-01-0{i+1}T00:00:00+00:00",sha1=str(i)*40)
            versions.insert(0,new)
            records.append(dict(**new,data_version=5200+i,protocol_version=1073742200 if not i else 780))
        versions.append(dict(id="25w01a",type="snapshot",releaseTime="2025-01-01T00:00:00+00:00",sha1="a"*40))
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp)/"list.json"
            cache.write_text("bad")
            c = Catalog()
            c.load(cache)
            with patch("restorer.catalog.fetch",side_effect=[dict(versions=versions), [dict(records[0],sha1="f"*40)]]):
                c.refresh()
            self.assertEqual(len(c.rows),80)
            with self.assertRaises(ValueError):
                c.resolve("27.1-snapshot-1")
            with patch("restorer.catalog.fetch", side_effect=[dict(versions=versions),records]):
                c.refresh()
            second = Catalog()
            second.load(cache)
            self.assertEqual(second.resolve("27.1-snapshot-1"), (5200,1073742200))
            self.assertEqual(second.view()["versions"][0]["id"],"27.1")
            self.assertNotIn("25w01a",second.rows)
            self.assertNotIn("27.1",RELEASES)
            with patch("restorer.catalog.fetch",side_effect=OSError):
                second.refresh()
            self.assertEqual(second.resolve("27.1"),(5201,780))
