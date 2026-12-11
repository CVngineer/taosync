import importlib
import unittest
from unittest.mock import patch


class WebhookSecurityContractTests(unittest.TestCase):
    def test_new_token_can_be_verified_without_persisting_plaintext(self):
        webhook_service = importlib.import_module("service.system.webhookService")

        token, record = webhook_service.create_token_record()

        self.assertTrue(token)
        self.assertNotIn(token, str(record))
        self.assertTrue(webhook_service.verify_token(token, record))
        self.assertFalse(webhook_service.verify_token("wrong-token", record))

    def test_reusable_token_is_encrypted_revealable_and_verifiable(self):
        webhook_service = importlib.import_module("service.system.webhookService")
        config = {"server": {"passwdStr": "unit-test-installation-secret"}}
        with patch.object(webhook_service, "getConfig", return_value=config):
            token, record = webhook_service.create_reusable_token_record()
            stored = dict(record)
            self.assertNotIn(token, str(record))
            self.assertTrue(record["reusableTokenCiphertext"])
            self.assertTrue(webhook_service.verify_token(token, stored))
            with patch.object(webhook_service.webhookMapper, "get_config", return_value=stored):
                self.assertEqual(webhook_service.reveal_reusable_token(), token)

    def test_legacy_token_cannot_be_revealed_but_remains_accepted_until_revoked(self):
        webhook_service = importlib.import_module("service.system.webhookService")
        legacy_token, legacy_record = webhook_service.create_token_record()
        with patch.object(webhook_service.webhookMapper, "get_config", return_value=legacy_record):
            with self.assertRaisesRegex(ValueError, "生成新 Token"):
                webhook_service.reveal_reusable_token()
        self.assertTrue(webhook_service.verify_token(legacy_token, legacy_record))

    def test_legacy_and_reusable_credentials_are_both_accepted(self):
        webhook_service = importlib.import_module("service.system.webhookService")
        legacy_token, legacy_record = webhook_service.create_token_record()
        with patch.object(webhook_service, "getConfig", return_value={
            "server": {"passwdStr": "unit-test-installation-secret"}
        }):
            reusable_token, reusable_record = webhook_service.create_reusable_token_record()
        combined = {**legacy_record, **reusable_record}
        self.assertTrue(webhook_service.verify_token(legacy_token, combined))
        self.assertTrue(webhook_service.verify_token(reusable_token, combined))
        self.assertFalse(webhook_service.verify_token("unrelated-token", combined))

    def test_generate_reusable_token_does_not_replace_legacy_verifier(self):
        webhook_service = importlib.import_module("service.system.webhookService")
        legacy_token, legacy_record = webhook_service.create_token_record()
        with patch.object(webhook_service, "getConfig", return_value={
            "server": {"passwdStr": "unit-test-installation-secret"}
        }), patch.object(webhook_service.webhookMapper, "save_reusable_token_record") as save:
            new_token = webhook_service.generate_token(rotated=True)
        record = save.call_args.args[0]
        self.assertTrue(webhook_service.verify_token(legacy_token, legacy_record))
        self.assertTrue(webhook_service.verify_token(new_token, record))
        self.assertNotIn(new_token, str(record))

    def test_job_id_validation_accepts_positive_integer_only(self):
        webhook_service = importlib.import_module("service.system.webhookService")

        self.assertEqual(webhook_service.validate_job_id(12), 12)
        for invalid in (None, False, True, 0, -1, "12", 12.0):
            with self.assertRaises(ValueError):
                webhook_service.validate_job_id(invalid)

    def test_config_normalizes_unique_allowed_jobs(self):
        webhook_service = importlib.import_module("service.system.webhookService")

        self.assertEqual(webhook_service.normalize_allowed_job_ids([3, 1, 3]), [1, 3])
        with self.assertRaises(ValueError):
            webhook_service.normalize_allowed_job_ids([])


if __name__ == "__main__":
    unittest.main()
