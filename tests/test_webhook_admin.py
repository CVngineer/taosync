import unittest
from unittest.mock import patch

from service.system import webhookService


class WebhookAdminServiceTests(unittest.TestCase):
    @patch("service.system.webhookService.webhookMapper")
    def test_public_config_never_returns_token_material(self, mapper):
        mapper.get_config.return_value = {
            "enabled": 1,
            "allowedJobIds": [5],
            "tokenSalt": "salt-value",
            "tokenHash": "hash-value",
            "tokenCreatedAt": 1,
            "tokenRotatedAt": 2,
        }

        config = webhookService.get_public_config()

        self.assertEqual(config["allowedJobIds"], [5])
        self.assertTrue(config["hasToken"])
        self.assertNotIn("tokenSalt", config)
        self.assertNotIn("tokenHash", config)
        self.assertNotIn("reusableTokenSalt", config)
        self.assertNotIn("reusableTokenHash", config)
        self.assertNotIn("reusableTokenCiphertext", config)
        self.assertFalse(config["hasReusableToken"])
        self.assertTrue(config["hasLegacyToken"])

    @patch("service.system.webhookService.webhookMapper")
    def test_public_config_marks_reusable_token_without_exposing_secret_material(self, mapper):
        mapper.get_config.return_value = {
            "enabled": 1,
            "allowedJobIds": [5],
            "reusableTokenSalt": "salt-value",
            "reusableTokenHash": "hash-value",
            "reusableTokenCiphertext": "ciphertext-value",
        }
        config = webhookService.get_public_config()
        self.assertTrue(config["hasToken"])
        self.assertTrue(config["hasReusableToken"])
        self.assertFalse(config["hasLegacyToken"])
        self.assertNotIn("ciphertext-value", str(config))

    @patch("service.system.webhookService.jobMapper.getJobList")
    @patch("service.system.webhookService.webhookMapper")
    def test_saving_config_requires_existing_enabled_allowlist(self, mapper, get_job):
        get_job.return_value = [
            {"id": 2, "enable": 1},
            {"id": 8, "enable": 1},
        ]
        webhookService.save_config(True, [8, 2, 8])

        mapper.update_config.assert_called_once_with(True, [2, 8])
        with self.assertRaises(ValueError):
            webhookService.save_config(True, [])


if __name__ == "__main__":
    unittest.main()
