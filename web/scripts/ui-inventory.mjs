/**
 * UI 元素基线采集脚本（V0）
 *
 * 用途：在改版前枚举每页可点元素并留存截图，改版后用同一脚本重新跑，
 * 对两次 JSON 做集合差，确保"按钮 / 链接 / 输入只增不减"。
 *
 * 用法（在 web 目录下）：
 *   $env:UI_INVENTORY_PASSWORD = "<本地测试账号密码>"
 *   node scripts/ui-inventory.mjs
 *   node scripts/ui-inventory.mjs --tag before
 *   node scripts/ui-inventory.mjs --tag after
 *
 * 依赖：playwright-core（devDependency），使用系统 Chrome，不下载浏览器。
 */
import fs from "node:fs";
import path from "node:path";
import { chromium } from "playwright-core";

const args = process.argv.slice(2);
const tag = (() => {
  const index = args.indexOf("--tag");
  return index >= 0 && args[index + 1] ? args[index + 1] : "baseline";
})();
const BASE = (() => {
  const index = args.indexOf("--base");
  return index >= 0 && args[index + 1] ? args[index + 1] : "http://127.0.0.1:8010";
})();
const CHROME = process.env.UI_CHROME_PATH || "";
if (!CHROME) {
  console.error("请先设置环境变量 UI_CHROME_PATH 后再运行 UI 基线采集脚本。");
  process.exit(1);
}
const UI_USERNAME = process.env.UI_INVENTORY_USER || "local";
const UI_PASSWORD = process.env.UI_INVENTORY_PASSWORD || "";
if (!UI_PASSWORD) {
  console.error("请先设置环境变量 UI_INVENTORY_PASSWORD 后再运行 UI 基线采集脚本。");
  process.exit(1);
}

const OUT = path.resolve(process.cwd(), "..", "docs", "ui-baseline");
const SHOT_DIR = path.join(OUT, "shots", tag);
fs.mkdirSync(SHOT_DIR, { recursive: true });

const VIEWPORTS = (() => {
  const index = args.indexOf("--widths");
  if (index >= 0 && args[index + 1]) {
    return args[index + 1].split(",").map((raw) => {
      const width = Number(raw.trim());
      const mobile = width <= 768;
      return { name: String(width), width, height: mobile ? 844 : 900, mobile };
    });
  }
  return [
    { name: "375", width: 375, height: 812, mobile: true },
    { name: "1440", width: 1440, height: 900, mobile: false },
  ];
})();

// 公共页（游客态）与登录态页分开采集，避免登录态把游客入口遮住。
const PUBLIC_ROUTES = [
  { path: "#/home", name: "home" },
  { path: "#/login", name: "login" },
  { path: "#/admin/login", name: "admin-login" },
  { path: "#/start", name: "start" },
  { path: "#/jobs", name: "jobs" },
  { path: "#/coverage", name: "coverage" },
  { path: "#/report/sample", name: "report-sample" },
];
const AUTH_ROUTES = [
  { path: "#/history", name: "history" },
  { path: "#/admin/dashboard", name: "admin-dashboard" },
  { path: "#/admin/ailogs", name: "admin-ailogs" },
];

const COLLECT = () => {
  // 先滚一遍，触发懒加载区块
  return new Promise((resolve) => {
    const step = Math.max(400, window.innerHeight * 0.8);
    let y = 0;
    const timer = setInterval(() => {
      y += step;
      window.scrollTo(0, y);
      if (y >= document.body.scrollHeight) {
        clearInterval(timer);
        window.scrollTo(0, 0);
        setTimeout(() => {
          const seen = new Set();
          const items = [];
          const nodes = document.querySelectorAll("button, a, input, select, textarea, [role='button'], [role='tab']");
          for (const el of nodes) {
            const cs = getComputedStyle(el);
            if (cs.display === "none" || cs.visibility === "hidden") continue;
            const rect = el.getBoundingClientRect();
            if (rect.width < 2 || rect.height < 2) continue;
            const tag = el.tagName.toLowerCase();
            const rawText =
              el.innerText ||
              el.value ||
              el.getAttribute("aria-label") ||
              el.getAttribute("placeholder") ||
              el.getAttribute("title") ||
              "";
            const text = String(rawText).replace(/\s+/g, " ").trim().slice(0, 60);
            const href = el.getAttribute("href") || "";
            const key = `${tag}|${text}|${href}`;
            if (seen.has(key)) continue;
            seen.add(key);
            items.push({
              tag,
              text,
              href,
              type: el.getAttribute("type") || "",
              role: el.getAttribute("role") || "",
              top: Math.round(rect.top + window.scrollY),
            });
          }
          // 横向溢出检测：整页 scrollWidth 超视口即为溢出，同时列出越界的元素
          const vw = window.innerWidth;
          const overflowX = Math.max(
            0,
            document.documentElement.scrollWidth - vw,
          );
          const offenders = [];
          for (const el of document.querySelectorAll("body *")) {
            const cs = getComputedStyle(el);
            if (cs.display === "none" || cs.position === "fixed") continue;
            const rect = el.getBoundingClientRect();
            if (rect.width < 2 || rect.height < 2) continue;
            // 超出视口右边界或左边界即为越界（html overflow-x:hidden 会掩盖 scrollWidth）
            if (rect.right > vw + 1 || rect.left < -1) {
              offenders.push({
                tag: el.tagName.toLowerCase(),
                cls: String(el.className || "").slice(0, 60),
                left: Math.round(rect.left),
                right: Math.round(rect.right),
              });
            }
            if (offenders.length >= 8) break;
          }
          resolve({
            count: items.length,
            items,
            pageHeight: document.body.scrollHeight,
            overflowX,
            offenders,
          });
        }, 350);
      }
    }, 120);
  });
};

const login = await fetch(`${BASE}/api/auth/login`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({ username: UI_USERNAME, password: UI_PASSWORD }),
}).then((r) => r.json());

const browser = await chromium.launch({ executablePath: CHROME, headless: true });
const summary = [];

const THEME = (() => {
  const index = args.indexOf("--theme");
  const value = index >= 0 ? String(args[index + 1] || "").trim() : "";
  return value === "light" || value === "dark" ? value : "";
})();

async function runRoutes(routes, viewport, withAuth) {
  const context = await browser.newContext({
    viewport: { width: viewport.width, height: viewport.height },
    isMobile: viewport.mobile,
    deviceScaleFactor: 1,
    colorScheme: THEME || undefined,
  });
  const page = await context.newPage();
  await page.goto(`${BASE}/#/home`, { waitUntil: "domcontentloaded" });
  if (withAuth) {
    await page.evaluate(([token, user]) => {
      localStorage.setItem("teae.auth.token", token);
      localStorage.setItem("teae.auth.user", user);
    }, [login.token, JSON.stringify(login.user)]);
    await page.reload({ waitUntil: "domcontentloaded" });
  } else {
    await page.evaluate(() => localStorage.clear());
    await page.reload({ waitUntil: "domcontentloaded" });
  }
  // 指定主题时写入展示偏好，保证深浅两套都能抓到
  if (THEME) {
    await page.evaluate((theme) => {
      localStorage.setItem(
        "ai-interviewer:display-prefs",
        JSON.stringify({ theme, mode: "standard", language: "zh" }),
      );
    }, THEME);
    await page.reload({ waitUntil: "domcontentloaded" });
  }
  await page.waitForTimeout(1200);

  for (const route of routes) {
    await page.goto(`${BASE}/${route.path}`, { waitUntil: "domcontentloaded" });
    await page.waitForTimeout(route.path.includes("report") || route.path.includes("admin") ? 3800 : 2400);
    const result = await page.evaluate(COLLECT);
    const file = path.join(OUT, `${tag}-${viewport.name}-${route.name}.json`);
    fs.writeFileSync(
      file,
      JSON.stringify({ route: route.path, viewport: viewport.name, auth: withAuth, ...result }, null, 2),
      "utf8",
    );
    await page.screenshot({ path: path.join(SHOT_DIR, `${viewport.name}-${route.name}.png`), fullPage: true });
    summary.push({
      viewport: viewport.name,
      route: route.path,
      name: route.name,
      count: result.count,
      height: result.pageHeight,
      overflowX: result.overflowX,
      offenders: result.offenders.length,
    });
    const flag =
      result.offenders.length > 0
        ? ` !! 越界 ${result.offenders.length} 个（如 .${result.offenders[0].cls.split(" ")[0]} right=${result.offenders[0].right}）`
        : "";
    console.log(
      `${viewport.name} ${route.path} -> ${result.count} elements, page ${result.pageHeight}px${flag}`,
    );
  }
  await context.close();
}

for (const viewport of VIEWPORTS) {
  await runRoutes(PUBLIC_ROUTES, viewport, false);
  await runRoutes(AUTH_ROUTES, viewport, true);
}

await browser.close();
fs.writeFileSync(path.join(OUT, `${tag}-summary.json`), JSON.stringify(summary, null, 2), "utf8");
console.log(`\n完成：${summary.length} 份基线，输出目录 ${OUT}`);
