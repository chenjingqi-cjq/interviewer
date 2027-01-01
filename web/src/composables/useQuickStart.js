/**
 * 极速体验（5 题 / 约 5 分钟 / 可选文字或语音作答）的统一启动逻辑。
 *
 * 首页 Hero 与 /prepare?quick=1 共用同一份实现：未登录时先创建一次性游客会话，
 * 再用内置示例简历发起面试，不需要上传文件；选择语音作答时会调用浏览器语音识别。
 */
import { ref } from "vue";
import { createInterview, getMe, uploadResume } from "@/api/index.js";
import { isEnglish } from "@/i18n/index.js";
import { track } from "@/utils/track.js";
import { useAuthStore } from "@/stores/auth.js";

export const QUICK_JOBS = ["后端开发工程师", "产品经理"];

// 英文模式下用英文岗位名写入面试与报告，避免英文报告里出现中文岗位。
const EN_QUICK_JOB_TITLES = {
  后端开发工程师: "Backend Engineer",
  产品经理: "Product Manager",
};

/** 极速体验用的内置简历文本，按岗位给出足够撑起追问的关键词。 */
export function quickResumeText(jobTitle) {
  if (isEnglish()) {
    if (jobTitle === "产品经理") {
      return [
        "Name: Quick Trial User",
        "Target role: Product Manager",
        "Skill: Requirements analysis and user research; able to uncover real pain points from interviews",
        "Skill: Proficient in PRDs and flowcharts; drives design and engineering to deliver on schedule",
        "Project: Led a 0-to-1 launch of a tool product; active users grew 40% in 3 months",
        "Skill: Data-driven iteration; can read tracking data and funnels to locate drop-off",
      ].join("\n");
    }
    return [
      "Name: Quick Trial User",
      "Target role: Backend Engineer",
      "Skill: Proficient in Java and Spring Boot; experienced in microservice decomposition and API design",
      "Skill: Familiar with MySQL index optimization and Redis caching; can diagnose slow queries",
      "Project: Led an order-system refactor, cutting average API response time from 320ms to 90ms",
      "Skill: Understands message queues and distributed consistency; comfortable with high concurrency",
    ].join("\n");
  }
  if (jobTitle === "产品经理") {
    return [
      "姓名：极速体验用户",
      `求职意向：${jobTitle}`,
      "技能：需求分析与用户调研，能从访谈中提炼真实痛点",
      "技能：熟练撰写 PRD 与流程图，推动设计、研发按期交付",
      "项目：主导某工具类产品 0-1 上线，活跃用户 3 个月增长 40%",
      "技能：数据驱动迭代，能看懂埋点与漏斗并定位流失环节",
    ].join("\n");
  }
  return [
    "姓名：极速体验用户",
    `求职意向：${jobTitle}`,
    "技能：熟练使用 Java 与 Spring Boot，具备微服务拆分与接口设计经验",
    "技能：熟悉 MySQL 索引优化与 Redis 缓存，能定位慢查询瓶颈",
    "项目：负责订单系统重构，接口平均响应从 320ms 降到 90ms",
    "技能：了解消息队列与分布式一致性，能处理高并发场景",
  ].join("\n");
}

export function useQuickStart() {
  const auth = useAuthStore();
  const busy = ref(false);
  const error = ref("");
  // 游客体验次数用完：由页面据此展示注册引导，而不是抛出裸 409 文案。
  const needRegister = ref(false);

  function newClientToken() {
    if (globalThis.crypto && typeof globalThis.crypto.randomUUID === "function") {
      return `quick-${globalThis.crypto.randomUUID()}`;
    }
    return `quick-${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
  }

  /**
   * 发起一场极速面试。
   * @param {string} jobTitle 岗位名称
   * @param {{ source?: string, clientToken?: string, speechInput?: boolean }} options 埋点来源、幂等键与作答方式
   * @returns {Promise<object|null>} 成功返回创建结果，失败返回 null 并写入 error
   */
  async function startQuick(jobTitle, { source = "quick", clientToken = "", speechInput = false } = {}) {
    if (busy.value) return null;
    busy.value = true;
    error.value = "";
    needRegister.value = false;
    try {
      if (!auth.isLoggedIn) {
        // 走 store 的 loginAsGuest，才能同时写入游客令牌，登录后 claim 才不会丢记录。
        const guest = await auth.loginAsGuest({ agree_terms: true });
        if (!guest || !guest.token) throw new Error("游客会话创建失败，请稍后重试");
      }
      // 创建前读取游客用量，避免把裸 409 抛给用户。
      if (auth.isGuest) {
        try {
          const me = await getMe();
          const limit = Number(me && me.auth && me.auth.guest_limit) || 2;
          const used = Number(me && me.auth && me.auth.guest_used) || 0;
          if (limit > 0 && used >= limit) {
            needRegister.value = true;
            error.value = "游客体验次数已用完，注册后可继续练习并保留记录";
            return null;
          }
        } catch (_error) {
          // 用量读取失败时交给后端 409 兜底，不阻断启动。
        }
      }
      // 英文模式下产品语言已切到英文：面试语言、人设与音色一起切，避免中英混搭。
      const english = isEnglish();
      const interviewJobTitle = english ? EN_QUICK_JOB_TITLES[jobTitle] || jobTitle : jobTitle;
      const file = new File([quickResumeText(jobTitle)], "quick-start.txt", { type: "text/plain" });
      const form = new FormData();
      form.append("file", file);
      form.append("job_title", interviewJobTitle);
      form.append("jd_text", "");
      const resume = await uploadResume(form);
      const created = await createInterview({
        resume_id: resume.id,
        job_title: interviewJobTitle,
        jd_text: "",
        mode: "quick",
        difficulty: "adaptive",
        question_count: 5,
        duration_minutes: 10,
        language: english ? "en" : "zh",
        client_token: clientToken || newClientToken(),
        settings: {
          persona: english ? "global" : "warm_hr",
          voice: english ? "female_en" : "female_warm",
          rate: 1,
          language: english ? "en" : "zh",
          subtitles: true,
          dynamic_followup: true,
          video_recording: false,
          strict_timing: false,
          speech_input: Boolean(speechInput),
          prep_seconds: 15,
          answer_seconds: 120,
          followup_seconds: 60,
        },
        confirm_notice: true,
        // 先本地抽题建会话、立即进面试间；题面改写放到准备倒计时里由后台回填。
        defer_rewrite: true,
      });
      // 面试间是懒加载路由：创建成功就预取 chunk，跳转时不用再等模块下载。
      import("@/views/InterviewView.vue").catch(() => {});
      track("quick_start", { source });
      return created;
    } catch (err) {
      if (
        err &&
        ["GUEST_REGISTER_REQUIRED", "GUEST_LIMIT_REACHED", "GUEST_IP_LIMIT_REACHED"].includes(err.code)
      ) {
        needRegister.value = true;
        error.value = "游客体验次数已用完，注册后可继续练习并保留记录";
      } else {
        error.value = (err && err.message) || "启动失败，请稍后重试";
      }
      return null;
    } finally {
      busy.value = false;
    }
  }

  return { jobs: QUICK_JOBS, busy, error, needRegister, startQuick };
}
