const config = require('../../utils/config');
const request = require('../../utils/request');

Page({
  data: {
    username: '',
    password: '',
    loading: false,
    guestLoading: false,
    wechatLoading: false,
    checking: true,
    agreed: false,
    errorMessage: ''
  },

  onLoad: function () {
    const app = getApp();
    app.ensureAuth().then(
      function (user) {
        if (user) {
          wx.reLaunch({ url: '/pages/home/home' });
          return;
        }
        this.setData({ checking: false });
      }.bind(this),
      function () {
        this.setData({ checking: false });
      }.bind(this)
    );
  },

  onUsernameInput: function (event) {
    this.setData({ username: event.detail.value, errorMessage: '' });
  },

  onPasswordInput: function (event) {
    this.setData({ password: event.detail.value, errorMessage: '' });
  },

  toggleAgree: function () {
    this.setData({ agreed: !this.data.agreed, errorMessage: '' });
  },

  showLegal: function () {
    wx.showModal({
      title: '用户协议与隐私政策',
      content:
        '我们仅收集完成模拟面试所必需的账号、简历、作答与评分数据；' +
        '语音作答时会采集麦克风音频并上传服务端转写，转写结果用于评分，音频按留存策略处理；' +
        '上述数据保存在部署本产品的服务器数据库中。AI 评分仅用于练习参考，不构成真实录用结论；' +
        '你可随时导出或删除数据、申请注销账号。完整条款请在产品网页端“法律与合规”页面查看。',
      showCancel: false,
      confirmText: '我知道了'
    });
  },

  requireAgree: function () {
    if (this.data.agreed) {
      return true;
    }
    this.setData({ errorMessage: '请先阅读并勾选同意《用户协议》与《隐私政策》' });
    return false;
  },

  handleLogin: function (event) {
    const values = (event.detail && event.detail.value) || {};
    const username = String(values.username || this.data.username || '').trim();
    const password = String(values.password || this.data.password || '');

    if (!username) {
      this.setData({ errorMessage: '请输入用户名' });
      return;
    }
    if (!password) {
      this.setData({ errorMessage: '请输入密码' });
      return;
    }
    if (!this.requireAgree()) {
      return;
    }
    this.submit(
      '/api/auth/login',
      { username: username, password: password, agree_terms: true },
      'login'
    );
  },

  handleGuest: function () {
    if (!this.requireAgree()) {
      return;
    }
    this.submit('/api/auth/guest', { agree_terms: true }, 'guest');
  },

  handleWechatLogin: function () {
    if (this.data.loading || this.data.guestLoading || this.data.wechatLoading) {
      return;
    }
    if (!this.requireAgree()) {
      return;
    }
    const that = this;
    this.setData({ wechatLoading: true, errorMessage: '' });

    wx.login({
      success: function (res) {
        const code = (res && res.code) || '';
        if (!code) {
          that.setData({
            wechatLoading: false,
            errorMessage: '微信登录不可用，请用账号密码'
          });
          return;
        }
        request
          .post(
            '/api/auth/wechat',
            { code: code },
            { auth: false, skipAuthRedirect: true, silent: true }
          )
          .then(
            function (result) {
              that.persistSession(result);
            },
            function () {
              that.setData({
                wechatLoading: false,
                errorMessage: '微信登录不可用，请用账号密码'
              });
            }
          );
      },
      fail: function () {
        that.setData({
          wechatLoading: false,
          errorMessage: '微信登录不可用，请用账号密码'
        });
      }
    });
  },

  submit: function (url, payload, mode) {
    if (this.data.loading || this.data.guestLoading || this.data.wechatLoading) {
      return;
    }
    this.setData({
      loading: mode === 'login',
      guestLoading: mode === 'guest',
      errorMessage: ''
    });

    request
      .post(url, payload, { auth: false, skipAuthRedirect: true, silent: true })
      .then(
        function (res) {
          this.persistSession(res);
        }.bind(this),
        function (error) {
          this.setData({
            loading: false,
            guestLoading: false,
            wechatLoading: false,
            errorMessage: (error && error.message) || '登录失败，请稍后重试'
          });
        }.bind(this)
      );
  },

  persistSession: function (res) {
    if (!res || !res.token || !res.user) {
      this.setData({
        loading: false,
        guestLoading: false,
        wechatLoading: false,
        errorMessage: '登录响应异常，请稍后重试'
      });
      return;
    }

    wx.setStorageSync(config.tokenKey, res.token);
    wx.setStorageSync(config.userKey, res.user);

    const app = getApp();
    app.globalData.token = res.token;
    app.globalData.user = res.user;
    app.authReady = Promise.resolve(res.user);

    const goHome = function () {
      wx.reLaunch({ url: '/pages/home/home' });
    };

    // 微信登录不经过登录表单，需在这里补记协议同意，否则业务接口会被服务端拦截。
    if (res.legal && res.legal.accepted === false) {
      request
        .post(
          '/api/auth/legal/accept',
          { agree: true, terms_version: res.legal.terms_version || '' },
          { silent: true }
        )
        .then(goHome, function () {
          this.setData({
            loading: false,
            guestLoading: false,
            wechatLoading: false,
            errorMessage: '协议确认失败，请重试'
          });
        }.bind(this));
      return;
    }

    goHome();
  }
});
