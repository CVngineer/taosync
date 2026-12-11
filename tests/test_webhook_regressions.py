import inspect
import json
import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application, create_signed_value

from controller.webhookAdminController import WebhookAdmin, WebhookLegacyTokenRevoke, WebhookTokenReveal
from controller.webhookController import SyncWebhook
from mapper import webhookMapper


class WebhookAdminThreadingTests(unittest.TestCase):
    def test_admin_http_methods_are_coroutines_on_the_ioloop_thread(self):
        self.assertTrue(inspect.iscoroutinefunction(WebhookAdmin.get))
        self.assertTrue(inspect.iscoroutinefunction(WebhookAdmin.post))
        self.assertTrue(inspect.iscoroutinefunction(WebhookAdmin.put))


class WebhookAdminHttpTests(AsyncHTTPTestCase):
    def get_app(self):
        return Application([(r"/svr/webhook", WebhookAdmin)], cookie_secret="test-secret")

    @patch("controller.webhookAdminController.userService.getUser")
    @patch.object(WebhookAdmin, "_get_data")
    def test_authenticated_get_returns_the_standard_data_envelope(self, get_data, get_user):
        user = {"id": 1, "userName": "admin", "passwd": "hash"}
        get_user.return_value = user
        get_data.return_value = {"config": {"enabled": False}, "jobs": [], "audit": []}
        cookie = create_signed_value("test-secret", "tao_sync", json.dumps(user)).decode()
        response = self.fetch("/svr/webhook", headers={"Cookie": f"tao_sync={cookie}"})
        self.assertEqual(response.code, 200)
        self.assertEqual(json.loads(response.body)["data"], get_data.return_value)


class WebhookRouteRegistrationTests(unittest.TestCase):
    def test_all_business_entrypoints_register_webhook_routes(self):
        project_root = os.path.dirname(os.path.dirname(__file__))
        for relative_path in ("main.py", "service/main.py"):
            with open(os.path.join(project_root, relative_path), encoding="utf-8") as source_file:
                source = source_file.read()
            self.assertIn('r"/svr/noAuth/webhook/sync"', source, relative_path)
            self.assertIn('r"/svr/webhook"', source, relative_path)
            self.assertIn('r"/svr/webhook/token/reveal"', source, relative_path)
            self.assertIn('r"/svr/webhook/token/legacy"', source, relative_path)


class WebhookInputLimitTests(AsyncHTTPTestCase):
    def get_app(self):
        return Application([(r"/svr/noAuth/webhook/sync", SyncWebhook)])

    @patch("controller.webhookController.webhookMapper.add_audit")
    def test_rejects_oversize_body_without_dispatching(self, audit):
        with patch("controller.webhookController.webhookService.trigger_allowed_job") as trigger:
            response = self.fetch(
                "/svr/noAuth/webhook/sync",
                method="POST",
                headers={"Authorization": "Bearer token", "Content-Type": "application/json"},
                body=json.dumps({"jobId": 1, "padding": "x" * 9000}),
            )
        self.assertEqual(response.code, 413)
        trigger.assert_not_called()

    @patch("controller.webhookController.webhookMapper.add_audit")
    @patch("controller.webhookController.webhookService.trigger_allowed_job")
    def test_truncates_unbounded_client_request_id_before_audit(self, trigger, audit):
        trigger.return_value = "accepted"
        response = self.fetch(
            "/svr/noAuth/webhook/sync",
            method="POST",
            headers={
                "Authorization": "Bearer token",
                "Content-Type": "application/json",
                "X-Request-Id": "x" * 1000,
            },
            body=json.dumps({"jobId": 1}),
        )
        self.assertEqual(response.code, 202)
        self.assertLessEqual(len(audit.call_args.args[0]), 128)


class WebhookMapperResilienceTests(unittest.TestCase):
    def test_corrupt_allowlist_fails_closed(self):
        row = {"enabled": 1, "allowedJobIds": "not-json", "tokenSalt": "s", "tokenHash": "h"}
        decoded = webhookMapper._decode_config(row)
        self.assertEqual(decoded["enabled"], 0)
        self.assertEqual(decoded["allowedJobIds"], [])

    def test_audit_prunes_old_rows_to_the_configured_limit(self):
        with tempfile.TemporaryDirectory() as directory:
            dbname = os.path.join(directory, "webhook.db")
            with patch("common.sqlBase.getConfig", return_value={"db": {"dbname": dbname}}), patch.object(
                webhookMapper, "MAX_AUDIT_ROWS", 2
            ):
                webhookMapper._TABLES_READY = False
                webhookMapper.ensure_tables()
                for request_id in ("one", "two", "three"):
                    webhookMapper.add_audit(request_id, 1, "accepted")
                self.assertEqual(len(webhookMapper.get_audit(10)), 2)

    def test_old_database_migrates_without_changing_legacy_token(self):
        with tempfile.TemporaryDirectory() as directory:
            dbname = os.path.join(directory, "old-webhook.db")
            with sqlite3.connect(dbname) as conn:
                conn.execute(
                    "create table webhook_config(singleton integer primary key, enabled integer not null, "
                    "tokenSalt text, tokenHash text, allowedJobIds text not null default '[]', "
                    "tokenCreatedAt integer, tokenRotatedAt integer, updatedAt integer not null)"
                )
                conn.execute(
                    "insert into webhook_config(singleton, enabled, tokenSalt, tokenHash, updatedAt) "
                    "values(1, 1, 'old-salt', 'old-hash', 1)"
                )
            with patch("common.sqlBase.getConfig", return_value={"db": {"dbname": dbname}}), \
                    patch.object(webhookMapper, "_TABLES_READY", False):
                webhookMapper.ensure_tables()
                config = webhookMapper.get_config()
                columns = {row[1] for row in webhookMapper.sqlBase.fetchall(
                    "pragma table_info(webhook_config)"
                )}
            self.assertEqual(config["tokenSalt"], "old-salt")
            self.assertEqual(config["tokenHash"], "old-hash")
            self.assertIn("reusableTokenCiphertext", columns)
            self.assertFalse(config.get("reusableTokenCiphertext"))

    def test_legacy_revoke_requires_reusable_token_and_preserves_new_token(self):
        from service.system import webhookService

        with tempfile.TemporaryDirectory() as directory:
            dbname = os.path.join(directory, "webhook-revoke.db")
            with patch("common.sqlBase.getConfig", return_value={"db": {"dbname": dbname}}), \
                    patch.object(webhookMapper, "_TABLES_READY", False), \
                    patch.object(webhookService, "getConfig", return_value={
                        "server": {"passwdStr": "unit-test-installation-secret"}
                    }):
                webhookMapper.ensure_tables()
                legacy_token, legacy_record = webhookService.create_token_record()
                reusable_token, reusable_record = webhookService.create_reusable_token_record()
                webhookMapper.save_token_record(legacy_record)
                with self.assertRaisesRegex(ValueError, "可重复查看"):
                    webhookMapper.revoke_legacy_token()
                webhookMapper.save_reusable_token_record(reusable_record)
                webhookMapper.revoke_legacy_token()
                current = webhookMapper.get_config()
                self.assertFalse(webhookService.verify_token(legacy_token, current))
                self.assertTrue(webhookService.verify_token(reusable_token, current))
                self.assertEqual(webhookService.reveal_reusable_token(), reusable_token)


if __name__ == "__main__":
    unittest.main()
