import json
import os
import tempfile
import unittest
from unittest.mock import patch

from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application, create_signed_value

from controller.webhookAdminController import WebhookAdmin, WebhookLegacyTokenRevoke, WebhookTokenReveal
from controller.webhookController import SyncWebhook
from mapper import webhookMapper
from service.system import webhookService


class WebhookSaveValidationTests(unittest.TestCase):
    def test_allowlist_requires_entries_only_when_requested(self):
        with self.assertRaises(ValueError):
            webhookService.normalize_allowed_job_ids([])
        self.assertEqual(
            webhookService.normalize_allowed_job_ids([], require_nonempty=False), []
        )
        self.assertEqual(
            webhookService.normalize_allowed_job_ids([8, 2, 8]), [2, 8]
        )
        for invalid in (None, {}, "1", [True], [0], [2**63]):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                webhookService.normalize_allowed_job_ids(invalid, require_nonempty=False)

    def test_job_id_accepts_sqlite_boundary_without_accepting_overflow(self):
        self.assertEqual(webhookService.MAX_JOB_ID, 2**63 - 1)
        self.assertEqual(webhookService.validate_job_id(2**63 - 1), 2**63 - 1)
        for invalid in (True, False, 0, -1, "1", 1.0, None, 2**63, 10**100):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                webhookService.validate_job_id(invalid)

    @patch("service.system.webhookService.webhookMapper")
    @patch("service.system.webhookService.jobMapper")
    def test_enabled_save_reads_jobs_once_and_persists_normalized_allowlist(self, jobs, mapper):
        jobs.getJobList.return_value = [
            {"id": 2, "enable": 1}, {"id": 8, "enable": 1}
        ]
        result = webhookService.save_config(True, [8, 2, 8])
        jobs.getJobList.assert_called_once_with()
        jobs.getJobById.assert_not_called()
        mapper.update_config.assert_called_once_with(True, [2, 8])
        self.assertIs(result, mapper.update_config.return_value)
        mapper.save_token_record.assert_not_called()

    @patch("service.system.webhookService.webhookMapper")
    @patch("service.system.webhookService.jobMapper")
    def test_invalid_enabled_allowlist_does_not_write_partial_configuration(self, jobs, mapper):
        cases = (
            ([], [{"id": 1, "enable": 1}]),
            ([1], []),
            ([1], [{"id": 1, "enable": 0}]),
            ([1, 2], [{"id": 1, "enable": 1}]),
        )
        for allowed, available in cases:
            with self.subTest(allowed=allowed, available=available):
                jobs.reset_mock()
                mapper.reset_mock()
                jobs.getJobList.return_value = available
                with self.assertRaises(ValueError):
                    webhookService.save_config(True, allowed)
                mapper.update_config.assert_not_called()
                mapper.save_token_record.assert_not_called()

    @patch("service.system.webhookService.webhookMapper")
    @patch("service.system.webhookService.jobMapper")
    def test_disabled_save_accepts_empty_or_stale_jobs_without_job_lookup(self, jobs, mapper):
        for allowed in ([], [1]):
            with self.subTest(allowed=allowed):
                mapper.reset_mock()
                webhookService.save_config(False, allowed)
                mapper.update_config.assert_called_once_with(False, allowed)
                mapper.save_token_record.assert_not_called()
        jobs.getJobList.assert_not_called()
        jobs.getJobById.assert_not_called()

    def test_disabled_save_preserves_persisted_token_material(self):
        with tempfile.TemporaryDirectory() as directory:
            dbname = os.path.join(directory, "webhook-save.db")
            with patch("common.sqlBase.getConfig", return_value={"db": {"dbname": dbname}}), \
                    patch.object(webhookMapper, "_TABLES_READY", False), \
                    patch("service.system.webhookService.jobMapper.getJobList") as get_jobs:
                record = {"tokenSalt": "existing-salt", "tokenHash": "existing-hash"}
                webhookMapper.save_token_record(record, rotated=True)
                before = webhookMapper.get_config()
                webhookService.save_config(False, [1])
                after = webhookMapper.get_config()
                self.assertEqual(after["enabled"], 0)
                self.assertEqual(after["allowedJobIds"], [1])
                for field in ("tokenSalt", "tokenHash", "tokenCreatedAt", "tokenRotatedAt"):
                    self.assertEqual(after[field], before[field])
                get_jobs.assert_not_called()


class WebhookAdminSaveHttpTests(AsyncHTTPTestCase):
    def get_app(self):
        return Application([
            (r"/svr/webhook", WebhookAdmin),
            (r"/svr/webhook/token/reveal", WebhookTokenReveal),
            (r"/svr/webhook/token/legacy", WebhookLegacyTokenRevoke),
        ], cookie_secret="save-test-secret")

    def setUp(self):
        super().setUp()
        user = {"id": 1, "userName": "admin", "passwd": "test-password-hash"}
        self.get_user = self.enterContext(
            patch("controller.webhookAdminController.userService.getUser", return_value=user)
        )
        cookie = create_signed_value("save-test-secret", "tao_sync", json.dumps(user)).decode()
        self.headers = {"Cookie": f"tao_sync={cookie}", "Content-Type": "application/json"}
        self.jobs = self.enterContext(patch("service.system.webhookService.jobMapper"))
        self.mapper = self.enterContext(patch("service.system.webhookService.webhookMapper"))
        self.jobs.getJobList.return_value = [{"id": 1, "enable": 1}]
        self.config = {
            "enabled": 0, "allowedJobIds": [],
            "tokenSalt": "private-salt", "tokenHash": "private-hash",
            "tokenCreatedAt": 1, "tokenRotatedAt": 2,
        }
        self.mapper.get_config.side_effect = lambda: self.config.copy()

        def update_config(enabled, allowed):
            self.config.update(enabled=int(enabled), allowedJobIds=allowed)
            return self.config.copy()

        self.mapper.update_config.side_effect = update_config

    def request(self, body, method="POST", path="/svr/webhook"):
        if method in ("GET", "HEAD", "DELETE") and body == "":
            body = None
        return self.fetch(path, method=method, headers=self.headers, body=body)

    def assert_bad_request(self, response):
        self.assertEqual(response.code, 400, response.body)
        payload = json.loads(response.body)
        self.assertEqual(payload["code"], 400)
        self.assertIsInstance(payload["msg"], str)
        self.assertTrue(payload["msg"])
        self.mapper.update_config.assert_not_called()
        self.mapper.save_token_record.assert_not_called()

    def test_malformed_json_returns_400_without_writing(self):
        self.assert_bad_request(self.request('{"enabled":'))

    def test_non_object_json_returns_400_without_writing(self):
        for body in ("[]", "null", '"string"'):
            with self.subTest(body=body):
                self.assert_bad_request(self.request(body))

    def test_missing_or_non_boolean_enabled_returns_400(self):
        for request in ({"allowedJobIds": [1]}, {"enabled": 1, "allowedJobIds": [1]}):
            with self.subTest(request=request):
                self.assert_bad_request(self.request(json.dumps(request)))

    def test_enabling_without_selected_jobs_returns_400(self):
        self.assert_bad_request(self.request(json.dumps({"enabled": True, "allowedJobIds": []})))

    def test_enabling_missing_job_returns_400(self):
        self.jobs.getJobList.return_value = []
        self.assert_bad_request(self.request(json.dumps({"enabled": True, "allowedJobIds": [1]})))

    def test_enabling_disabled_job_returns_400(self):
        self.jobs.getJobList.return_value = [{"id": 1, "enable": 0}]
        self.assert_bad_request(self.request(json.dumps({"enabled": True, "allowedJobIds": [1]})))

    def test_unexpected_failure_returns_generic_500_without_exception_details(self):
        self.mapper.update_config.side_effect = RuntimeError("database path and private failure details")
        response = self.request(json.dumps({"enabled": True, "allowedJobIds": [1]}))
        self.assertEqual(response.code, 500)
        payload = json.loads(response.body)
        self.assertEqual(payload["code"], 500)
        self.assertEqual(payload["msg"], "自动触发配置处理失败，请检查服务日志")
        self.assertNotIn("private failure details", response.body.decode())

    def test_valid_save_still_returns_public_configuration_with_200(self):
        response = self.request(json.dumps({"enabled": True, "allowedJobIds": [1]}))
        self.assertEqual(response.code, 200, response.body)
        payload = json.loads(response.body)
        self.assertEqual(payload["code"], 200)
        self.assertTrue(payload["data"]["enabled"])
        self.assertEqual(payload["data"]["allowedJobIds"], [1])
        self.assertTrue(payload["data"]["hasToken"])
        self.assertNotIn("tokenSalt", payload["data"])
        self.assertNotIn("tokenHash", payload["data"])

    def test_disabling_with_no_selection_still_returns_200(self):
        response = self.request(json.dumps({"enabled": False, "allowedJobIds": []}))
        self.assertEqual(response.code, 200, response.body)
        self.assertFalse(json.loads(response.body)["data"]["enabled"])
        self.jobs.getJobList.assert_not_called()
        self.mapper.save_token_record.assert_not_called()

    def test_token_generation_returns_reusable_token_with_200(self):
        with patch.object(webhookService, "getConfig", return_value={
            "server": {"passwdStr": "unit-test-installation-secret"}
        }):
            response = self.request("{}", method="PUT")
        self.assertEqual(response.code, 200, response.body)
        payload = json.loads(response.body)
        self.assertEqual(payload["code"], 200)
        token = payload["data"]["token"]
        self.assertIsInstance(token, str)
        self.assertGreater(len(token), 20)
        self.mapper.save_token_record.assert_not_called()
        self.mapper.save_reusable_token_record.assert_called_once()
        self.assertTrue(self.mapper.save_reusable_token_record.call_args.kwargs["rotated"])
        self.assertNotIn(token, str(self.mapper.save_reusable_token_record.call_args))
        self.assertNotIn("tokenHash", payload["data"]["config"])
        self.mapper.update_config.assert_not_called()

    def test_reveal_is_explicit_admin_action_and_never_cached(self):
        with patch("controller.webhookAdminController.webhookService.reveal_reusable_token",
                   return_value="unit-test-token") as reveal:
            response = self.request("{}", method="POST", path="/svr/webhook/token/reveal")
        self.assertEqual(response.code, 200)
        self.assertEqual(json.loads(response.body)["data"]["token"], "unit-test-token")
        self.assertEqual(response.headers["Cache-Control"], "no-store, no-cache, must-revalidate, private")
        self.assertEqual(response.headers["Pragma"], "no-cache")
        reveal.assert_called_once_with()

    def test_token_routes_reject_inherited_methods_without_mutating_tokens(self):
        with patch("controller.webhookAdminController.webhookService.generate_token") as generate, \
                patch("controller.webhookAdminController.webhookService.reveal_reusable_token") as reveal, \
                patch("controller.webhookAdminController.webhookService.revoke_legacy_token") as revoke:
            reveal_response = self.request("{}", method="PUT", path="/svr/webhook/token/reveal")
            legacy_response = self.request("{}", method="PUT", path="/svr/webhook/token/legacy")
            reveal_get_response = self.request(None, method="GET", path="/svr/webhook/token/reveal")
        self.assertEqual(reveal_response.code, 405)
        self.assertEqual(legacy_response.code, 405)
        self.assertEqual(reveal_get_response.code, 405)
        generate.assert_not_called()
        reveal.assert_not_called()
        revoke.assert_not_called()

    def test_legacy_token_revocation_is_explicit_authenticated_and_no_store(self):
        with patch("controller.webhookAdminController.webhookService.revoke_legacy_token",
                   return_value={"hasLegacyToken": False, "hasReusableToken": True}) as revoke:
            response = self.request(None, method="DELETE", path="/svr/webhook/token/legacy")
        self.assertEqual(response.code, 200)
        self.assertFalse(json.loads(response.body)["data"]["hasLegacyToken"])
        self.assertEqual(response.headers["Cache-Control"], "no-store, no-cache, must-revalidate, private")
        revoke.assert_called_once_with()


class WebhookLargeJobIdHttpTests(AsyncHTTPTestCase):
    def get_app(self):
        return Application([(r"/svr/noAuth/webhook/sync", SyncWebhook)])

    @patch("controller.webhookController.webhookMapper.add_audit")
    @patch("service.system.webhookService.jobService.doJobManual")
    @patch("service.system.webhookService.webhookMapper.get_config")
    def test_oversize_job_id_returns_400_and_audits_null_job_id(self, config, dispatch, audit):
        response = self.fetch(
            "/svr/noAuth/webhook/sync", method="POST",
            headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"},
            body=json.dumps({"jobId": 2**63}),
        )
        self.assertEqual(response.code, 400, response.body)
        self.assertEqual(json.loads(response.body)["code"], 400)
        config.assert_not_called()
        dispatch.assert_not_called()
        audit.assert_called_once()
        self.assertIsNone(audit.call_args.args[1])
        self.assertEqual(audit.call_args.args[2], "invalid_request")


if __name__ == "__main__":
    unittest.main()
