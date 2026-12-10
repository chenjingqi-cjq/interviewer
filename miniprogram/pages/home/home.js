const request = require('../../utils/request');
const format = require('../../utils/format');

function toViewItem(item) {
  const hasScore = item.total_score !== null && item.total_score !== undefined;
  const level = format.scoreLevel(item.total_score);
  let statusClass = 'tag-muted';
  if (item.status === 'finished') {
    statusClass = 'tag-pass';
  } else if (item.status === 'ongoing') {
    statusClass = 'tag-warn';
  }
  return {
    id: item.id,
    job_title: item.job_title || '未命名岗位',
    status: item.status,
    statusText: format.statusLabel(item.status),
    statusClass: statusClass,
    hasScore: hasScore,
    scoreText: hasScore ? String(item.total_score) : '—',
    levelText: hasScore ? level.label : '',
    levelTone: level.tone,
    timeText: format.formatDate(item.created_at)
  };
}

Page({
  data: {
    greeting: '',
    avatar: 'AI',
    isGuest: false,
    stats: { finished: 0, resumes: 0, pending: 0 },
    recent: [],
    loading: true,
    loadError: ''
  },

  onShow: function () {
    this.load();
  },

  onPullDownRefresh: function () {
    this.load(true);
  },

  load: function (fromPullDown) {
    if (this.loading) {
      if (fromPullDown) {
        wx.stopPullDownRefresh();
      }
      return Promise.resolve();
    }
    this.loading = true;

    const app = getApp();
    return app
      .ensureAuth()
      .then(
        function (user) {
          if (!user) {
            wx.reLaunch({ url: '/pages/login/login' });
            return null;
          }
          const name = format.displayName(user);
          this.setData({
            greeting: format.greeting() + '，' + name,
            avatar: name.slice(0, 1).toUpperCase(),
            isGuest: !!user.is_guest,
            loadError: ''
          });
          return Promise.all([
            request.get('/api/interviews?status=finished&page=1&page_size=1').catch(function () {
              return null;
            }),
            request.get('/api/resumes').catch(function () {
              return null;
            }),
            request.get('/api/training').catch(function () {
              return null;
            }),
            request.get('/api/interviews?page=1&page_size=3').catch(function () {
              return null;
            })
          ]);
        }.bind(this)
      )
      .then(
        function (results) {
          if (!results) {
            return;
          }
          const finishedRes = results[0];
          const resumesRes = results[1];
          const trainingRes = results[2];
          const recentRes = results[3];
          const recent = ((recentRes && recentRes.items) || []).map(toViewItem);

          this.setData({
            stats: {
              finished: (finishedRes && finishedRes.total) || 0,
              resumes: (resumesRes && resumesRes.items ? resumesRes.items.length : 0),
              pending: (trainingRes && trainingRes.pending) || 0
            },
            recent: recent,
            loading: false
          });
        }.bind(this)
      )
      .catch(
        function () {
          this.setData({ loading: false, loadError: '加载失败，请下拉刷新重试' });
        }.bind(this)
      )
      .then(function () {
        this.loading = false;
        if (fromPullDown) {
          wx.stopPullDownRefresh();
        }
      }.bind(this));
  },

  openInterview: function (event) {
    const id = event.currentTarget.dataset.id;
    const status = event.currentTarget.dataset.status;
    if (!id) {
      return;
    }
    if (status === 'finished') {
      wx.navigateTo({ url: '/pages/report/report?id=' + id });
      return;
    }
    if (status === 'ongoing') {
      wx.navigateTo({ url: '/pages/interview/interview?id=' + id });
      return;
    }
    wx.showToast({ title: '该面试已过期', icon: 'none' });
  },

  startInterview: function () {
    wx.navigateTo({ url: '/pages/interview/interview' });
  },

  goGrowth: function () {
    wx.navigateTo({ url: '/pages/growth/growth' });
  },

  goTraining: function (event) {
    const tab = (event && event.currentTarget && event.currentTarget.dataset.tab) || 'weekly';
    wx.navigateTo({ url: '/pages/training/training?tab=' + tab });
  },

  goInterviews: function () {
    wx.navigateTo({ url: '/pages/interviews/interviews' });
  },

  goProfile: function () {
    wx.navigateTo({ url: '/pages/profile/profile' });
  }
});
