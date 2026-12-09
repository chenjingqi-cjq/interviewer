const request = require('../../utils/request');
const format = require('../../utils/format');

const LEVELS = [
  { code: 'L1', name: '起步', min: 0 },
  { code: 'L2', name: '基础', min: 60 },
  { code: 'L3', name: '进阶', min: 70 },
  { code: 'L4', name: '熟练', min: 80 },
  { code: 'L5', name: '精通', min: 90 }
];

Page({
  data: {
    loading: true,
    error: '',
    jobTitles: [],
    jobs: [],
    jobIndex: 0,
    selectedJob: '',
    growth: null,
    level: null,
    levels: [],
    summary: null,
    dimensions: [],
    weakPoints: [],
    nextFocus: [],
    timeline: []
  },

  onLoad: function () {
    this.loadJobTitles();
  },

  onPullDownRefresh: function () {
    this.loadGrowth(this.data.selectedJob, true);
  },

  loadJobTitles: function () {
    const that = this;
    request
      .get('/api/interviews/job-titles')
      .then(function (data) {
        const items = (data && data.items) || [];
        const jobs = items
          .map(function (item) {
            return String(item.job_title || '').trim();
          })
          .filter(function (item) {
            return item;
          });
        const selectedJob = jobs[0] || '';
        that.setData({
          jobs: jobs,
          jobTitles: jobs.map(function (item) {
            return item;
          }),
          selectedJob: selectedJob
        });
        that.loadGrowth(selectedJob);
      })
      .catch(function () {
        that.setData({ loading: false, error: '岗位列表加载失败' });
      });
  },

  onJobChange: function (event) {
    const index = Number(event.detail.value) || 0;
    const job = this.data.jobs[index] || '';
    this.setData({ jobIndex: index, selectedJob: job });
    this.loadGrowth(job);
  },

  loadGrowth: function (job, fromPullDown) {
    const that = this;
    const suffix = job ? '&job_title=' + encodeURIComponent(job) : '';
    this.setData({ loading: true, error: '' });
    request
      .get('/api/interviews/insights/growth?limit=10' + suffix)
      .then(function (data) {
        const level = data && data.growth_level ? data.growth_level : null;
        const currentIndex = level
          ? LEVELS.findIndex(function (item) {
              return item.code === level.code;
            })
          : 0;
        const levels = LEVELS.map(function (item, index) {
          return {
            code: item.code,
            name: item.name,
            min: item.min,
            done: index < currentIndex,
            current: index === currentIndex
          };
        });
        const timeline = ((data && data.timeline) || []).map(function (item) {
          return {
            id: item.interview_id,
            date: format.formatDate(item.created_at),
            score: item.total_score,
            delta: item.delta
          };
        });
        that.setData({
          loading: false,
          growth: data,
          level: level,
          levels: levels,
          summary: (data && data.summary) || null,
          dimensions: (data && data.dimensions) || [],
          weakPoints: (data && data.weak_points) || [],
          nextFocus: (data && data.next_focus) || [],
          timeline: timeline
        });
      })
      .catch(function (error) {
        that.setData({
          loading: false,
          error: (error && error.message) || '成长数据加载失败'
        });
      })
      .then(function () {
        if (fromPullDown) {
          wx.stopPullDownRefresh();
        }
      });
  },

  openReport: function (event) {
    const id = event.currentTarget.dataset.id;
    if (id) {
      wx.navigateTo({ url: '/pages/report/report?id=' + id });
    }
  }
});
