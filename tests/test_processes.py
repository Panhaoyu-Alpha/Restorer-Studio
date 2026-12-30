from __future__ import annotations

import unittest

from restorer.processes import _argument_value


class ProcessTests(unittest.TestCase):
    def test_process_argument_reading(self):
        args = ["javaw", "--gameDir", "A B", "--version=1.20.1"]
        self.assertEqual(_argument_value(args, "--gameDir"), "A B")
        self.assertEqual(_argument_value(args, "--version"), "1.20.1")
        self.assertEqual(_argument_value(args, "--missing"), "")


if __name__ == "__main__":
    unittest.main()
