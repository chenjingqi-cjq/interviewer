/**
 * 音频输入/输出设备偏好。
 * 麦克风偏好会带进 getUserMedia 约束；扬声器偏好通过 setSinkId 应用到播放器。
 * 选择结果保存在 localStorage，准备页和面试页共用。
 */

const MIC_KEY = "teae.audio.input";
const SPEAKER_KEY = "teae.audio.output";

function read(key) {
  try {
    return localStorage.getItem(key) || "";
  } catch (_error) {
    return "";
  }
}

function write(key, value) {
  try {
    if (value) localStorage.setItem(key, value);
    else localStorage.removeItem(key);
  } catch (_error) {
    // 隐私模式下忽略，仅本次会话生效。
  }
}

export function getPreferredMicId() {
  return read(MIC_KEY);
}

export function setPreferredMicId(deviceId) {
  write(MIC_KEY, deviceId);
}

export function getPreferredSpeakerId() {
  return read(SPEAKER_KEY);
}

export function setPreferredSpeakerId(deviceId) {
  write(SPEAKER_KEY, deviceId);
}

function supportsOutputSelection() {
  return typeof HTMLMediaElement !== "undefined" && "setSinkId" in HTMLMediaElement.prototype;
}

/** 麦克风约束：选了设备就用 exact，未选则交给浏览器默认。 */
export function micConstraints(extra = {}) {
  const deviceId = getPreferredMicId();
  return deviceId ? { ...extra, deviceId: { exact: deviceId } } : { ...extra };
}

/**
 * 获取麦克风流。设备被拔掉时清掉失效偏好并回退系统默认，避免整场面试打不开麦克风。
 */
export async function getMicStream(extra = {}) {
  if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia) {
    throw new Error("当前浏览器不支持麦克风采集");
  }
  const base = { echoCancellation: true, noiseSuppression: true, autoGainControl: true, ...extra };
  const deviceId = getPreferredMicId();
  if (!deviceId) {
    return navigator.mediaDevices.getUserMedia({ audio: base });
  }
  try {
    return await navigator.mediaDevices.getUserMedia({
      audio: { ...base, deviceId: { exact: deviceId } },
    });
  } catch (error) {
    if (!error || error.name !== "OverconstrainedError") throw error;
    setPreferredMicId("");
    return navigator.mediaDevices.getUserMedia({ audio: base });
  }
}

/** 枚举可用设备；输出设备不支持切换时给出标记，供界面降级提示。 */
export async function listAudioDevices() {
  const result = { inputs: [], outputs: [], outputSelectable: supportsOutputSelection() };
  if (!navigator.mediaDevices || !navigator.mediaDevices.enumerateDevices) return result;
  try {
    const devices = await navigator.mediaDevices.enumerateDevices();
    // 未授权时浏览器会返回空 deviceId，先不展示，避免出现多个无法区分的选项。
    result.inputs = devices.filter((item) => item.kind === "audioinput" && item.deviceId);
    result.outputs = devices.filter((item) => item.kind === "audiooutput" && item.deviceId);
    // 未授权时浏览器返回的 deviceId 全是空串，列表会被过滤成空数组。
    // 这时不能判定“设备已拔除”，否则会误清用户已保存的偏好；只有拿到真实设备列表才清理失效项。
    const micId = getPreferredMicId();
    const speakerId = getPreferredSpeakerId();
    if (result.inputs.length && micId && !result.inputs.some((item) => item.deviceId === micId)) {
      setPreferredMicId("");
    }
    if (
      result.outputs.length &&
      speakerId &&
      !result.outputs.some((item) => item.deviceId === speakerId)
    ) {
      setPreferredSpeakerId("");
    }
    return result;
  } catch (_error) {
    return result;
  }
}

/** 把已保存的扬声器应用到 audio 元素；不支持时静默回退系统默认。 */
export async function applyPreferredSpeaker(mediaElement) {
  const deviceId = getPreferredSpeakerId();
  if (!deviceId || !mediaElement || typeof mediaElement.setSinkId !== "function") return false;
  try {
    await mediaElement.setSinkId(deviceId);
    return true;
  } catch (_error) {
    return false;
  }
}

/** AudioContext 同样支持输出设备切换，用于准备页测试音。 */
export async function applyPreferredSpeakerToContext(audioContext) {
  const deviceId = getPreferredSpeakerId();
  if (!deviceId || !audioContext || typeof audioContext.setSinkId !== "function") return false;
  try {
    await audioContext.setSinkId(deviceId);
    return true;
  } catch (_error) {
    return false;
  }
}
