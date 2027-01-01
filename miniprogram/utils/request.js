const config = require('./config');

function joinUrl(path) {
  const base = String(config.baseUrl || '').replace(/\/+$/, '');
  const suffix = path.charAt(0) === '/' ? path : '/' + path;
  return base + suffix;
}

function getToken() {
  try {
    return wx.getStorageSync(config.tokenKey) || '';
  } catch (error) {
    return '';
  }
}

function clearAuth() {
  try {
    wx.removeStorageSync(config.tokenKey);
    wx.removeStorageSync(config.userKey);
  } catch (error) {
    // 本地缓存不可用时忽略。
  }
  const app = getApp();
  if (app && app.globalData) {
    app.globalData.token = '';
    app.globalData.user = null;
  }
}

let redirecting = false;

function goLogin() {
  const pages = getCurrentPages();
  const current = pages.length ? pages[pages.length - 1].route : '';
  if (current === 'pages/login/login' || redirecting) {
    return;
  }
  redirecting = true;
  wx.reLaunch({
    url: '/pages/login/login',
    complete: function () {
      setTimeout(function () {
        redirecting = false;
      }, 500);
    }
  });
}

function errorOf(body) {
  const nested = body && body.error;
  return {
    code: (body && body.code) || (nested && nested.code) || '',
    message: (body && (body.message || body.detail)) || (nested && nested.message) || ''
  };
}

function request(options) {
  const opts = options || {};
  const method = (opts.method || 'GET').toUpperCase();
  const needAuth = opts.auth !== false;

  return new Promise(function (resolve, reject) {
    const header = { 'content-type': 'application/json' };
    const token = getToken();
    if (needAuth && token) {
      header.Authorization = 'Bearer ' + token;
    }

    wx.request({
      url: joinUrl(opts.url || ''),
      method: method,
      data: opts.data || {},
      header: header,
      timeout: opts.timeout || 15000,
      success: function (res) {
        const status = res.statusCode;
        const body = res.data;
        const info = errorOf(body);

        if (status === 401 && !opts.skipAuthRedirect) {
          clearAuth();
          goLogin();
          const authError = new Error('登录状态已失效，请重新登录');
          authError.code = 'UNAUTHORIZED';
          authError.status = 401;
          reject(authError);
          return;
        }

        if (status >= 200 && status < 300) {
          if (info.code === 'UNAUTHORIZED') {
            clearAuth();
            goLogin();
            const expiredError = new Error('登录状态已失效，请重新登录');
            expiredError.code = 'UNAUTHORIZED';
            expiredError.status = 401;
            reject(expiredError);
            return;
          }
          resolve(body || {});
          return;
        }

        const message =
          info.message ||
          (status === 404 ? '资源不存在' : status >= 500 ? '服务器内部错误' : '请求失败（' + status + '）');
        const failed = new Error(message);
        failed.code = info.code || 'HTTP_' + status;
        failed.status = status;
        reject(failed);
      },
      fail: function (err) {
        // 区分超时与断网：弱网下给出可执行的提示，而不是笼统的失败。
        const raw = (err && err.errMsg) || '';
        const message = /timeout/i.test(raw)
          ? '请求超时，网络较弱，请稍后重试'
          : '网络异常，请检查网络连接后重试';
        if (!opts.silent) {
          wx.showToast({ title: message, icon: 'none' });
        }
        const networkError = new Error(message);
        networkError.code = 'NETWORK_ERROR';
        reject(networkError);
      }
    });
  });
}

function get(url, options) {
  return request(Object.assign({}, options || {}, { url: url, method: 'GET' }));
}

function post(url, data, options) {
  return request(Object.assign({}, options || {}, { url: url, method: 'POST', data: data || {} }));
}

/** 上传本地文件（简历、答题录音）；返回后端 JSON。 */
function upload(url, filePath, formData, options) {
  const opts = options || {};
  return new Promise(function (resolve, reject) {
    const header = {};
    const token = getToken();
    if (token) {
      header.Authorization = 'Bearer ' + token;
    }
    wx.uploadFile({
      url: joinUrl(url),
      filePath: filePath,
      name: opts.name || 'file',
      formData: formData || {},
      header: header,
      timeout: opts.timeout || 30000,
      success: function (res) {
        let body = res.data;
        try {
          body = typeof body === 'string' ? JSON.parse(body || '{}') : body;
        } catch (error) {
          body = {};
        }
        const info = errorOf(body);
        if (res.statusCode === 401 || info.code === 'UNAUTHORIZED') {
          clearAuth();
          goLogin();
          const authError = new Error('登录状态已失效，请重新登录');
          authError.code = 'UNAUTHORIZED';
          authError.status = 401;
          reject(authError);
          return;
        }
        if (res.statusCode >= 200 && res.statusCode < 300) {
          resolve(body || {});
          return;
        }
        const failed = new Error(info.message || '上传失败（' + res.statusCode + '）');
        failed.code = info.code || 'HTTP_' + res.statusCode;
        failed.status = res.statusCode;
        reject(failed);
      },
      fail: function () {
        const networkError = new Error('上传失败，请检查网络');
        networkError.code = 'NETWORK_ERROR';
        reject(networkError);
      }
    });
  });
}

module.exports = {
  request: request,
  get: get,
  post: post,
  upload: upload,
  getToken: getToken,
  clearAuth: clearAuth
};
