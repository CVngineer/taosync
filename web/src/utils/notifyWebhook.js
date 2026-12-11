export const webhookPlaceholderKeys = [
  "title", "content", "event", "taskId", "jobId", "jobName", "status", "statusName",
  "srcPath", "dstPath", "allNum", "successNum", "failNum", "otherNum",
  "duration", "size", "sizeText", "startTime", "endTime", "error",
  "files", "fileNames", "filesText", "fileCount", "failedFiles", "failedFilesText", "failedFileCount",
];

const placeholderKeys = new Set(webhookPlaceholderKeys);

export class NotifyWebhookValidationError extends Error {
  constructor(code, placeholder = "") {
    super(code);
    this.code = code;
    this.placeholder = placeholder;
  }
}

function parseJson(value, code) {
  try {
    return JSON.parse(value);
  } catch {
    throw new NotifyWebhookValidationError(code);
  }
}

function placeholderValue(key, context) {
  const name = key.trim();
  if (!placeholderKeys.has(name)) {
    throw new NotifyWebhookValidationError("unknownPlaceholder", name);
  }
  return Object.hasOwn(context, name) ? context[name] : "";
}

function renderValue(value, context) {
  if (Array.isArray(value)) return value.map((item) => renderValue(item, context));
  if (value !== null && typeof value === "object") {
    return Object.fromEntries(Object.entries(value).map(([key, item]) => [key, renderValue(item, context)]));
  }
  if (typeof value !== "string") return value;
  const exact = value.match(/^{{\s*([^{}]*?)\s*}}$/);
  if (exact) return placeholderValue(exact[1], context);
  const rendered = value.replace(/{{\s*([^{}]*?)\s*}}/g, (_match, key) => {
    const replacement = placeholderValue(key, context);
    if (replacement == null) return "";
    return typeof replacement === "object" ? JSON.stringify(replacement) : String(replacement);
  });
  // Check the original literal so braces in a job title do not become template syntax.
  if (value.replace(/{{\s*([^{}]*?)\s*}}/g, "").includes("{{")
      || value.replace(/{{\s*([^{}]*?)\s*}}/g, "").includes("}}")) {
    throw new NotifyWebhookValidationError("invalidPlaceholder");
  }
  return rendered;
}

export function renderWebhookBody(bodyTemplate, context) {
  const body = parseJson(bodyTemplate, "invalidBodyJson");
  if (body === null || typeof body !== "object") {
    throw new NotifyWebhookValidationError("bodyObjectRequired");
  }
  return renderValue(body, context);
}

export function parseWebhookHeaders(headers = "{}") {
  const result = parseJson(headers, "invalidHeadersJson");
  if (result === null || typeof result !== "object" || Array.isArray(result)
      || Object.entries(result).some(([key, value]) => !key || typeof value !== "string" || /[\r\n]/.test(key + value))) {
    throw new NotifyWebhookValidationError("headersObjectRequired");
  }
  return result;
}

export function validateWebhookParams(params, context = createWebhookPreviewContext()) {
  let url;
  try {
    url = new URL(params.url);
  } catch {
    throw new NotifyWebhookValidationError("invalidUrl");
  }
  if (!["http:", "https:"].includes(url.protocol) || url.username || url.password) {
    throw new NotifyWebhookValidationError("invalidUrl");
  }
  if (!["POST", "PUT"].includes(params.method)) throw new NotifyWebhookValidationError("invalidMethod");
  if (!["http", "wecom"].includes(params.responseMode)) throw new NotifyWebhookValidationError("invalidResponseMode");
  parseWebhookHeaders(params.headers);
  return renderWebhookBody(params.bodyTemplate, context);
}

export function getWebhookPreset(preset) {
  if (preset === "wecomText" || preset === "wecomMarkdown") {
    const type = preset === "wecomText" ? "text" : "markdown";
    return {
      responseMode: "wecom",
      bodyTemplate: JSON.stringify({ msgtype: type, [type]: { content: "{{title}}\n{{content}}" } }, null, 2),
    };
  }
  if (preset === "n8n") {
    const keys = ["title", "content", "event", "jobName", "statusName", "taskId", "jobId",
      "successNum", "failNum", "allNum", "sizeText", "duration", "endTime", "files", "fileNames", "failedFiles"];
    return {
      responseMode: "http",
      bodyTemplate: JSON.stringify(Object.fromEntries(keys.map((key) => [key, `{{${key}}}`])), null, 2),
    };
  }
  return null;
}

export function createWebhookPreviewContext(locale = "zh-CN") {
  const english = locale.toLowerCase().startsWith("en");
  const sampleFile = (name, size, status, error = "") => ({
    name, srcPath: "/example/source/" + name, dstPath: "/example/target/" + name, size, operation: "copy", status, error,
  });
  const files = [sampleFile("example-1.txt", 1024, 2), sampleFile("example-2.txt", 2048, 2)];
  const failedFiles = [sampleFile("example-3.txt", 4096, 7, english ? "Example error" : "示例错误")];
  const filesText = files.map((file) => "- " + file.dstPath).join("\n");
  const failedFilesText = failedFiles.map((file) => "- " + file.dstPath + (english ? " (" : "（") + file.error + (english ? ")" : "）")).join("\n");
  return {
    title: english ? "TaoSync sync complete" : "TaoSync 同步完成",
    content: english
      ? "Example sync job: 2 succeeded, 1 failed\n\nSuccessfully transferred 2 files:\n" + filesText + "\n\nFailed files:\n" + failedFilesText
      : "示例同步作业：成功 2，失败 1\n\n本次成功转存 2 个文件：\n" + filesText + "\n\n失败文件：\n" + failedFilesText,
    event: "notification.test",
    taskId: 1001, jobId: 1, jobName: english ? "Example sync job" : "示例同步作业",
    status: 3, statusName: english ? "Finished (partially failed)" : "完成（部分失败）",
    srcPath: "/example/source", dstPath: "/example/target",
    allNum: 3, successNum: 2, failNum: 1, otherNum: 0,
    duration: 12, size: 3072, sizeText: "3.00 KB",
    startTime: "2026-11-08T12:00:00+08:00", endTime: "2026-11-08T12:00:12+08:00", error: "",
    files, fileNames: files.map((file) => file.name), filesText, fileCount: files.length,
    failedFiles, failedFilesText, failedFileCount: failedFiles.length,
  };
}
