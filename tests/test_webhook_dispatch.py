import unittest
from unittest.mock import patch

from common.LNG import G
from service.system import webhookService


class WebhookDispatchContractTests(unittest.TestCase):
    @patch("service.system.webhookService.webhookMapper")
    def test_dispatches_an_allowed_job(self, mapper):
        mapper.get_config.return_value = {
            "enabled": 1,
            "tokenSalt": "salt",
            "tokenHash": "hash",
            "allowedJobIds": [7],
        }
        with patch("service.system.webhookService.verify_token", return_value=True), patch(
            "service.system.webhookService.jobService.doJobManual"
        ) as manual:
            outcome = webhookService.trigger_allowed_job("valid", 7)

        self.assertEqual(outcome, "accepted")
        manual.assert_called_once_with(7)

    @patch("service.system.webhookService.webhookMapper")
    def test_rejects_a_job_outside_allowlist(self, mapper):
        mapper.get_config.return_value = {
            "enabled": 1,
            "tokenSalt": "salt",
            "tokenHash": "hash",
            "allowedJobIds": [7],
        }
        with patch("service.system.webhookService.verify_token", return_value=True):
            with self.assertRaisesRegex(PermissionError, "not allowed"):
                webhookService.trigger_allowed_job("valid", 8)

    @patch("service.system.webhookService.G", return_value="job_running")
    @patch("service.system.webhookService.webhookMapper")
    def test_returns_already_running_without_rethrowing(self, mapper, translate):
        mapper.get_config.return_value = {
            "enabled": 1,
            "tokenSalt": "salt",
            "tokenHash": "hash",
            "allowedJobIds": [7],
        }
        with patch("service.system.webhookService.verify_token", return_value=True), patch(
            "service.system.webhookService.jobService.doJobManual",
            side_effect=Exception("job_running"),
        ):
            outcome = webhookService.trigger_allowed_job("valid", 7)

        self.assertEqual(outcome, "already_running")


if __name__ == "__main__":
    unittest.main()
