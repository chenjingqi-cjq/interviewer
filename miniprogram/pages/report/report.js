const format = require('../../utils/format');
const request = require('../../utils/request');
const tts = require('../../utils/tts');

const DIM_NAMES = {
  professional: '专业能力',
  logic: '逻辑思维',
  expression: '表达沟通',
  job_match: '岗位匹配',
  adaptability: '应变追问',
  professionalism: '职业素养'
};

const DIM_ORDER = ['professional', 'logic', 'expression', 'job_match', 'adaptability', 'professionalism'];

function toneTag(tone) {
  if (tone === 'excellent') {
    return 'tag-pass';
  }
  if (tone === 'good') {
    return 'tag-primary';
  }
  if (tone === 'pass') {
    return 'tag-warn';
  }
  return 'tag-danger';
}

function verdictTag(code) {
  if (code === 'strong_hire' || code === 'hire') {
    return 'tag-pass';
  }
  if (code === 'hold') {
    return 'tag-warn';
  }
  if (code === 'no_hire') {
    return 'tag-danger';
  }
  return 'tag-muted';
}

function toText(value) {
  if (value === null || value === undefined) {
    return '';
  }
  if (typeof value === 'string') {
    return value;
  }
  if (typeof value === 'object') {
    return value.text || value.content || value.name || '';
  }
  return String(value);
}

function toTextList(list) {
  return (list || []).map(toText).filter(function (item) {
    return item;
  });
}

Page({
  data: {
    loading: true,
    error: '',
    report: null,
    jobTitle: '',
    metaText: '',
    scoreText: '—',
    levelLabel: '待评分',
    levelTone: 'weak',
    levelClass: 'tag-danger',
    verdictText: '',
    verdictClass: 'tag-muted',
    dims: [],
    strengths: [],
    weaknesses: [],
    suggestions: [],
    knowledgePoints: [],
    questions: [],
    openQuestion: -1,
    ttsConfigured: false,
    speaking: false
  },

  onLoad: function (options) {
    const id = options && options.id;
    if (!id) {
      this.setData({ loading: false, error: '缺少面试编号，无法查看报告' });
      return;
    }
    this.interviewId = id;
    this.load();
    tts.loadStatus().then(
      function (status) {
        if (this.unloaded) return;
        this.setData({ ttsConfigured: Boolean(status && status.configured) });
      }.bind(this)
    );
  },

  onUnload: function () {
    this.unloaded = true;
    if (this.reportTimer) {
      clearTimeout(this.reportTimer);
      this.reportTimer = null;
    }
    tts.stop();
  },

  load: function () {
    this.setData({ loading: true, error: '' });
    const id = this.interviewId;

    const detailTask = request.get('/api/interviews/' + id).catch(function () {
      return null;
    });
    const reportTask = request.get('/api/interviews/' + id + '/report').then(
      function (data) {
        return { ok: true, data: data || {} };
      },
      function (error) {
        return { ok: false, error: error };
      }
    );

    Promise.all([detailTask, reportTask])
      .then(
        function (results) {
          if (this.unloaded) return;
          const reportResult = results[1];
          if (!reportResult.ok) {
            // 刚结束面试时报告仍在异步生成，短暂轮询几次再提示失败。
            if (reportResult.error && reportResult.error.status === 404) {
              const retry = (this.reportRetry || 0) + 1;
              if (retry <= 6) {
                this.reportRetry = retry;
                this.setData({ loading: true, error: '' });
                this.reportTimer = setTimeout(function () {
                  this.reportTimer = null;
                  if (!this.unloaded) this.load();
                }.bind(this), 2500);
                return;
              }
            }
            this.setData({
              loading: false,
              error: (reportResult.error && reportResult.error.message) || '报告加载失败'
            });
            return;
          }
          this.reportRetry = 0;
          this.applyReport(results[0], reportResult.data);
        }.bind(this)
      )
      .catch(
        function () {
          this.setData({ loading: false, error: '报告加载失败，请稍后重试' });
        }.bind(this)
      );
  },

  applyReport: function (detail, report) {
    const total = report.total_score;
    const hasScore = total !== null && total !== undefined;
    const level = format.scoreLevel(total);
    const verdictText =
      report.hire_verdict || report.verdict_label
        ? format.verdictLabel(report.hire_verdict, report.verdict_label)
        : '';

    const scores = report.dimension_scores || {};
    const labels = report.dimension_labels || {};
    const keys = DIM_ORDER.filter(function (key) {
      return scores[key] !== undefined;
    }).concat(
      Object.keys(scores).filter(function (key) {
        return DIM_ORDER.indexOf(key) === -1;
      })
    );
    const dims = keys.map(function (key) {
      const value = Number(scores[key]);
      const safeValue = isFinite(value) ? value : 0;
      const dimLevel = format.scoreLevel(safeValue);
      return {
        key: key,
        label: labels[key] || DIM_NAMES[key] || key,
        scoreText: String(Math.round(safeValue)),
        pct: Math.max(0, Math.min(100, Math.round(safeValue))),
        tone: dimLevel.tone
      };
    });

    const knowledgePoints = (report.knowledge_points || []).map(function (point) {
      const value = Number(point.score);
      const safeValue = isFinite(value) ? value : 0;
      const pointLevel = format.scoreLevel(safeValue);
      return {
        name: point.name || point.knowledge_point || '综合能力',
        scoreText: String(Math.round(safeValue)),
        levelText: point.level || pointLevel.label,
        pct: Math.max(0, Math.min(100, Math.round(safeValue))),
        tone: pointLevel.tone
      };
    });

    const rawQuestions = (detail && detail.questions) || report.questions || [];
    const questions = rawQuestions.map(function (question) {
      const rawScore =
        question.answer_score !== undefined ? question.answer_score : question.score;
      const hasQuestionScore =
        !question.skipped && rawScore !== null && rawScore !== undefined;
      const questionLevel = format.scoreLevel(rawScore);
      const feedback = question.feedback || {};
      return {
        idx: question.idx,
        text: question.text || '（题目内容缺失）',
        scoreText: question.skipped ? '已跳过' : hasQuestionScore ? String(rawScore) + ' 分' : '未评分',
        scoreClass: hasQuestionScore ? toneTag(questionLevel.tone) : 'tag-muted',
        answerText: String(question.answer_text || '').trim(),
        strengths: toTextList(feedback.strengths),
        improvements: toTextList(feedback.improvements)
      };
    });

    const answered =
      report.answered_count !== undefined ? report.answered_count : detail && detail.answered_count;
    const questionTotal =
      report.question_total !== undefined ? report.question_total : detail && detail.question_total;
    const metaParts = [];
    const mode = report.mode_label || (detail && detail.mode_label);
    if (mode) {
      metaParts.push(mode);
    }
    metaParts.push(format.formatDate(report.created_at || (detail && detail.created_at)));
    if (answered !== null && answered !== undefined && questionTotal) {
      metaParts.push('已答 ' + answered + '/' + questionTotal + ' 题');
    }

    this.setData({
      loading: false,
      report: report,
      jobTitle: (detail && detail.job_title) || report.job_title || '面试报告',
      metaText: metaParts.join(' · '),
      scoreText: hasScore ? String(total) : '—',
      levelLabel:
        typeof report.level === 'string' && report.level ? report.level : level.label,
      levelTone: level.tone,
      levelClass: hasScore ? toneTag(level.tone) : 'tag-muted',
      verdictText: verdictText,
      verdictClass: verdictTag(report.hire_verdict),
      dims: dims,
      strengths: toTextList(report.strengths),
      weaknesses: toTextList(report.weaknesses),
      suggestions: toTextList(report.suggestions),
      knowledgePoints: knowledgePoints,
      questions: questions
    });

    wx.setNavigationBarTitle({ title: '面试报告' });
  },

  buildSummaryText: function () {
    const parts = [];
    if (this.data.jobTitle) {
      parts.push('岗位：' + this.data.jobTitle);
    }
    if (this.data.scoreText && this.data.scoreText !== '—') {
      parts.push('综合得分 ' + this.data.scoreText + ' 分');
    }
    const dims = (this.data.dims || [])
      .slice(0, 3)
      .map(function (item) {
        return item.label + ' ' + item.scoreText + ' 分';
      })
      .join('，');
    if (dims) {
      parts.push('主要维度：' + dims);
    }
    const suggestions = (this.data.suggestions || []).slice(0, 2).join('；');
    if (suggestions) {
      parts.push('改进建议：' + suggestions);
    }
    return parts.join('。') + (parts.length ? '。' : '');
  },

  onSpeakSummary: function () {
    if (this.data.speaking) {
      tts.stop();
      this.setData({ speaking: false });
      return;
    }
    const text = this.buildSummaryText();
    if (!text) return;
    this.setData({ speaking: true });
    tts
      .speak(text, {
        onEnded: function () {
          this.setData({ speaking: false });
        }.bind(this)
      })
      .then(
        function (started) {
          if (!started) {
            this.setData({ speaking: false });
            wx.showToast({ title: '语音播报不可用', icon: 'none' });
          }
        }.bind(this)
      );
  },

  toggleQuestion: function (event) {
    const index = Number(event.currentTarget.dataset.index);
    this.setData({ openQuestion: this.data.openQuestion === index ? -1 : index });
  },

  goBack: function () {
    const pages = getCurrentPages();
    if (pages.length > 1) {
      wx.navigateBack();
      return;
    }
    wx.reLaunch({ url: '/pages/home/home' });
  }
});
