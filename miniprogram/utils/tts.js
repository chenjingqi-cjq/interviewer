/**
 * 小程序端服务端 TTS：微信没有 speechSynthesis，语音播报必须走 /api/tts/synthesize。
 * 音频按「文本 + 音色 + 语速」缓存到 USER_DATA_PATH，重复播报不再请求。
 */
const config = require('./config');
const { getToken } = require('./request');

let statusCache = null;
let audioCtx = null;
let currentKey = '';
const fileCache = {};
const MAX_CACHE_FILES = 40;

/** 本地缓存只保留最近 40 条，避免长期使用占满小程序文件空间。 */
function pruneCache() {
  const keys = Object.keys(fileCache);
  if (keys.length <= MAX_CACHE_FILES) return;
  const fs = wx.getFileSystemManager();
  keys.slice(0, keys.length - MAX_CACHE_FILES).forEach(function (key) {
    const filePath = fileCache[key];
    delete fileCache[key];
    try {
      fs.unlink({ filePath: filePath, fail: function () {} });
    } catch (error) {
      // 文件已不存在时忽略。
    }
  });
}

function authHeader() {
  const token = getToken();
  return token ? { Authorization: 'Bearer ' + token } : {};
}

function loadStatus(force) {
  if (statusCache && !force) {
    return Promise.resolve(statusCache);
  }
  return new Promise(function (resolve) {
    wx.request({
      url: String(config.baseUrl).replace(/\/+$/, '') + '/api/tts/voices',
      method: 'GET',
      header: authHeader(),
      timeout: 10000,
      success: function (res) {
        const body = res.data || {};
        statusCache = {
          provider: body.provider || 'none',
          configured: Boolean(body.configured),
          profiles: body.profiles || {},
          voices: body.voices || [],
          maxChars: Number(body.max_chars) || 300
        };
        resolve(statusCache);
      },
      fail: function () {
        statusCache = { provider: 'none', configured: false, profiles: {}, voices: [], maxChars: 300 };
        resolve(statusCache);
      }
    });
  });
}

function synthesize(text, voice, rate) {
  return new Promise(function (resolve, reject) {
    wx.request({
      url: String(config.baseUrl).replace(/\/+$/, '') + '/api/tts/synthesize',
      method: 'POST',
      header: Object.assign({ 'content-type': 'application/json' }, authHeader()),
      data: { text: text, voice: voice, rate: rate },
      responseType: 'arraybuffer',
      timeout: 20000,
      success: function (res) {
        if (res.statusCode >= 200 && res.statusCode < 300 && res.data && res.data.byteLength) {
          resolve(res.data);
          return;
        }
        reject(new Error('TTS 合成失败'));
      },
      fail: function () {
        reject(new Error('TTS 网络异常'));
      }
    });
  });
}

function writeTemp(key, arrayBuffer) {
  return new Promise(function (resolve, reject) {
    const filePath = wx.env.USER_DATA_PATH + '/tts_' + key + '.mp3';
    wx.getFileSystemManager().writeFile({
      filePath: filePath,
      data: arrayBuffer,
      success: function () {
        resolve(filePath);
      },
      fail: function () {
        reject(new Error('TTS 缓存失败'));
      }
    });
  });
}

function hashKey(value) {
  let hash = 0;
  for (let index = 0; index < value.length; index += 1) {
    hash = (hash * 31 + value.charCodeAt(index)) >>> 0;
  }
  return hash.toString(16);
}

function play(filePath, onEnded) {
  stop();
  audioCtx = wx.createInnerAudioContext();
  audioCtx.src = filePath;
  const finish = function () {
    audioCtx = null;
    currentKey = '';
    if (typeof onEnded === 'function') onEnded();
  };
  audioCtx.onEnded(finish);
  audioCtx.onError(finish);
  audioCtx.play();
}

function stop() {
  if (audioCtx) {
    try {
      audioCtx.stop();
      audioCtx.destroy();
    } catch (error) {
      // 忽略
    }
    audioCtx = null;
  }
  currentKey = '';
}

/**
 * 播报文本。返回 Promise<boolean>：true 表示已开始播放，false 表示未配置或失败。
 */
function speak(text, options) {
  const opts = options || {};
  const value = String(text || '').trim();
  if (!value) return Promise.resolve(false);
  return loadStatus().then(function (status) {
    if (!status.configured) return false;
    const profileKey = opts.voice || 'female_warm';
    const voice = status.profiles[profileKey] || profileKey;
    const rate = Number(opts.rate) || 1;
    const body = value.slice(0, status.maxChars || 300);
    const key = hashKey(profileKey + '|' + rate + '|' + body);
    if (fileCache[key]) {
      play(fileCache[key], opts.onEnded);
      currentKey = key;
      return true;
    }
    return synthesize(body, voice, rate)
      .then(function (arrayBuffer) {
        return writeTemp(key, arrayBuffer);
      })
      .then(function (filePath) {
        fileCache[key] = filePath;
        pruneCache();
        play(filePath, opts.onEnded);
        currentKey = key;
        return true;
      })
      .catch(function () {
        return false;
      });
  });
}

module.exports = {
  loadStatus: loadStatus,
  speak: speak,
  stop: stop
};
