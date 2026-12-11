import json
import logging
import uuid

from tornado.web import RequestHandler

from mapper import webhookMapper
from service.system import webhookService


MAX_WEBHOOK_BODY_BYTES = 8 * 1024
MAX_REQUEST_ID_LENGTH = 128


class SyncWebhook(RequestHandler):
    """Token-authenticated, allowlist-only entry point for n8n."""

    def _audit(self, request_id, job_id, outcome, source_hint):
        """Audit is best-effort: a storage failure must not turn a valid result into 500."""
        try:
            if (isinstance(job_id, bool) or not isinstance(job_id, int)
                    or not 0 < job_id <= webhookService.MAX_JOB_ID):
                job_id = None
            webhookMapper.add_audit(request_id, job_id, outcome, source_hint)
        except Exception:
            logging.getLogger().exception("webhook audit write failed requestId=%s", request_id)

    def _write_result(self, status, message, request_id):
        self.set_status(status)
        self.set_header("Content-Type", "application/json; charset=UTF-8")
        self.write(json.dumps({"code": status, "msg": message, "requestId": request_id}))

    def post(self):
        request_id = (self.request.headers.get("X-Request-Id") or str(uuid.uuid4()))[:MAX_REQUEST_ID_LENGTH]
        source_hint = self.request.remote_ip[:64]
        job_id = None
        try:
            if len(self.request.body) > MAX_WEBHOOK_BODY_BYTES:
                self._audit(request_id, job_id, "payload_too_large", source_hint)
                self._write_result(413, "request body is too large", request_id)
                return
            authorization = self.request.headers.get("Authorization", "")
            if not authorization.startswith("Bearer ") or not authorization[7:].strip():
                raise webhookService.WebhookUnauthorizedError("missing bearer token")
            try:
                payload = json.loads(self.request.body.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ValueError("request body must be JSON")
            if not isinstance(payload, dict):
                raise ValueError("request body must be an object")
            job_id = payload.get("jobId")
            outcome = webhookService.trigger_allowed_job(authorization[7:].strip(), job_id)
            self._audit(request_id, job_id, outcome, source_hint)
            self._write_result(202, outcome, request_id)
        except webhookService.WebhookUnauthorizedError as exc:
            self._audit(request_id, job_id, "unauthorized", source_hint)
            self._write_result(401, str(exc), request_id)
        except (webhookService.WebhookDisabledError, PermissionError) as exc:
            self._audit(request_id, job_id, "forbidden", source_hint)
            self._write_result(403, str(exc), request_id)
        except ValueError as exc:
            self._audit(request_id, job_id, "invalid_request", source_hint)
            self._write_result(400, str(exc), request_id)
        except Exception:
            logging.getLogger().exception("webhook dispatch failed requestId=%s", request_id)
            self._audit(request_id, job_id, "failed", source_hint)
            self._write_result(500, "webhook dispatch failed", request_id)
