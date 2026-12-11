import request from "@/utils/request";

export function webhookGet() {
  return request({ url: "/webhook", headers: { isMask: false }, method: "get" });
}

export function webhookSave(data) {
  return request({ url: "/webhook", headers: { isMask: false }, method: "post", data });
}

export function webhookRotateToken() {
  return request({ url: "/webhook", headers: { isMask: false }, method: "put", data: {} });
}

export function webhookRevealToken() {
  return request({ url: "/webhook/token/reveal", headers: { isMask: false }, method: "post", data: {} });
}

export function webhookRevokeLegacyToken() {
  return request({ url: "/webhook/token/legacy", headers: { isMask: false }, method: "delete", data: {} });
}
