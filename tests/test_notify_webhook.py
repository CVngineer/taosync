"""Offline contracts for JSON-template Webhook notifications."""

import copy
import json
import unittest
from unittest.mock import Mock, patch

import requests

from service.notify import notifyService, webhookNotify


def webhook_params(**changes):
    params = {
        "url": "https://example.test/hooks/notify?token=fake-private-token",
        "headers": '{}',
        "bodyTemplate": json.dumps({"title": "{{title}}", "content": "{{content}}"}),
    }
    params.update(changes)
    return params


def notification(params=None, method=5, **changes):
    value = {"id": 1, "enable": 1, "method": method,
             "params": json.dumps(webhook_params() if params is None else params)}
    value.update(changes)
    return value


def response(status=200, payload=None):
    result = Mock()
    result.status_code = status
    result.json.return_value = payload
    result.text = "fake-sensitive-response-body"
    return result


class OfflineTestCase(unittest.TestCase):
    def setUp(self):
        super().setUp()
        # Fail closed if an implementation accidentally bypasses the request mocks.
        self.enterContext(patch(
            "requests.sessions.Session.request",
            side_effect=AssertionError("Real network requests are forbidden in this test"),
        ))


class WebhookParameterTests(OfflineTestCase):
    def test_defaults_are_normalized_without_mutating_configuration(self):
        params = webhook_params()
        original = copy.deepcopy(params)
        normalized = webhookNotify.validate_webhook_params(params)
        self.assertEqual(normalized["method"], "POST")
        self.assertEqual(normalized["responseMode"], "http")
        self.assertFalse(normalized["notSendNull"])
        self.assertEqual(normalized["headers"], {})
        self.assertEqual(normalized["bodyTemplate"], {"title": "{{title}}", "content": "{{content}}"})
        self.assertEqual(params, original)

    def test_put_and_explicit_headers_are_supported(self):
        normalized = webhookNotify.validate_webhook_params(webhook_params(
            method=" put ", headers=json.dumps({"X-Example": "value"}),
            responseMode="wecom", notSendNull=True,
        ))
        self.assertEqual(normalized["method"], "PUT")
        self.assertEqual(normalized["headers"], {"X-Example": "value"})
        self.assertEqual(normalized["responseMode"], "wecom")
        self.assertTrue(normalized["notSendNull"])

    def test_url_requires_http_or_https_without_embedded_credentials(self):
        for url in (
            "ftp://example.test/file", "file:///tmp/example", "javascript:alert(1)",
            "https:///missing-host", "", "https://user:fake-secret@example.test/hook",
            "https://user@example.test/hook", "https://example.test:99999/hook",
            "https://example.test/hook\r\nInjected: value",
        ):
            with self.subTest(url=url), self.assertRaises(ValueError):
                webhookNotify.validate_webhook_params(webhook_params(url=url))
        for url in ("http://example.test/hook", "https://example.test:8443/hook"):
            with self.subTest(url=url):
                self.assertEqual(webhookNotify.validate_webhook_params(webhook_params(url=url))["url"], url)

    def test_headers_reject_invalid_json_types_and_crlf_injection(self):
        invalid = (
            "{", "[]", "null", '{"X-Number":1}',
            json.dumps({"X-Example": "safe\r\nInjected: value"}),
            json.dumps({"Bad\nName": "value"}),
            json.dumps({"Bad Name": "value"}),
        )
        for headers in invalid:
            with self.subTest(headers=headers), self.assertRaises(ValueError):
                webhookNotify.validate_webhook_params(webhook_params(headers=headers))

    def test_body_requires_valid_json_object_or_array(self):
        for template in (None, {}, "{", "null", "42", '"text"', "true", '{"value":NaN}'):
            with self.subTest(template=template), self.assertRaises(ValueError):
                webhookNotify.validate_webhook_params(webhook_params(bodyTemplate=template))
        self.assertEqual(
            webhookNotify.validate_webhook_params(webhook_params(bodyTemplate='["{{title}}"]'))["bodyTemplate"],
            ["{{title}}"],
        )

    def test_invalid_method_response_mode_and_null_suppression_type_are_rejected(self):
        for changes in ({"method": "GET"}, {"method": "DELETE"}, {"method": 5},
                        {"responseMode": "anything"}, {"notSendNull": "false"},
                        {"notSendNull": 1}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                webhookNotify.validate_webhook_params(webhook_params(**changes))

    def test_unknown_or_unclosed_value_placeholders_are_rejected(self):
        for value in ("{{unknownVariable}}", "prefix {{unknownVariable}} suffix",
                      "{{title", "title}}", "{{https://example.test/?token=fake-secret}}"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                webhookNotify.validate_webhook_params(webhook_params(
                    bodyTemplate=json.dumps({"nested": ["ok", {"value": value}]}),
                ))

    def test_configuration_errors_do_not_echo_sensitive_configuration_values(self):
        secret = "fake-private-template-secret"
        for changes in (
            {"url": "https://user:" + secret + "@example.test/hook"},
            {"headers": '{"Authorization":"' + secret},
            {"bodyTemplate": '{"secret":"' + secret},
        ):
            with self.subTest(changes=changes):
                with self.assertRaises(ValueError) as caught:
                    webhookNotify.validate_webhook_params(webhook_params(**changes))
                self.assertNotIn(secret, str(caught.exception))


class WebhookTemplateTests(OfflineTestCase):
    def test_quotes_newlines_and_windows_paths_remain_json_string_values(self):
        title = '同步完成 "电影"\n第二行\t制表'
        content = '文件 C:\\media\\a "quote".mkv\n内容\r\n完成'
        params = webhook_params(bodyTemplate=json.dumps({
            "title": "{{title}}", "content": "prefix: {{content}}",
            "literal": "C:\\static\\path",
        }))
        payload = webhookNotify.build_webhook_payload(params, title, content)
        self.assertEqual(payload["title"], title)
        self.assertEqual(payload["content"], "prefix: " + content)
        self.assertEqual(payload["literal"], "C:\\static\\path")
        self.assertEqual(json.loads(json.dumps(payload, ensure_ascii=False)), payload)

    def test_nested_arrays_preserve_exact_types_and_only_interpolate_values(self):
        template = {
            "{{title}}": ["{{taskId}}", {"duration": "{{duration}}", "zero": "{{failNum}}",
                             "message": "task={{taskId}}; duration={{duration}}"}],
            "{{notAValuePlaceholder}}": True, "constant": None,
        }
        payload = webhookNotify.build_webhook_payload(
            webhook_params(bodyTemplate=json.dumps(template)), "title", "content",
            {"taskId": 123, "duration": 1.25, "failNum": 0},
        )
        self.assertIn("{{title}}", payload)
        self.assertTrue(payload["{{notAValuePlaceholder}}"])
        self.assertIs(type(payload["{{title}}"][0]), int)
        self.assertIs(type(payload["{{title}}"][1]["duration"]), float)
        self.assertEqual(payload["{{title}}"][1]["zero"], 0)
        self.assertEqual(payload["{{title}}"][1]["message"], "task=123; duration=1.25")
        self.assertIsNone(payload["constant"])

    def test_every_documented_context_field_is_available(self):
        context = webhookNotify.example_webhook_context()
        fields = {
            "event", "taskId", "jobId", "jobName", "status", "statusName",
            "srcPath", "dstPath", "allNum", "successNum", "failNum", "otherNum",
            "duration", "size", "sizeText", "startTime", "endTime", "error",
            "files", "fileNames", "filesText", "fileCount", "failedFiles",
            "failedFilesText", "failedFileCount",
        }
        self.assertTrue(fields.issubset(context))
        template = {field: "{{" + field + "}}" for field in fields}
        template.update(title="{{title}}", content="{{content}}")
        payload = webhookNotify.build_webhook_payload(
            webhook_params(bodyTemplate=json.dumps(template)), "test title", "test content", context,
        )
        self.assertEqual(payload, {**{field: context[field] for field in fields},
                                   "title": "test title", "content": "test content"})

    def test_file_arrays_and_counts_preserve_types_and_do_not_alias_context(self):
        name = '文件 "quote"\nline\\name.mkv'
        files = [{"name": name, "srcPath": "/source", "dstPath": "/target",
                  "size": 1024, "operation": "copy", "status": 2, "error": ""}]
        failed = [{**files[0], "status": 7, "error": '错误 "detail"\nnext'}]
        context = {
            "files": files, "fileNames": [name], "filesText": name, "fileCount": 1,
            "failedFiles": failed, "failedFilesText": failed[0]["error"], "failedFileCount": 1,
        }
        template = [{"nested": {field: "{{" + field + "}}" for field in context}},
                    "files={{files}}"]
        payload = webhookNotify.build_webhook_payload(
            webhook_params(bodyTemplate=json.dumps(template)), "title", "content", context,
        )
        nested = payload[0]["nested"]
        self.assertEqual(nested, context)
        self.assertIsInstance(nested["files"], list)
        self.assertIsInstance(nested["failedFiles"], list)
        self.assertIs(type(nested["fileCount"]), int)
        self.assertEqual(json.loads(payload[1].removeprefix("files=")), files)
        self.assertEqual(json.loads(json.dumps(payload, ensure_ascii=False)), payload)
        nested["files"][0]["name"] = "changed"
        self.assertEqual(context["files"][0]["name"], name)

    def test_unavailable_context_defaults_to_empty_arrays_zero_counts_and_empty_text(self):
        template = {"files": "{{files}}", "names": "{{fileNames}}",
                    "failed": "{{failedFiles}}", "count": "{{fileCount}}",
                    "error": "{{error}}"}
        payload = webhookNotify.build_webhook_payload(
            webhook_params(bodyTemplate=json.dumps(template)), "title", "content",
        )
        self.assertEqual(payload, {"files": [], "names": [], "failed": [], "count": 0, "error": ""})

    def test_invalid_or_non_json_context_is_rejected_before_sending(self):
        for context in ([], {"taskId": object()}, {"taskId": float("nan")}):
            with self.subTest(context=context), self.assertRaises(ValueError):
                webhookNotify.build_webhook_payload(
                    webhook_params(bodyTemplate='{"task":"{{taskId}}"}'), "title", "content", context,
                )


class WebhookDeliveryTests(OfflineTestCase):
    def test_http_mode_accepts_202_and_204_without_parsing_response_json(self):
        for status in (200, 202, 204, 299):
            with self.subTest(status=status), patch(
                "service.notify.webhookNotify.requests.request", return_value=response(status)
            ) as send:
                self.assertIsNone(webhookNotify.send_webhook(webhook_params(), "title", "content"))
                send.return_value.json.assert_not_called()
                self.assertEqual(send.call_args.args[0], "POST")
                self.assertEqual(send.call_args.kwargs["json"], {"title": "title", "content": "content"})
                self.assertEqual(send.call_args.kwargs["timeout"], (10, 30))
                self.assertFalse(send.call_args.kwargs["allow_redirects"])

    def test_put_uses_json_and_user_headers(self):
        with patch("service.notify.webhookNotify.requests.request", return_value=response(204)) as send:
            webhookNotify.send_webhook(webhook_params(
                method="PUT", headers='{"X-Example":"value"}', bodyTemplate='["{{taskId}}"]',
            ), "title", "content", {"taskId": 12})
        self.assertEqual(send.call_args.args[0], "PUT")
        self.assertEqual(send.call_args.kwargs["headers"], {"X-Example": "value"})
        self.assertEqual(send.call_args.kwargs["json"], [12])

    def test_http_failure_and_redirect_do_not_expose_url_token_or_response_body(self):
        params = webhook_params(headers='{"Authorization":"Bearer fake-header-secret"}')
        for status in (302, 400, 500):
            with self.subTest(status=status), patch(
                "service.notify.webhookNotify.requests.request", return_value=response(status)
            ):
                with self.assertRaises(RuntimeError) as caught:
                    webhookNotify.send_webhook(params, "fake-private-title", "fake-private-content")
                message = str(caught.exception)
                for secret in (params["url"], "fake-private-token", "fake-header-secret",
                               "fake-sensitive-response-body", "fake-private-content"):
                    self.assertNotIn(secret, message)
                self.assertIn(str(status), message)

    def test_transport_errors_are_sanitized_without_retries(self):
        details = "https://example.test/?token=fake-private-token fake-sensitive-response-body"
        for error in (requests.Timeout(details), requests.ConnectionError(details),
                      requests.RequestException(details), ValueError(details)):
            with self.subTest(error=type(error).__name__), patch(
                "service.notify.webhookNotify.requests.request", side_effect=error
            ) as send:
                with self.assertRaises(RuntimeError) as caught:
                    webhookNotify.send_webhook(webhook_params(), "title", "content")
                self.assertNotIn("fake-private-token", str(caught.exception))
                self.assertNotIn("fake-sensitive-response-body", str(caught.exception))
                send.assert_called_once()

    def test_wecom_requires_integer_errcode_zero(self):
        with patch("service.notify.webhookNotify.requests.request", return_value=response(200, {"errcode": 0})):
            self.assertIsNone(webhookNotify.send_webhook(webhook_params(responseMode="wecom"), "title", "content"))
        for payload in ({"errcode": 40014, "errmsg": "fake-sensitive-response-body"},
                        {}, {"errcode": False}, {"errcode": "0"}, [], None):
            with self.subTest(payload=payload), patch(
                "service.notify.webhookNotify.requests.request", return_value=response(200, payload)
            ):
                with self.assertRaises(RuntimeError) as caught:
                    webhookNotify.send_webhook(webhook_params(responseMode="wecom"), "title", "content")
                self.assertNotIn("fake-sensitive-response-body", str(caught.exception))
                self.assertNotIn("fake-private-token", str(caught.exception))

    def test_wecom_non_json_response_is_sanitized(self):
        result = response(200)
        result.json.side_effect = ValueError("fake-sensitive-response-body")
        with patch("service.notify.webhookNotify.requests.request", return_value=result):
            with self.assertRaises(RuntimeError) as caught:
                webhookNotify.send_webhook(webhook_params(responseMode="wecom"), "title", "content")
        self.assertNotIn("fake-sensitive-response-body", str(caught.exception))


class WebhookNotificationServiceTests(OfflineTestCase):
    def test_not_send_null_skips_only_no_sync_notifications(self):
        value = notification(webhook_params(notSendNull=True))
        with patch("service.notify.notifyService.webhookNotify.send_webhook") as send:
            notifyService.sendNotify(value, "title", "content", needNotSync=True, context={"taskId": 1})
            send.assert_not_called()
            notifyService.sendNotify(value, "title", "content", needNotSync=False, context={"taskId": 1})
            send.assert_called_once()
            self.assertEqual(send.call_args.args[3], {"taskId": 1})

    def test_default_not_send_null_false_still_sends_no_sync_notification(self):
        with patch("service.notify.notifyService.webhookNotify.send_webhook") as send:
            notifyService.sendNotify(notification(), "title", "content", needNotSync=True)
            send.assert_called_once()

    def test_suppressed_notification_still_rejects_invalid_configuration(self):
        value = notification(webhook_params(url="ftp://example.test/hook", notSendNull=True))
        with patch("service.notify.notifyService.webhookNotify.send_webhook") as send:
            with self.assertRaises(ValueError):
                notifyService.sendNotify(value, "title", "content", needNotSync=True)
            send.assert_not_called()

    def test_add_and_edit_validate_before_persistence(self):
        for operation, mapper_method in ((notifyService.addNewNotify, "addNotify"),
                                         (notifyService.editNotify, "editNotify")):
            with self.subTest(operation=operation.__name__), patch.object(
                notifyService.notifyMapper, mapper_method
            ) as persist:
                for params in (webhook_params(url="ftp://example.test/hook"),
                               webhook_params(bodyTemplate='{"bad":"{{unknown}}"}')):
                    with self.assertRaises(ValueError):
                        operation(notification(params))
                persist.assert_not_called()
                valid = notification()
                operation(valid)
                persist.assert_called_once_with(valid)

    def test_invalid_params_json_is_rejected_by_add_edit_and_test(self):
        for operation in (notifyService.addNewNotify, notifyService.editNotify, notifyService.testNotify):
            for params in ("{", "[]", "null"):
                with self.subTest(operation=operation.__name__, params=params), patch(
                    "service.notify.notifyService.notifyMapper"
                ) as mapper, patch("service.notify.notifyService.webhookNotify.send_webhook") as send:
                    invalid = notification()
                    invalid["params"] = params
                    with self.assertRaises(ValueError):
                        operation(invalid)
                    mapper.addNotify.assert_not_called()
                    mapper.editNotify.assert_not_called()
                    send.assert_not_called()

    def test_test_action_sends_one_request_with_example_context(self):
        with patch("service.notify.notifyService.webhookNotify.send_webhook") as send, patch(
            "service.notify.notifyService.webhookNotify.build_webhook_payload"
        ) as build, patch("service.notify.notifyService.G", return_value="test content"):
            notifyService.testNotify(notification())
            send.assert_called_once()
            build.assert_not_called()
            params, title, content, context = send.call_args.args
            self.assertEqual(params, webhook_params())
            self.assertEqual(title, "TaoSync Test")
            self.assertEqual(content, "test content")
            self.assertEqual(context["event"], "notification.test")
            self.assertTrue(context["files"])
            self.assertTrue(context["failedFiles"])
        with patch("service.notify.notifyService.webhookNotify.send_webhook") as send:
            with self.assertRaises(ValueError):
                notifyService.testNotify(notification(webhook_params(bodyTemplate='{"bad":"{{unknown}}"}')))
            send.assert_not_called()

    def test_legacy_custom_json_notification_keeps_existing_request_contract(self):
        params = {"url": "https://example.test/legacy", "method": "POST",
                  "contentType": "application/json", "needContent": True,
                  "titleName": "subject", "contentName": "message", "notSendNull": False}
        with patch("service.notify.notifyService.requests.request", return_value=response(200)) as send:
            notifyService.sendNotify(notification(params, method=0), "title", "content", context={"taskId": 12})
        send.assert_called_once_with("POST", params["url"],
                                     json={"subject": "title", "message": "content"}, timeout=(10, 30))

    def test_legacy_serverchan_dingtalk_wecom_and_lark_still_dispatch(self):
        with patch("service.notify.notifyService.sc.send") as send:
            notifyService.sendNotify(notification({"sendKey": "fake-key"}, method=1), "title", "content")
            send.assert_called_once_with("fake-key", "title", (10, 30), "content")
        with patch("service.notify.notifyService.requests.post", return_value=response(200, {"errcode": 0})) as send:
            notifyService.sendNotify(notification({"url": "https://example.test/dingtalk"}, method=2), "title", "content")
            self.assertEqual(send.call_args.kwargs["json"]["text"]["content"], "title\n\ncontent")
        with patch("service.notify.notifyService.requests.get", return_value=response(200, {"errcode": 0, "access_token": "fake-access"})) as get, patch(
            "service.notify.notifyService.requests.post", return_value=response(200, {"errcode": 0})
        ) as send:
            notifyService.sendNotify(notification({"corpid": "fake-corp", "corpsecret": "fake-secret",
                                                    "agentid": 1}, method=3), "title", "content")
            get.assert_called_once()
            self.assertEqual(send.call_args.kwargs["json"]["agentid"], 1)
        with patch("service.notify.notifyService.requests.post", return_value=response(200, {"code": 0})) as send:
            notifyService.sendNotify(notification({"url": "https://example.test/lark"}, method=4), "title", "content")
            self.assertEqual(send.call_args.kwargs["json"]["card"]["header"]["title"]["content"], "title")


if __name__ == "__main__":
    unittest.main()
