import json
import unittest
from unittest.mock import patch

from tornado.testing import AsyncHTTPTestCase
from tornado.web import Application

from controller.webhookController import SyncWebhook


class WebhookHttpContractTests(AsyncHTTPTestCase):
    def get_app(self):
        return Application([(r"/svr/noAuth/webhook/sync", SyncWebhook)])

    @patch("controller.webhookController.webhookMapper.add_audit")
    @patch("controller.webhookController.webhookService.trigger_allowed_job")
    def test_returns_202_for_accepted_request(self, trigger, audit):
        trigger.return_value = "accepted"
        response = self.fetch(
            "/svr/noAuth/webhook/sync",
            method="POST",
            headers={"Authorization": "Bearer test-token", "Content-Type": "application/json"},
            body=json.dumps({"jobId": 9}),
        )

        self.assertEqual(response.code, 202)
        self.assertEqual(json.loads(response.body)["msg"], "accepted")
        trigger.assert_called_once_with("test-token", 9)

    @patch("controller.webhookController.webhookMapper.add_audit")
    def test_rejects_missing_bearer_token(self, audit):
        response = self.fetch(
            "/svr/noAuth/webhook/sync",
            method="POST",
            headers={"Content-Type": "application/json"},
            body=json.dumps({"jobId": 9}),
        )

        self.assertEqual(response.code, 401)
        audit.assert_called_once()


if __name__ == "__main__":
    unittest.main()
