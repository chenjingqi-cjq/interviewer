const request = require('../../utils/request');
const tts = require('../../utils/tts');

const QUICK_JOBS = ['后端开发工程师', '产品经理'];

function quickResumeText(jobTitle) {
  if (jobTitle === '产品经理') {
    return [
      '姓名：极速体验用户',
      '求职意向：' + jobTitle,
      '技能：需求分析与用户调研，能从访谈中提炼真实痛点',
      '技能：熟练撰写 PRD 与流程图，推动设计、研发按期交付',
      '项目：主导某工具类产品 0-1 上线，活跃用户 3 个月增长 40%',
      '技能：数据驱动迭代，能看懂埋点与漏斗并定位流失环节'
    ].join('\n');
  }
  return [
    '姓名：极速体验用户',
    '求职意向：' + jobTitle,
    '技能：熟练使用 Java 与 Spring Boot，具备微服务拆分与接口设计经验',
    '技能：熟悉 MySQL 索引优化与 Redis 缓存，能定位慢查询瓶颈',
    '项目：负责订单系统重构，接口平均响应从 320ms 降到 90ms',
    '技能：了解消息队列与分布式一致性，能处理高并发场景'
  ].join('\n');
}

function newClientToken() {
  return 'mini-quick-' + Date.now() + '-' + Math.random().toString(36).slice(2, 10);
}

Page({
  data: {
    phase: 'setup',
    jobs: QUICK_JOBS,
    jobIndex: 0,
    job: QUICK_JOBS[0],
    loading: false,
    error: '',
    jobTitle: '',
    question: '',
    questionIndex: 1,
    total: 5,
    recording: false,
    recognizing: false,
    submitting: false,
    ttsReady: false,
    asrReady: false,
    textMode: false,
    answerText: '',
    feedback: null,
    analysisOpen: false
  },

  onLoad: function (options) {
    this.interviewId = options && options.id ? Number(options.id) : null;
    this.spokenIndex = null;
    this.recorder = null;
    this.initRecorder();
    this.prepareCapabilities();
    if (this.interviewId) {
      this.setData({ phase: 'loading' });
      this.loadInterview();
    }
  },

  onUnload: function () {
    this.unloaded = true;
    tts.stop();
    this.cancelRecording();
  },

  prepareCapabilities: function () {
    const that = this;
    Promise.all([
      tts.loadStatus().catch(function () {
        return { configured: false };
      }),
      request.get('/api/asr/status').catch(function () {
        return { configured: false };
      })
    ]).then(function (results) {
      that.setData({
        ttsReady: Boolean(results[0] && results[0].configured),
        asrReady: Boolean(results[1] && results[1].configured)
      });
    });
  },

  initRecorder: function () {
    const that = this;
    if (!wx.getRecorderManager) {
      return;
    }
    this.recorder = wx.getRecorderManager();
    this.recorder.onStop(function (res) {
      that.handleRecordStop(res);
    });
    this.recorder.onError(function () {
      that.setData({ recording: false });
      wx.showToast({ title: '录音失败，请改用文字', icon: 'none' });
      that.setData({ textMode: true });
    });
  },

  onJobSelect: function (event) {
    const index = Number(event.currentTarget.dataset.index) || 0;
    this.setData({ jobIndex: index, job: this.data.jobs[index] });
  },

  startQuick: function () {
    if (this.data.loading) return;
    const that = this;
    const app = getApp();
    app.ensureAuth().then(function (user) {
      if (!user) {
        wx.reLaunch({ url: '/pages/login/login' });
        return;
      }
      that.setData({ loading: true, error: '' });
      that.writeQuickResume(that.data.job)
        .then(function (filePath) {
          return request.upload('/api/resumes', filePath, {
            job_title: that.data.job,
            jd_text: ''
          });
        })
        .then(function (resume) {
          if (!resume || !resume.id) {
            throw new Error('示例简历创建失败');
          }
          return request.post('/api/interviews', {
            resume_id: resume.id,
            job_title: that.data.job,
            jd_text: '',
            mode: 'quick',
            difficulty: 'adaptive',
            question_count: 5,
            duration_minutes: 10,
            client_token: newClientToken(),
            settings: {
              voice: 'female_warm',
              rate: 1,
              subtitles: true,
              dynamic_followup: false,
              video_recording: false,
              strict_timing: false,
              speech_input: true,
              prep_seconds: 15,
              answer_seconds: 120,
              followup_seconds: 60
            },
            confirm_notice: true
          });
        })
        .then(function (created) {
          if (!created || !created.interview_id) {
            throw new Error('面试创建失败');
          }
          that.interviewId = created.interview_id;
          that.setData({ loading: false, phase: 'loading' });
          that.loadInterview();
        })
        .catch(function (error) {
          that.setData({
            loading: false,
            error: (error && error.message) || '启动失败，请稍后重试'
          });
        });
    });
  },

  writeQuickResume: function (job) {
    return new Promise(function (resolve, reject) {
      const filePath = wx.env.USER_DATA_PATH + '/quick-start-' + Date.now() + '.txt';
      wx.getFileSystemManager().writeFile({
        filePath: filePath,
        data: quickResumeText(job),
        encoding: 'utf8',
        success: function () {
          resolve(filePath);
        },
        fail: function () {
          reject(new Error('本地示例简历写入失败'));
        }
      });
    });
  },

  loadInterview: function () {
    const that = this;
    request
      .get('/api/interviews/' + this.interviewId)
      .then(function (data) {
        if (!data) {
          throw new Error('面试不存在');
        }
        if (data.status === 'finished') {
          wx.redirectTo({ url: '/pages/report/report?id=' + that.interviewId });
          return;
        }
        if (data.status === 'expired') {
          that.setData({ phase: 'error', error: '面试已过期，请重新开始。' });
          return;
        }
        const question = data.current_question || null;
        that.setData({
          phase: 'ready',
          jobTitle: data.job_title || '模拟面试',
          question: question ? question.text : '',
          questionIndex: question ? question.idx : Number(data.answered_count || 0) + 1,
          total: Number(data.question_total) || 5,
          submitting: false,
          feedback: null,
          analysisOpen: false
        });
        if (!question) {
          that.setData({ phase: 'done' });
          return;
        }
        if (that.spokenIndex !== question.idx && that.data.ttsReady) {
          that.spokenIndex = question.idx;
          tts.speak(question.text, {
            voice: 'female_warm',
            rate: 1
          });
        }
      })
      .catch(function (error) {
        that.setData({
          phase: 'error',
          error: (error && error.message) || '面试加载失败'
        });
      });
  },

  replay: function () {
    if (!this.data.question) return;
    if (this.data.recording) {
      this.stopRecording();
    }
    tts.stop();
    tts.speak(this.data.question, { voice: 'female_warm', rate: 1 });
  },

  toggleRecord: function () {
    if (this.data.submitting || this.data.recognizing) return;
    if (this.data.recording) {
      this.stopRecording();
      return;
    }
    if (!this.data.asrReady) {
      this.setData({ textMode: true });
      wx.showToast({ title: '语音识别未配置，请用文字作答', icon: 'none' });
      return;
    }
    if (!this.recorder) {
      this.setData({ textMode: true });
      wx.showToast({ title: '当前设备不支持录音', icon: 'none' });
      return;
    }
    tts.stop();
    this.setData({ recording: true, feedback: null, analysisOpen: false });
    this.recorder.start({
      duration: 120000,
      format: 'wav',
      sampleRate: 16000,
      numberOfChannels: 1,
      encodeBitRate: 48000
    });
  },

  stopRecording: function () {
    if (!this.recorder || !this.data.recording) return;
    this.setData({ recording: false, recognizing: true });
    this.recorder.stop();
  },

  cancelRecording: function () {
    if (this.recorder && this.data.recording) {
      try {
        this.recorder.stop();
      } catch (error) {
        // 忽略停止异常
      }
    }
    this.setData({ recording: false, recognizing: false });
  },

  handleRecordStop: function (res) {
    const that = this;
    // 离开页面时 cancelRecording 会触发 stop，这里不能再把放弃的录音提交为答案。
    if (this.unloaded) return;
    if (!res || !res.tempFilePath) {
      this.setData({ recognizing: false });
      return;
    }
    request
      .upload('/api/asr/transcribe', res.tempFilePath, {}, { name: 'file', timeout: 120000 })
      .then(function (data) {
        if (that.unloaded) return;
        const text = String((data && data.text) || '').trim();
        if (!text) {
          throw new Error('没有识别到内容，请再说一次');
        }
        that.setData({ answerText: text, recognizing: false });
        that.submitAnswer(text);
      })
      .catch(function (error) {
        that.setData({ recognizing: false, textMode: true });
        wx.showToast({
          title: (error && error.message) || '识别失败，请用文字作答',
          icon: 'none'
        });
      });
  },

  toggleTextMode: function () {
    this.cancelRecording();
    tts.stop();
    this.setData({ textMode: !this.data.textMode });
  },

  onAnswerInput: function (event) {
    this.setData({ answerText: event.detail.value });
  },

  submitText: function () {
    const text = String(this.data.answerText || '').trim();
    if (!text) {
      wx.showToast({ title: '请先输入回答', icon: 'none' });
      return;
    }
    this.submitAnswer(text);
  },

  submitAnswer: function (text) {
    if (this.data.submitting) return;
    const that = this;
    this.setData({ submitting: true });
    request
      // 服务端评分可能调用 LLM（最长 30s），客户端超时必须高于服务端。
      .post('/api/interviews/' + this.interviewId + '/answers', { answer: text }, { timeout: 60000 })
      .then(function (result) {
        const feedback = result && result.score !== undefined
          ? {
              score: result.score,
              strengths: Array.isArray(result.strengths) ? result.strengths : [],
              improvements: Array.isArray(result.improvements) ? result.improvements : []
            }
          : null;
        that.setData({
          feedback: feedback,
          analysisOpen: false,
          answerText: '',
          textMode: false,
          submitting: false
        });
        that.loadInterview();
      })
      .catch(function (error) {
        that.setData({ submitting: false });
        wx.showToast({
          title: (error && error.message) || '提交失败，请重试',
          icon: 'none'
        });
      });
  },

  toggleAnalysis: function () {
    this.setData({ analysisOpen: !this.data.analysisOpen });
  },

  finishInterview: function () {
    const that = this;
    wx.showModal({
      title: '结束面试',
      content: '确认结束并生成报告？未作答的题目将按未作答计分。',
      success: function (res) {
        if (!res.confirm) return;
        that.setData({ submitting: true });
        request
          .post('/api/interviews/' + that.interviewId + '/finish', {})
          .then(function () {
            wx.redirectTo({ url: '/pages/report/report?id=' + that.interviewId });
          })
          .catch(function (error) {
            that.setData({ submitting: false });
            wx.showToast({
              title: (error && error.message) || '生成报告失败',
              icon: 'none'
            });
          });
      }
    });
  }
});
