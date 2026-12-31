import errno
import unittest
from unittest.mock import patch,call
from app import open_workbench, desktop_path


class DesktopStartup(unittest.TestCase):
    @patch("app.make_server")
    def test_busy_default_port(self, make):
        make.side_effect = [OSError(errno.EADDRINUSE, "occupied"), "ok"]
        self.assertEqual(open_workbench(None, "token", "web"), "ok")
        self.assertEqual(make.call_args_list, [call("127.0.0.1", p, "token", "web", login_path=desktop_path()) for p in (8765,0)])

    @patch("app.make_server")
    def test_no_silent_fallback_for_explicit_ports_or_other_errors(self, make):
        for port, code in ((8765,errno.EADDRINUSE), (None,errno.EACCES)):
            make.reset_mock()
            make.side_effect=OSError(code, "error")
            with self.assertRaises(OSError):open_workbench(port, "token", "web")
            self.assertEqual(make.call_count,1)
