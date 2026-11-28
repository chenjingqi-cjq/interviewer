import { diagnoseResume, getResumeAnalysis } from "../api.js";
import { clamp, esc, formatDate, setBusy, setNotice } from "../utils.js";

const RING_RADIUS = 58;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

const DIMENSION_KEYS = ["job_match", "structure", "formatting", "sincerity", "highlights"];

const DIMENSION_LABELS = {
  job_match: "职位匹配",
  structure: "结构完整度",
  formatting: "排版规范",
  sincerity: "真诚度",
  highlights: "亮点呈现",
};

function scoreTone(score) {
  if (score >= 75) {
    return "pass";
  }
  if (score >= 60) {
    return "hold";
  }
  return "reject";
}

function renderRing(score) {
  const percent = clamp(score, 0, 100);
  const offset = RING_LENGTH * (1 - percent / 100);
  const tone = scoreTone(percent);
  return `
    <div class="score-ring ring-${esc(tone)}">
      <svg viewBox="0 0 140 140" role="img" aria-label="简历总分 ${esc(percent)}">
        <circle class="ring-track" cx="70" cy="70" r="${RING_RADIUS}"></circle>
        <circle class="ring-fill" cx="70" cy="70" r="${RING_RADIUS}" stroke-dasharray="${RING_LENGTH.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"></circle>
      </svg>
      <div class="score-ring-center">
        <span class="score-big">${esc(percent)}</span>
        <span class="score-unit">总分 / 100</span>
      </div>
    </div>`;
}

function renderDimensionRows(dimensions, labels) {
  return DIMENSION_KEYS.map((key) => {
    const item = dimensions && typeof dimensions[key] === "object" ? dimensions[key] : {};
    const score = Math.round(Number(item.score) || 0);
    const label = (labels && labels[key]) || DIMENSION_LABELS[key];
    return `
      <div class="diagnosis-row">
        <div class="diagnosis-row-head">
          <span class="diagnosis-dimension">${esc(label)}</span>
          <span class="badge verdict-${esc(scoreTone(score))}">${esc(score)} 分</span>
        </div>
        <div class="bar-track"><div class="bar-fill" style="width: ${clamp(score, 0, 100)}%"></div></div>
        <p class="field-hint">${esc(item.comment || "暂无评语")}</p>
      </div>`;
  }).join("");
}

function renderTags(items, tone, emptyText) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return `<p class="muted">${esc(emptyText)}</p>`;
  }
  return `<div class="tag-list">${list
    .map((item) => `<span class="tag tag-${esc(tone)}">${esc(item)}</span>`)
    .join("")}</div>`;
}

function renderPlainList(items, className, emptyText) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return `<p class="muted">${esc(emptyText)}</p>`;
  }
  return `<ul class="${className}">${list.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`;
}

function renderAnalysis(data) {
  const overall = Math.round(Number(data.overall_score) || 0);
  const dimensions = data.dimensions || {};
  const labels = data.dimension_labels || {};
  const engine = data.engine === "llm" ? "LLM 生成" : "规则引擎";
  const highlights = Array.isArray(data.highlights) ? data.highlights : [];
  return `
    <div class="card">
      <div class="score-panel">
        ${renderRing(overall)}
        <div class="score-side">
          <div class="report-meta">
            <span class="badge badge-neutral">${esc(engine)}</span>
            <span class="badge badge-neutral">生成于 ${esc(formatDate(data.created_at))}</span>
          </div>
          <h2>简历综合诊断</h2>
          <p class="muted">${esc(data.summary || "暂无总结")}</p>
        </div>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">五维评分</h2>
          <p class="muted">基于规则对简历的结构、排版与内容质量做量化评估。</p>
        </div>
      </div>
      <div class="diagnosis-dimensions">
        ${renderDimensionRows(dimensions, labels)}
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">简历亮点</h2>
          <p class="muted">可直接放进自我介绍或面试表达中的加分项。</p>
        </div>
      </div>
      ${renderTags(highlights, "success", "暂未识别到明显亮点")}
    </div>

    <div class="report-grid">
      <div class="report-card">
        <h3>优势</h3>
        ${renderPlainList(data.strengths, "plain-list", "暂无优势记录")}
      </div>
      <div class="report-card">
        <h3>改进建议</h3>
        ${renderPlainList(data.weaknesses, "plain-list weakness", "暂无改进建议")}
      </div>
    </div>
  `;
}

export async function render(container, params = {}) {
  const resumeId = params.id;
  if (!resumeId) {
    container.innerHTML = `
      <section class="page">
        <div class="empty-state">
          <div class="empty-title">缺少简历编号</div>
          <p class="empty-text">请从个人中心的简历列表进入简历诊断。</p>
          <div class="actions"><a class="btn btn-primary" href="#/profile">返回个人中心</a></div>
        </div>
      </section>`;
    return;
  }

  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>简历诊断</h1>
          <p class="page-sub">五维规则诊断：职位匹配、结构完整度、排版规范、真诚度与亮点呈现。</p>
        </div>
        <div class="actions">
          <button id="diagnosis-refresh" type="button" class="btn btn-primary">重新诊断</button>
          <a class="btn btn-secondary" href="#/profile">返回个人中心</a>
        </div>
      </div>

      <div id="diagnosis-notice" class="alert hidden" role="alert"></div>
      <div id="diagnosis-body"><p class="muted">正在加载诊断结果…</p></div>
    </section>
  `;

  const notice = container.querySelector("#diagnosis-notice");
  const body = container.querySelector("#diagnosis-body");
  const refreshButton = container.querySelector("#diagnosis-refresh");

  async function load(force) {
    setNotice(notice, "");
    body.innerHTML = `<p class="muted">${force ? "正在重新诊断…" : "正在加载诊断结果…"}</p>`;
    let data = null;
    if (!force) {
      try {
        data = await getResumeAnalysis(resumeId);
      } catch (error) {
        if (error.code === "NO_ANALYSIS") {
          data = null;
        } else {
          setNotice(notice, error.message || "诊断结果加载失败");
          body.innerHTML = "";
          return;
        }
      }
    }
    if (!data) {
      try {
        data = await diagnoseResume(resumeId);
      } catch (error) {
        setNotice(notice, error.message || "诊断失败，请稍后重试");
        body.innerHTML = "";
        return;
      }
    }
    body.innerHTML = renderAnalysis(data || {});
  }

  refreshButton.addEventListener("click", async () => {
    setBusy(refreshButton, true, "诊断中…");
    try {
      await load(true);
    } finally {
      setBusy(refreshButton, false);
    }
  });

  await load(false);
}
