const request = require('../../utils/request');
const format = require('../../utils/format');

const TABS = [
  { key: 'weekly', name: '本周' },
  { key: 'plan', name: '训练计划' },
  { key: 'wrong', name: '错题本' }
];

function taskView(task) {
  return {
    id: task.id,
    knowledge_point: task.knowledge_point,
    day_index: task.day_index,
    task_text: task.task_text,
    done: Number(task.status) === 2,
    due: !!task.is_due
  };
}

Page({
  data: {
    tab: 'weekly',
    tabs: TABS,
    loading: true,
    error: '',
    weekly: null,
    dimensions: [],
    weakSkills: [],
    plan: null,
    groups: [],
    today: [],
    wrongStats: {},
    wrongItems: [],
    completingId: 0
  },

  onLoad: function (options) {
    const tab = (options && options.tab) || '';
    if (TABS.some(function (item) { return item.key === tab; })) {
      this.setData({ tab: tab });
    }
  },

  onShow: function () {
    this.loadAll();
  },

  onPullDownRefresh: function () {
    this.loadAll(true);
  },

  switchTab: function (event) {
    this.setData({ tab: event.currentTarget.dataset.key });
  },

  loadAll: function (fromPullDown) {
    const that = this;
    that.setData({ loading: true, error: '' });
    return Promise.all([
      request.get('/api/weekly-report').catch(function (error) {
        return { __error: error };
      }),
      request.get('/api/training').catch(function (error) {
        return { __error: error };
      }),
      request.get('/api/wrong-questions?status=due&page_size=20').catch(function (error) {
        return { __error: error };
      })
    ])
      .then(function (results) {
        const weekly = results[0];
        const plan = results[1];
        const wrong = results[2];
        if (weekly.__error && plan.__error && wrong.__error) {
          that.setData({ loading: false, error: '网络较弱，加载失败。请检查网络后重试。' });
          return;
        }
        const weeklyData = weekly.__error ? null : weekly;
        const planData = plan.__error ? null : plan;
        const wrongData = wrong.__error ? null : wrong;

        const dimensions = ((weeklyData && weeklyData.dimensions) || []).map(function (item) {
          const delta = item.delta;
          return {
            key: item.key,
            label: item.label,
            current: item.current == null ? '—' : item.current,
            deltaText: delta == null ? '—' : delta > 0 ? '+' + delta : String(delta),
            deltaTone: delta == null ? '' : delta > 0 ? 'up' : delta < 0 ? 'down' : ''
          };
        });

        const groups = ((planData && planData.items) || []).map(function (group) {
          return {
            knowledge_point: group.knowledge_point,
            days: (group.days || []).map(taskView)
          };
        });

        const wrongItems = ((wrongData && wrongData.items) || []).map(function (item) {
          return {
            id: item.id,
            question_text: item.question_text,
            category: item.category || '综合能力',
            last_score: item.last_score == null ? '—' : item.last_score,
            wrong_count: item.wrong_count || 1,
            dueText: item.review_due_at ? format.formatDate(item.review_due_at) : '待复习'
          };
        });

        that.setData({
          loading: false,
          error: '',
          weekly: weeklyData,
          dimensions: dimensions,
          weakSkills: (weeklyData && weeklyData.weak_skills) || [],
          plan: planData,
          groups: groups,
          today: ((planData && planData.today) || []).map(taskView),
          wrongStats: (wrongData && wrongData.stats) || {},
          wrongItems: wrongItems
        });
      })
      .catch(function () {
        that.setData({ loading: false, error: '网络较弱，加载失败。请检查网络后重试。' });
      })
      .then(function () {
        if (fromPullDown) {
          wx.stopPullDownRefresh();
        }
      });
  },

  retry: function () {
    this.loadAll();
  },

  completeTask: function (event) {
    if (this.data.completingId) {
      return;
    }
    const id = event.currentTarget.dataset.id;
    if (!id) {
      return;
    }
    const that = this;
    that.setData({ completingId: id });
    request
      .post('/api/training/' + id + '/done')
      .then(function () {
        wx.showToast({ title: '已打卡', icon: 'success' });
        return that.loadAll();
      })
      .catch(function (error) {
        wx.showToast({ title: (error && error.message) || '打卡失败', icon: 'none' });
      })
      .then(function () {
        that.setData({ completingId: 0 });
      });
  },

  markMastered: function (event) {
    const id = event.currentTarget.dataset.id;
    if (!id) {
      return;
    }
    const that = this;
    request
      .request({
        url: '/api/wrong-questions/' + id,
        method: 'PATCH',
        data: { status: 'mastered' }
      })
      .then(function () {
        wx.showToast({ title: '已标记掌握', icon: 'success' });
        return that.loadAll();
      })
      .catch(function (error) {
        wx.showToast({ title: (error && error.message) || '操作失败', icon: 'none' });
      });
  },

  openReport: function (event) {
    const id = event.currentTarget.dataset.id;
    if (id) {
      wx.navigateTo({ url: '/pages/report/report?id=' + id });
    }
  },

  goHome: function () {
    wx.reLaunch({ url: '/pages/home/home' });
  }
});
