/**
 * 页面级交互辅助：提示条、按钮互斥、旧回包丢弃。
 *
 * 原生版里每个页面各写一套 setNotice / setBusy / 「请求序号」守卫，
 * 框架版收敛到这里，避免历史页「旧回包把新列表盖回去」这类缺陷复发。
 */
import { onBeforeUnmount, reactive, ref } from "vue";

export function useNotice() {
  const notice = reactive({ tone: "error", message: "" });

  function show(message, tone = "error") {
    notice.tone = tone;
    notice.message = message || "";
  }

  function clear() {
    notice.message = "";
  }

  /** 从异常对象取后端返回的业务文案（http.js 里 Error.message 已是中文提示）。 */
  function showError(error, fallback = "操作失败，请稍后重试") {
    show((error && error.message) || fallback, "error");
  }

  return { notice, show, clear, showError };
}

/** 慢动作互斥：同一动作在飞时忽略后续点击。 */
export function useBusyFlag() {
  const busy = ref(false);

  async function run(action) {
    if (busy.value) {
      return null;
    }
    busy.value = true;
    try {
      return await action();
    } finally {
      busy.value = false;
    }
  }

  return { busy, run };
}

/**
 * 只接受最后一次请求的回包：并发翻页 / 快速切换筛选时，先发的慢响应不能覆盖后发的。
 * 返回的 wrapper 会透传参数并返回最终结果（被丢弃的响应返回 undefined）。
 */
export function useLatestOnly() {
  let token = 0;

  function guard(asyncFn) {
    const current = ++token;
    return Promise.resolve(asyncFn())
      .then((result) => (current === token ? result : undefined))
      .catch((error) => {
        if (current === token) {
          throw error;
        }
        return undefined;
      });
  }

  function invalidate() {
    token += 1;
  }

  return { guard, invalidate, get token() { return token; } };
}

/** 组件卸载后禁止继续写状态的守卫（定时器、异步回调）。 */
export function useAlive() {
  let alive = true;
  onBeforeUnmount(() => {
    alive = false;
  });
  return { isAlive: () => alive };
}
