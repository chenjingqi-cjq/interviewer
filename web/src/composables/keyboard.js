/**
 * 软键盘避让
 *
 * 移动端键盘弹起时，布局视口（layout viewport）不会变，只有 visualViewport 变矮。
 * 这里把「视口被键盘遮住的高度」写成全局 CSS 变量 --kb-inset，并给 body 挂 .kb-open，
 * 由样式层决定哪些贴底元素让位（底部 Tab 收起、作答控制条上浮）。
 *
 * 只做视觉补偿：不拦截焦点、不阻止默认滚动，也不改动任何表单逻辑。
 */
let started = false;
let frame = 0;

function measure() {
  const vv = window.visualViewport;
  if (!vv) return 0;
  // offsetTop 兼容 iOS 在键盘弹起后整体上推可视区的情况
  const covered = window.innerHeight - (vv.height + vv.offsetTop);
  return covered > 60 ? Math.round(covered) : 0;
}

function apply() {
  const root = document.documentElement;
  const inset = measure();
  root.style.setProperty("--kb-inset", `${inset}px`);
  document.body.classList.toggle("kb-open", inset > 0);
}

function schedule() {
  if (frame) cancelAnimationFrame(frame);
  frame = requestAnimationFrame(apply);
}

export function initKeyboardInset() {
  if (started || typeof window === "undefined") return () => {};
  const vv = window.visualViewport;
  if (!vv) return () => {};
  started = true;

  vv.addEventListener("resize", schedule);
  vv.addEventListener("scroll", schedule);
  window.addEventListener("orientationchange", schedule);

  // 键盘弹起后，把刚聚焦的输入框滚到可视区中部，避免被控制条或键盘压住。
  const onFocusIn = (event) => {
    const el = event.target;
    if (!el || !el.tagName) return;
    if (!/^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName)) return;
    window.setTimeout(() => {
      try {
        el.scrollIntoView({ block: "center", behavior: "smooth" });
      } catch (_error) {
        el.scrollIntoView();
      }
    }, 160);
  };
  document.addEventListener("focusin", onFocusIn);

  apply();

  return () => {
    vv.removeEventListener("resize", schedule);
    vv.removeEventListener("scroll", schedule);
    window.removeEventListener("orientationchange", schedule);
    document.removeEventListener("focusin", onFocusIn);
    started = false;
  };
}
