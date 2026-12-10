const config = require('./utils/config');
const request = require('./utils/request');

App({
  globalData: {
    user: null,
    token: ''
  },

  onLaunch: function () {
    const cachedToken = wx.getStorageSync(config.tokenKey) || '';
    const cachedUser = wx.getStorageSync(config.userKey) || null;
    this.globalData.token = cachedToken;
    this.globalData.user = cachedUser;
    this.authReady = cachedToken ? this.restoreSession() : Promise.resolve(null);
  },

  restoreSession: function () {
    const app = this;
    if (!app.globalData.token) {
      return Promise.resolve(null);
    }
    return request
      .get('/api/auth/me', { skipAuthRedirect: true, silent: true })
      .then(function (res) {
        const user = (res && res.user) || null;
        app.globalData.user = user;
        app.globalData.token = wx.getStorageSync(config.tokenKey) || app.globalData.token;
        if (user) {
          wx.setStorageSync(config.userKey, user);
        }
        return user;
      })
      .catch(function (error) {
        // 仅认证失效时清态；弱网/5xx 不应把用户静默登出。
        if (error && (error.status === 401 || error.code === 'UNAUTHORIZED')) {
          request.clearAuth();
        }
        return null;
      });
  },

  ensureAuth: function () {
    if (!this.globalData.token) {
      return Promise.resolve(null);
    }
    if (this.authReady) {
      return this.authReady;
    }
    this.authReady = this.restoreSession();
    return this.authReady;
  }
});
