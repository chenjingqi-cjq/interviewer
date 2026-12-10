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

router.beforeEach(async (to) => {
  const auth = useAuthStore();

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
  // 与原生版一致（不跳走，避免用户以为被登出）。
  if (auth.isLoggedIn && !to.meta.public) {
    await auth.ensureLegalAccepted();
  }
  // 运营后台只允许管理员进入，其他账号（含运营/审计等角色）直接回首页。
  if (to.meta.admin && auth.isLoggedIn) {
    if (!auth.user) {
      await auth.refreshMe().catch(() => {});
    }
    if (!auth.user || auth.user.role !== "admin") {
      return { path: "/home" };
    }
  }
  // 管理员只保留运营后台：求职者页面与公开页一律回后台。
  if (auth.user && auth.user.role === "admin" && to.name !== "admin" && to.name !== "login") {
    return { path: "/admin" };
  }
  return true;
});

// 页面访问埋点：示例报告页属于「已脱敏只读样例」，不参与 page_view 统计。
router.afterEach((to) => {
  if (!to.meta.sample) track("page_view", { page: to.path });
});

export default router;
