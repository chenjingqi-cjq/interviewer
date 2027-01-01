/**
 * 路由：沿用原生版的 hash 形态（#/home、#/report/12、#/legal/terms），
 * 老链接与分享出去的地址在框架版里继续可用。
 */
import { createRouter, createWebHashHistory } from "vue-router";
import { useAuthStore } from "@/stores/auth.js";
import { track } from "@/utils/track.js";

const routes = [
  { path: "/", redirect: "/home" },
  { path: "/home", name: "home", component: () => import("@/views/HomeView.vue"), meta: { nav: "home", candidate: true, title: "首页" } },
  { path: "/start", name: "start", component: () => import("@/views/StartView.vue"), meta: { nav: "", public: true, candidate: true, title: "开始排练" } },
  { path: "/login", name: "login", component: () => import("@/views/LoginView.vue"), meta: { nav: "", public: true, candidate: true } },
  { path: "/jobs", name: "jobs", component: () => import("@/views/JobsView.vue"), meta: { nav: "jobs", public: true, candidate: true } },
  { path: "/jobs/:id", name: "jobDetail", component: () => import("@/views/JobsView.vue"), meta: { nav: "jobs", candidate: true } },
  { path: "/diagnosis/:id?", name: "diagnosis", component: () => import("@/views/DiagnosisView.vue"), meta: { nav: "new" } },
  { path: "/notifications", name: "notifications", component: () => import("@/views/NotificationsView.vue"), meta: { nav: "" } },
  { path: "/profile", name: "profile", component: () => import("@/views/ProfileView.vue"), meta: { nav: "profile" } },
  { path: "/upload", name: "upload", component: () => import("@/views/UploadView.vue"), meta: { nav: "new" } },
  { path: "/screening/:id?", name: "screening", component: () => import("@/views/ScreeningView.vue"), meta: { nav: "new" } },
  { path: "/prepare/:id?", name: "prepare", component: () => import("@/views/PrepareView.vue"), meta: { nav: "new" } },
  { path: "/interview/:id?", name: "interview", component: () => import("@/views/InterviewView.vue"), meta: { nav: "new", candidate: true, examMode: true } },
  { path: "/voice-lab", name: "voiceLab", component: () => import("@/views/VoiceLabView.vue"), meta: { nav: "", candidate: true, title: "实时语音预览" } },
  { path: "/report/sample", name: "reportSample", component: () => import("@/views/ReportView.vue"), meta: { nav: "", public: true, sample: true, candidate: true, title: "示例报告" } },
  { path: "/report/:id?", name: "report", component: () => import("@/views/ReportView.vue"), meta: { nav: "new", candidate: true } },
  { path: "/coverage", name: "coverage", component: () => import("@/views/CoverageView.vue"), meta: { nav: "", public: true } },
  { path: "/catalog/:id?", name: "catalog", component: () => import("@/views/CatalogView.vue"), meta: { nav: "", public: true, title: "岗位题目样例" } },
  { path: "/feedback-wall", name: "feedbackWall", component: () => import("@/views/FeedbackWallView.vue"), meta: { nav: "", public: true } },
  { path: "/changelog", name: "changelog", component: () => import("@/views/ChangelogView.vue"), meta: { nav: "", public: true } },
  { path: "/share/:token?", name: "share", component: () => import("@/views/ShareView.vue"), meta: { nav: "", public: true } },
  { path: "/legal/:kind?", name: "legal", component: () => import("@/views/LegalView.vue"), meta: { nav: "", public: true } },
  { path: "/batches", name: "batches", component: () => import("@/views/BatchesView.vue"), meta: { nav: "batch" } },
  { path: "/batches/:id", name: "batchDetail", component: () => import("@/views/BatchesView.vue"), meta: { nav: "batch" } },
  { path: "/history", name: "history", component: () => import("@/views/HistoryView.vue"), meta: { nav: "history" } },
  { path: "/growth", name: "growth", component: () => import("@/views/GrowthView.vue"), meta: { nav: "", candidate: true, title: "成长" } },
  { path: "/skills", name: "skills", component: () => import("@/views/SkillsView.vue"), meta: { nav: "", candidate: true, title: "技能画像" } },
  { path: "/wrong-book", name: "wrongBook", component: () => import("@/views/WrongBookView.vue"), meta: { nav: "wrong" } },
  { path: "/weekly", name: "weekly", component: () => import("@/views/WeeklyReportView.vue"), meta: { nav: "weekly" } },
  { path: "/classes", name: "classes", component: () => import("@/views/ClassesView.vue"), meta: { nav: "", candidate: true, title: "班级" } },
  { path: "/admin/login", name: "adminLogin", component: () => import("@/views/AdminLoginView.vue"), meta: { nav: "", public: true, title: "后台登录" } },
  { path: "/admin/:tab?", name: "admin", component: () => import("@/views/AdminView.vue"), meta: { nav: "admin", admin: true } },
  { path: "/:pathMatch(.*)*", name: "notFound", component: () => import("@/views/NotFoundView.vue"), meta: { nav: "", public: true } },
];

export const router = createRouter({
  history: createWebHashHistory(),
  routes,
  scrollBehavior: (to, from, saved) => saved || { top: 0 },
});

// 任意接口返回 401 时，http 层会广播该事件；必须在内存里同步清空登录态，
// 否则守卫仍认为已登录，会把用户从登录页弹回业务页。
if (typeof window !== "undefined") {
  window.addEventListener("auth-unauthorized", () => {
    useAuthStore().clearLocalSession();
  });
}

// ---------------------------------------------------------------------------
// 代码分割失败兜底
//
// 重新构建后旧的文件名会被删掉；如果浏览器里还开着上一次的页面，点菜单时
// 动态 import 会 404，路由组件永远挂载不上，表现为白屏或只有外壳。
// 这里统一捕获这类错误，自动刷新一次拿新的 index.html；10 秒内只重载一次，
// 避免文件真的缺失时无限刷新。
// ---------------------------------------------------------------------------
const CHUNK_RELOAD_KEY = "teae:chunk-reload-at";
const CHUNK_RELOAD_WINDOW = 10000;

function isChunkLoadError(error) {
  const text = String((error && (error.message || error.reason)) || error || "");
  return /Failed to fetch dynamically imported module|Importing a module script failed|dynamically imported module|Loading chunk .* failed|ChunkLoadError/i.test(
    text,
  );
}

function recoverFromChunkError() {
  if (typeof window === "undefined") return false;
  let last = 0;
  try {
    last = Number(sessionStorage.getItem(CHUNK_RELOAD_KEY) || 0);
  } catch (_error) {
    last = 0;
  }
  // 刚重载过还没修好，说明不是版本错位，交给页面正常报错，避免刷新循环。
  if (Date.now() - last < CHUNK_RELOAD_WINDOW) return false;
  try {
    sessionStorage.setItem(CHUNK_RELOAD_KEY, String(Date.now()));
  } catch (_error) {
    // 隐私模式下写不进去也继续重载一次
  }
  window.location.reload();
  return true;
}

if (typeof window !== "undefined") {
  // Vite 对动态 import 失败会派发该事件；preventDefault 后由我们接管恢复。
  window.addEventListener("vite:preloadError", (event) => {
    if (recoverFromChunkError()) event.preventDefault();
  });
  // 兜底：老浏览器或非 Vite 路径抛出的 chunk 错误。
  window.addEventListener("error", (event) => {
    if (isChunkLoadError(event.error || event.message)) {
      if (recoverFromChunkError()) event.preventDefault();
    }
  });
  window.addEventListener("unhandledrejection", (event) => {
    if (isChunkLoadError(event.reason)) {
      if (recoverFromChunkError()) event.preventDefault();
    }
  });
}

// 路由级懒加载组件失败时导航会被中断，这里同样尝试恢复。
router.onError((error) => {
  if (isChunkLoadError(error)) recoverFromChunkError();
});

router.beforeEach(async (to) => {
  const auth = useAuthStore();

  // 后台独立登录页：已登录管理员直接进看板，其他账号允许停留（提交时再校验权限）。
  if (to.name === "adminLogin") {
    if (auth.isLoggedIn && !auth.user) {
      await auth.refreshMe().catch(() => {});
    }
    if (auth.user && auth.user.role === "admin") {
      return { path: "/admin" };
    }
    return true;
  }

  // 后台路由只认管理员：未登录先去后台自己的登录页，不再复用用户登录页。
  if (to.meta.admin) {
    if (!auth.isLoggedIn) {
      return { path: "/admin/login", query: { next: to.fullPath } };
    }
    if (!auth.user) {
      await auth.refreshMe().catch(() => {});
    }
    if (!auth.user || auth.user.role !== "admin") {
      // 当前是普通用户会话时，去后台登录页换管理员账号，不要送回用户端。
      return { path: "/admin/login", query: { next: to.fullPath } };
    }
    return true;
  }

  // 游客也能进入登录页：报告页「保存这场排练」需要带 next 回到当前报告再 claim。
  if (to.name === "login" && auth.isLoggedIn && !auth.isGuest) {
    return { path: "/home" };
  }
  if (!to.meta.public && !auth.isLoggedIn) {
    // 首页允许未登录浏览（便于一键进入示例报告），其余受保护页仍跳登录。
    if (to.name !== "home") {
      return { path: "/login", query: { next: to.fullPath } };
    }
  }
  // 登录后进入业务页前先确认协议同意状态；未同意时由 AppShell 渲染 legal gate，
  // 与原生版一致（不跳走，避免用户以为被登出）。管理员在用户端浏览时不走该门禁。
  if (auth.isLoggedIn && !to.meta.public && auth.user?.role !== "admin") {
    await auth.ensureLegalAccepted();
  }
  return true;
});

// 页面访问埋点：示例报告页属于「已脱敏只读样例」，不参与 page_view 统计。
router.afterEach((to) => {
  if (!to.meta.sample) track("page_view", { page: to.path });
});

export default router;
