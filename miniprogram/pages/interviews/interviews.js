const config = require('../../utils/config');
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
    modeLabel: item.mode_label || '',
    questionTotal: item.question_total || 0,
    hasScore: hasScore,
    scoreText: hasScore ? String(item.total_score) : '—',
    levelText: hasScore ? level.label : '',
    levelTone: level.tone,
    timeText: format.formatDate(item.created_at)
  };
}

Page({
  data: {
    items: [],
    page: 0,
    total: 0,
    loading: false,
    loaded: false,
    hasMore: true,
    error: ''
  },

  onLoad: function () {
    this.loadPage(1);
  },

  onShow: function () {
    if (this.data.loaded) {
      this.loadPage(1, true);
    }
  },

  onPullDownRefresh: function () {
    this.loadPage(1, true);
  },

  onReachBottom: function () {
    if (this.data.hasMore && !this.data.loading) {
      this.loadPage(this.data.page + 1);
    }
  },

  loadMore: function () {
    if (this.data.hasMore && !this.data.loading) {
      this.loadPage(this.data.page + 1);
    }
  },

  loadPage: function (page, refresh) {
    if (this.data.loading) {
      if (refresh) {
        wx.stopPullDownRefresh();
      }
      return Promise.resolve();
    }

    this.setData({ loading: true, error: '' });
    const pageSize = config.pageSize;

    return request
      .get('/api/interviews?page=' + page + '&page_size=' + pageSize)
      .then(
        function (res) {
          const fetched = (res.items || []).map(toViewItem);
          const items = page === 1 ? fetched : this.data.items.concat(fetched);
          const total = res.total === undefined ? items.length : res.total;
          this.setData({
            items: items,
            page: page,
            total: total,
            loading: false,
            loaded: true,
            hasMore: items.length < total
          });
        }.bind(this)
      )
      .catch(
        function (error) {
          this.setData({
            loading: false,
            loaded: true,
            error: (error && error.message) || '加载失败，请下拉刷新重试'
          });
        }.bind(this)
      )
      .then(function () {
        if (refresh) {
          wx.stopPullDownRefresh();
        }
      });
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
  }
});
