/**
 * 全局界面状态：无障碍显示偏好、消息未读数、录像保留期。
 *
 * 显示偏好：字号通过 --ui-zoom 整层缩放，#app 统一套用；对比度沿用
 * body.a11y-contrast，大屏模式沿用 html.display-large，主题写入 data-theme。
 */
import { defineStore } from "pinia";
import { getUnreadCount, listPublicDicts } from "@/api/index.js";
import { pruneRecordings } from "@/utils/recordings.js";
import { readJson, writeJson } from "@/utils/storage.js";

export const DISPLAY_STORAGE_KEY = "ai-interviewer:display-prefs";
export const ONBOARDING_STORAGE_KEY = "ai-interviewer:onboarding-done";
export const INTERVIEW_PRESET_KEY = "ai-interviewer:interview-preset";

// 录像保留期取自后台留存策略的 video_days，默认值只是拿不到配置时的兜底。
export const DEFAULT_VIDEO_RETENTION_DAYS = 30;

const DEFAULT_DISPLAY = {
  fontScale: "normal",
  contrast: false,
  subtitles: true,
  mode: "standard",
  theme: "auto",
};

// 字号偏好用整层 zoom 实现：样式里大量 px 字号也能等比放大，观感才明显。
const FONT_ZOOM = { normal: 1, large: 1.1, xlarge: 1.22 };

function normalize(parsed) {
  const value = parsed || {};
  return {
    fontScale: ["normal", "large", "xlarge"].includes(value.fontScale)
      ? value.fontScale
      : "normal",
    contrast: Boolean(value.contrast),
    subtitles: value.subtitles === undefined ? true : Boolean(value.subtitles),
    mode: value.mode === "large" ? "large" : "standard",
    theme: ["auto", "light", "dark"].includes(value.theme) ? value.theme : "auto",
  };
}

// auto 固定解析为暖纸浅色（Ink & Signal），用户仍可显式选择深色
function resolveTheme(pref) {
  return pref === "dark" ? "dark" : "light";
}

export function applyDisplayPrefs(prefs) {
  const value = { ...DEFAULT_DISPLAY, ...prefs };
  document.documentElement.style.setProperty(
    "--ui-zoom",
    String(FONT_ZOOM[value.fontScale] || 1),
  );
  document.body.classList.toggle("a11y-contrast", Boolean(value.contrast));
  document.documentElement.classList.toggle("display-large", value.mode === "large");
  document.documentElement.dataset.theme = resolveTheme(value.theme);
  return value;
}

export const useUiStore = defineStore("ui", {
  state: () => ({
    display: normalize(readJson(localStorage, DISPLAY_STORAGE_KEY, null)),
    unreadCount: 0,
    videoRetentionDays: DEFAULT_VIDEO_RETENTION_DAYS,
    onboardingDone: (() => {
      try {
        return localStorage.getItem(ONBOARDING_STORAGE_KEY) === "1";
      } catch (_error) {
        return true;
      }
    })(),
  }),

  getters: {
    videoRetentionLabel: (state) => `${state.videoRetentionDays} 天`,
    canFullscreen: () => Boolean(document.documentElement.requestFullscreen),
  },

  actions: {
    saveDisplay(patch) {
      this.display = applyDisplayPrefs({ ...this.display, ...patch });
      writeJson(localStorage, DISPLAY_STORAGE_KEY, this.display);
      return this.display;
    },

    initDisplay() {
      applyDisplayPrefs(this.display);
    },

    dismissOnboarding() {
      this.onboardingDone = true;
      try {
        localStorage.setItem(ONBOARDING_STORAGE_KEY, "1");
      } catch (_error) {
        // 忽略存储失败
      }
    },

    toggleFullscreen() {
      if (!this.canFullscreen) {
        return;
      }
      if (document.fullscreenElement) {
        document.exitFullscreen().catch(() => {});
      } else {
        document.documentElement.requestFullscreen().catch(() => {});
      }
    },

    async refreshUnreadCount(loggedIn) {
      if (!loggedIn) {
        this.unreadCount = 0;
        return 0;
      }
      try {
        const data = await getUnreadCount();
        this.unreadCount = Number(data && data.unread_count) || 0;
      } catch (_error) {
        this.unreadCount = 0;
      }
      return this.unreadCount;
    },

    // 本地录像保留期跟随后台留存策略里的 video_days（服务端 retention 任务用的同一个值），
    // 管理员改了配置，本地副本也按同一周期清理；页面文案统一读 videoRetentionLabel。
    async syncRecordingsRetention() {
      let maxAgeDays = this.videoRetentionDays;
      try {
        const items = await listPublicDicts("retention");
        const item = (items || []).find((dict) => dict && dict.key === "video_days");
        const days = Number(item && item.value);
        if (Number.isFinite(days) && days > 0) {
          maxAgeDays = Math.floor(days);
        }
      } catch (_error) {
        // 字典不可用（后端未启动 / 老库没有该配置）时按默认保留期清理，不打扰用户。
      }
      this.videoRetentionDays = maxAgeDays;
      pruneRecordings(maxAgeDays).catch(() => {});
    },
  },
});
