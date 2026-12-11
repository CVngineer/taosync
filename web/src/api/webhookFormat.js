export function unwrapWebhookResponse(response) {
  return response.data;
}

export function buildWebhookRequestExample(jobId) {
  return `POST /svr/noAuth/webhook/sync\nAuthorization: Bearer <TOKEN>\nContent-Type: application/json\n\n{"jobId": ${jobId || "<允许的作业ID>"}}`;
}

export function formatWebhookAuditTime(seconds) {
  if (seconds == null || seconds === "" || typeof seconds === "boolean") return "—";
  const timestamp = Number(seconds);
  if (!Number.isFinite(timestamp) || timestamp <= 0) return "—";
  const date = new Date(timestamp * 1000);
  if (Number.isNaN(date.getTime())) return "—";
  const pad = (value) => String(value).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:${pad(date.getSeconds())}`;
}

export function formatWebhookOutcome(outcome) {
  const labels = {
    accepted: "已接受触发",
    already_running: "作业已在运行",
    unauthorized: "Token 缺失或无效",
    forbidden: "未启用或作业未获允许",
    invalid_request: "请求参数无效",
    payload_too_large: "请求内容过大",
    failed: "触发失败",
  };
  return Object.hasOwn(labels, outcome) ? labels[outcome] : outcome || "—";
}
