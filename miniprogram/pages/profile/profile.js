const config = require('../../utils/config');
const format = require('../../utils/format');
const request = require('../../utils/request');

Page({
  data: {
    loading: true,
    nickname: '',
    username: '',
    phoneText: '未绑定',
    guest: false,
    avatar: 'AI',
    version: config.version
  },

  onShow: function () {
    this.loadUser();
  },

  loadUser: function () {
    const app = getApp();
    app
      .ensureAuth()
      .then(
        function (user) {
          if (!user) {
            wx.reLaunch({ url: '/pages/login/login' });
            return;
          }
          this.applyUser(user);
          request
            .get('/api/auth/me', { silent: true })
            .then(
              function (res) {
                if (res && res.user) {
                  app.globalData.user = res.user;
                  wx.setStorageSync(config.userKey, res.user);
                  this.applyUser(res.user);
                }
              }.bind(this)
            )
            .catch(function () {
              // 保持本地缓存展示，401 已由统一逻辑处理。
            });
        }.bind(this),
        function () {
          this.setData({ loading: false });
        }.bind(this)
      );
  },

  applyUser: function (user) {
    const name = user.nickname || user.username || '未命名用户';
    this.setData({
      loading: false,
      nickname: name,
      username: user.username || '—',
      phoneText: format.maskPhone(user.phone),
      guest: !!user.is_guest,
      avatar: name.slice(0, 1).toUpperCase()
    });
  },

  goTraining: function (event) {
    const tab = (event && event.currentTarget && event.currentTarget.dataset.tab) || 'weekly';
    wx.navigateTo({ url: '/pages/training/training?tab=' + tab });
  },

  logout: function () {
    wx.showModal({
      title: '退出登录',
      content: '退出后需要重新登录才能查看面试记录。',
      confirmText: '退出',
      confirmColor: '#c0392b',
      success: function (res) {
        if (!res.confirm) {
          return;
        }
        request
          .post('/api/auth/logout', {}, { skipAuthRedirect: true, silent: true })
          .catch(function () {
            return null;
          })
          .then(function () {
            request.clearAuth();
            wx.reLaunch({ url: '/pages/login/login' });
          });
      }
    });
  }
});
