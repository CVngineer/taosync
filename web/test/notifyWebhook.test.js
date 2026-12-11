import test from "node:test";
import assert from "node:assert/strict";
import { createWebhookPreviewContext, getWebhookPreset, parseWebhookHeaders, renderWebhookBody, validateWebhookParams } from "../src/utils/notifyWebhook.js";

test("JSON values render recursively and whole placeholders retain numeric types", () => {
  const context = { ...createWebhookPreviewContext(), title: 'A "quoted" title\n{{literal}}' };
  const result = renderWebhookBody(JSON.stringify({ count: "{{successNum}}", text: "Done: {{successNum}} / {{title}}", nested: ["{{jobId}}", { "{{title}}": "{{title}}" }], flag: true, empty: null }), context);
  assert.equal(result.count, 2);
  assert.equal(result.text, `Done: 2 / ${context.title}`);
  assert.deepEqual(result.nested, [1, { "{{title}}": context.title }]);
  assert.equal(result.flag, true);
  assert.equal(result.empty, null);
  assert.doesNotThrow(() => JSON.parse(JSON.stringify(result)));
});

test("invalid JSON, scalar roots, unknown and broken placeholders are rejected", () => {
  for (const [body, code] of [["{", "invalidBodyJson"], ["null", "bodyObjectRequired"], ['"text"', "bodyObjectRequired"], ['{"a":"{{missing}}"}', "unknownPlaceholder"], ['{"a":"{{title}"}', "invalidPlaceholder"]]) {
    assert.throws(() => renderWebhookBody(body, createWebhookPreviewContext()), (error) => error.code === code);
  }
});

test("headers require a JSON object with string values and no line breaks", () => {
  assert.deepEqual(parseWebhookHeaders('{"X-Example":"test"}'), { "X-Example": "test" });
  for (const headers of ["[]", "null", '{"X-Test":1}', JSON.stringify({ "X-Test": "a\r\nb" }), JSON.stringify({ "X-\nTest": "a" })]) {
    assert.throws(() => parseWebhookHeaders(headers), (error) => error.code === "headersObjectRequired");
  }
});

test("presets preserve expected message shapes and valid JSON", () => {
  const context = createWebhookPreviewContext();
  const n8n = renderWebhookBody(getWebhookPreset("n8n").bodyTemplate, context);
  assert.equal(n8n.event, "notification.test");
  assert.equal(n8n.duration, 12);
  assert.equal(n8n.jobId, 1);
  assert.equal(n8n.files.length, 2);
  assert.deepEqual(n8n.fileNames, ["example-1.txt", "example-2.txt"]);
  assert.equal(n8n.failedFiles.length, 1);
  assert.equal(n8n.failedFiles[0].status, 7);
  assert.equal(context.fileCount, 2);
  assert.equal(context.failedFileCount, 1);
  assert.equal(context.status, 3);
  assert.ok(context.filesText.includes("/example/target/example-1.txt"));
  const rendered = renderWebhookBody('{"files":"{{files}}","count":"{{fileCount}}","summary":"Files: {{fileNames}}"}', context);
  assert.deepEqual(rendered.files, context.files);
  assert.equal(rendered.count, 2);
  assert.equal(rendered.summary, "Files: " + JSON.stringify(context.fileNames));
  for (const [preset, type] of [["wecomText", "text"], ["wecomMarkdown", "markdown"]]) {
    const config = getWebhookPreset(preset);
    assert.equal(config.responseMode, "wecom");
    assert.deepEqual(renderWebhookBody(config.bodyTemplate, context), { msgtype: type, [type]: { content: `${context.title}\n${context.content}` } });
  }
  assert.equal(getWebhookPreset("custom"), null);
});

test("validation allows LAN HTTP endpoints and rejects credentials or unsupported protocols", () => {
  const params = { url: "http://192.168.1.10:5678/webhook/taosync", method: "POST", headers: "{}", ...getWebhookPreset("n8n") };
  assert.equal(validateWebhookParams(params).successNum, 2);
  for (const url of ["file:///tmp/test", "http://user:pass@localhost/", "invalid"]) {
    assert.throws(() => validateWebhookParams({ ...params, url }), (error) => error.code === "invalidUrl");
  }
});
