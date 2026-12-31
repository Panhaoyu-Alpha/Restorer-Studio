"""Microsoft direct device-flow responses, with no external account or network."""
import io
import json
import unittest
from unittest.mock import patch
from urllib.error import HTTPError

from restorer.account import Account, AUTH, request


class DeviceStatusTests(unittest.TestCase):
    def reply(self, reason, endpoint="token"):
        url = AUTH + endpoint
        raw = json.dumps({"error": reason, "error_description": "PRIVATE-INFO"}).encode()
        with patch("restorer.account.urllib.request.build_opener") as opener:
            opener.return_value.open.side_effect = HTTPError(url, 400, "", {}, io.BytesIO(raw))
            return request(url, form={"device_code": "PRIVATE-CODE"})

    def test_expected_progress_only_while_polling(self):
        for reason in ("authorization_pending", "slow_down"):
            self.assertEqual(self.reply(reason), {"error": reason})
            with self.assertRaises(ValueError):
                self.reply(reason, "devicecode")

    def test_failure_classes_and_redaction(self):
        for reason, clue in (
            ("authorization_declined", "拒绝"), ("access_denied", "未获批准"),
            ("expired_token", "过期"), ("bad_verification_code", "未识别"),
            ("invalid_client", "Client ID"), ("unauthorized_client", "无权"),
            ("PRIVATE-UNKNOWN", "未能完成"), ([], "未能完成"),
        ):
            with self.subTest(reason=reason), self.assertRaises(ValueError) as caught:
                self.reply(reason)
            self.assertIn(clue, str(caught.exception))
            self.assertNotIn("PRIVATE", str(caught.exception))

    def test_last_fraction_of_a_second_does_not_expire_early(self):
        login = Account()
        login.code_deadline = 20.1
        login.state = dict(stage="code", code="EXAMPLE1")
        with patch("restorer.account.time.monotonic", return_value=20):
            self.assertEqual(login.snapshot()["remaining"], 1)
        with patch("restorer.account.time.monotonic", return_value=20.2):
            status = login.snapshot()
            self.assertNotIn("code", status)
            self.assertEqual(status["stage"], "waiting")
