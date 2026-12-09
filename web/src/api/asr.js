import { request } from "./http.js";

/** 服务端语音识别能力探测；未登录时由调用方决定是否降级。 */
export function getAsrStatus() {
  return request("/api/asr/status", { skipAuthRedirect: true });
}

/** 上传一段录音并返回转写文本。 */
export function transcribeAudio(formData) {
  return request("/api/asr/transcribe", { method: "POST", body: formData });
}
