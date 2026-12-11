import test from "node:test";
import assert from "node:assert/strict";

import { buildWebhookRequestExample, formatWebhookAuditTime, formatWebhookOutcome, unwrapWebhookResponse } from "../src/api/webhookFormat.js";

test("unwrapWebhookResponse returns the backend envelope payload", () => {
  assert.deepEqual(
    unwrapWebhookResponse({ code: 200, data: { config: { enabled: true } }, msg: "success" }),
    { config: { enabled: true } },
  );
});

test("audit time converts Unix seconds to local calendar time", () => {
  const seconds = 1794128891;
  const date = new Date(seconds * 1000);
  const pad = (value) => String(value).padStart(2, "0");
  assert.equal(formatWebhookAuditTime(seconds), `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`);
  for (const invalid of [null, undefined, "", false, "invalid", NaN, Infinity, -1]) {
    assert.equal(formatWebhookAuditTime(invalid), "—");
  }
});

test("audit outcomes have readable labels and preserve unknown results", () => {
  assert.equal(formatWebhookOutcome("invalid_request"), "请求参数无效");
  assert.equal(formatWebhookOutcome("accepted"), "已接受触发");
  assert.equal(formatWebhookOutcome("future_result"), "future_result");
  assert.equal(formatWebhookOutcome("constructor"), "constructor");
  assert.equal(formatWebhookOutcome(null), "—");
});

test("buildWebhookRequestExample produces a valid separate Authorization and Content-Type header", () => {
  assert.equal(
    buildWebhookRequestExample(42),
    "POST /svr/noAuth/webhook/sync\nAuthorization: Bearer <TOKEN>\nContent-Type: application/json\n\n{\"jobId\": 42}",
  );
});
