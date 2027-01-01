/**
 * 登录态、协议同意门禁与游客记录认领。
 *
 * token/用户信息仍存 localStorage（key 与原生版一致），Pinia 只负责把
 * 它们变成响应式状态，供路由守卫与顶栏消费。
 */
import { defineStore } from "pinia";
import { localeState } from "@/i18n/index.js";
import {
  acceptLegal as acceptLegalRequest,
  claimGuest as claimGuestRequest,
  getMe,
  login as loginRequest,
  loginAsGuest as loginAsGuestRequest,
  logout as logoutRequest,
  register as registerRequest,
} from "@/api/index.js";
import {
  clearSession,
  getGuestToken,
  getToken,
  getUser,
  setGuestToken,
  setToken,
  setUser as persistUser,
} from "@/api/token.js";

const FALLBACK_LEGAL = { accepted: true, terms_version: "" };

export const useAuthStore = defineStore("auth", {
  state: () => ({
    token: getToken() || "",
    user: getUser(),
    // null 表示尚未从后端读取；登录/登出后重置，强制重新校验。
    legal: null,
    legalLoading: false,
  }),

  getters: {
    isLoggedIn: (state) => Boolean(state.token),
    // 英文模式不显示中文昵称/默认称呼；回退到 ASCII 用户名，头像首字母一起避免中文。
    displayName: (state) => {
      const raw = (state.user && (state.user.nickname || state.user.username)) || "用户";
      if (localeState.locale === "en" && /[\u4e00-\u9fff]/.test(raw)) {
        return (state.user && state.user.username) || "User";
      }
      return raw;
    },
    initial() {
      return Array.from(String(this.displayName))[0] || (localeState.locale === "en" ? "U" : "用");
    },
    isGuest: (state) => Boolean(state.user && state.user.is_guest),
    // 旧管理员与持有任意 RBAC 模块权限的角色都能进后台；接口再校验具体权限。
    hasAdminAccess: (state) =>
      Boolean(
        state.user &&
          (state.user.role === "admin" ||
            (Array.isArray(state.user.permissions) && state.user.permissions.length > 0)),
      ),
  },

  actions: {
    setSession(token, user) {
      this.token = token || "";
      this.user = user || null;
      setToken(this.token);
      // 游客会话同时记下游客令牌：登录正式账号后 claim 用它找回本场记录。
      if (this.token && user && user.is_guest) setGuestToken(this.token);
      persistUser(this.user);
      this.legal = null;
    },

    clearLocalSession() {
      // 退出登录同时清掉游客令牌：公用电脑上换账号时，不能把上一位游客的记录认领过来。
      clearSession();
      this.token = "";
      this.user = null;
      this.legal = null;
    },

    async login(payload) {
      const data = await loginRequest(payload);
      this.setSession(data && data.token, (data && data.user) || null);
      await this.claimGuestRecords();
      return data;
    },

    async register(payload) {
      const data = await registerRequest(payload);
      this.setSession(data && data.token, (data && data.user) || null);
      // 与登录路径一致：注册后认领当前浏览器游客令牌下的记录。
      await this.claimGuestRecords();
      return data;
    },

    async loginAsGuest(payload) {
      const data = await loginAsGuestRequest(payload);
      if (data && data.guest_token) {
        setGuestToken(data.guest_token);
      }
      this.setSession(data && data.token, (data && data.user) || null);
      return data;
    },

    async logout() {
      try {
        await logoutRequest();
      } catch (_error) {
        // 令牌已失效或网络异常时仍按本地登出处理。
      }
      this.clearLocalSession();
    },

    /** 拉取当前用户信息并刷新本地缓存。 */
    async refreshMe() {
      const data = await getMe();
      if (data && data.user) {
        this.user = data.user;
        persistUser(data.user);
      }
      if (data && data.legal) {
        this.legal = data.legal;
      }
      return data;
    },

    /**
     * 登录正式账号后，把此前游客令牌下的记录归入当前账号。
     * 仅当前有游客令牌且登录用户不是游客时调用，成功后清理游客令牌。
     */
    async claimGuestRecords() {
      const guestToken = getGuestToken();
      if (!guestToken || !this.token || !this.user || this.user.is_guest) {
        return null;
      }
      try {
        const data = await claimGuestRequest(guestToken);
        setGuestToken(null);
        return data ? data.claimed : null;
      } catch (_error) {
        // 认领失败保留游客令牌，下次登录时再试。
        return null;
      }
    },

    async ensureLegalAccepted() {
      if (this.legal === null) {
        this.legalLoading = true;
        try {
          const me = await getMe();
          this.legal = (me && me.legal) || FALLBACK_LEGAL;
        } catch (_error) {
          // 读取失败时不阻断页面，业务接口仍有服务端 403 兜底校验。
          this.legal = { ...FALLBACK_LEGAL };
        } finally {
          this.legalLoading = false;
        }
      }
      return Boolean(this.legal.accepted);
    },

    async acceptLegal(termsVersion) {
      const data = await acceptLegalRequest(termsVersion || "");
      this.legal = (data && data.legal) || { accepted: true };
      return this.legal;
    },

    resetLegal() {
      this.legal = null;
    },
  },
});
