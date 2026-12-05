/**
 * 授权弹窗的挂起状态：ensureConsents() 在页面里以 await 形式调用，
 * 组件负责渲染并把用户选择回填成 Promise 结果。
 *
 * resolve 函数放在模块作用域而不是 state 里，避免被响应式代理包裹。
 */
import { defineStore } from "pinia";

let pendingResolve = null;

export const useConsentModalStore = defineStore("consentModal", {
  state: () => ({
    visible: false,
    granted: null,
    // 用户在创建面试时主动选了「语音问答」，授权弹窗据此预勾选音视频采集。
    preferMedia: false,
  }),

  actions: {
    open(granted) {
      this.granted = granted || null;
      this.visible = true;
      return new Promise((resolve) => {
        pendingResolve = resolve;
      });
    },

    settle(result) {
      this.visible = false;
      this.preferMedia = false;
      const resolve = pendingResolve;
      pendingResolve = null;
      if (resolve) {
        resolve(Boolean(result));
      }
    },
  },
});
