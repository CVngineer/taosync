import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class WebhookIntegrationWiringTests(unittest.TestCase):
    def test_android_service_registers_webhook_routes(self):
        source = (ROOT / "service/main.py").read_text(encoding="utf-8")

        self.assertIn("webhookController.SyncWebhook", source)
        self.assertIn("webhookAdminController.WebhookAdmin", source)

    def test_webhook_page_unwraps_standard_response_envelope(self):
        source = (ROOT / "web/src/views/pages/webhook/index.vue").read_text(encoding="utf-8")

        self.assertIn("const response = await webhookGet();", source)
        self.assertIn("const data = unwrapWebhookResponse(response);", source)
        self.assertIn("const response = await webhookSave", source)
        self.assertIn("const response = await webhookRotateToken();", source)

    def test_webhook_admin_does_not_write_http_response_from_executor(self):
        source = (ROOT / "controller/webhookAdminController.py").read_text(encoding="utf-8")

        self.assertNotIn("run_on_executor", source)
        self.assertIn("async def _run", source)
        self.assertIn("await asyncio.wrap_future", source)
    def test_webhook_mapper_handles_invalid_stored_allowlist(self):
        source = (ROOT / "mapper/webhookMapper.py").read_text(encoding="utf-8")

        self.assertIn("except (TypeError, json.JSONDecodeError):", source)
        self.assertIn("allowed_job_ids = []", source)
        self.assertIn("isinstance(allowed_job_ids, list) else []", source)

    def test_webhook_ingress_limits_body_and_request_id(self):
        source = (ROOT / "controller/webhookController.py").read_text(encoding="utf-8")

        self.assertIn("MAX_WEBHOOK_BODY_BYTES", source)
        self.assertIn("requestId", source)
        self.assertIn("[:MAX_REQUEST_ID_LENGTH]", source)

    def test_startup_initializes_webhook_schema(self):
        source = (ROOT / "service/system/onStart.py").read_text(encoding="utf-8")

        self.assertIn("webhookMapper.ensure_tables()", source)


if __name__ == "__main__":
    unittest.main()
