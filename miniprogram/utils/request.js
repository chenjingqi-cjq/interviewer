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
      timeout: 15000,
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
      fail: function () {
        if (!opts.silent) {
          wx.showToast({ title: '网络异常，请检查后端服务', icon: 'none' });
        }
        const networkError = new Error('网络异常，请检查网络或后端服务');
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

module.exports = {
  request: request,
  get: get,
  post: post,
  getToken: getToken,
  clearAuth: clearAuth
};
