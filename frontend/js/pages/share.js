import { getShare } from "../api.js";
import { DIMENSION_NAMES, HIRE_VERDICTS, clamp, esc, formatDate } from "../utils.js";

const RING_RADIUS = 58;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

function renderRing(score, tone) {
  const percent = clamp(score, 0, 100);
  const offset = RING_LENGTH * (1 - percent / 100);
  return `
    <div class="score-ring ring-${esc(tone)}">
      <svg viewBox="0 0 140 140" role="img" aria-label="总分 ${esc(score)}">
        <circle class="ring-track" cx="70" cy="70" r="${RING_RADIUS}"></circle>
        <circle class="ring-fill" cx="70" cy="70" r="${RING_RADIUS}" stroke-dasharray="${RING_LENGTH.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"></circle>
      </svg>
      <div class="score-ring-center">
        <span class="score-big">${esc(score)}</span>
        <span class="score-unit">总分 / 100</span>
      </div>
    </div>
  `;
}

function renderDimensions(dimensionScores) {
  const scores = dimensionScores && typeof dimensionScores === "object" ? dimensionScores : {};
  return Object.keys(DIMENSION_NAMES)
    .map((key) => {
      const raw = Number(scores[key]);
      const value = Number.isFinite(raw) ? Math.round(raw) : 0;
      return `
        <div class="bar-row">
          <div class="bar-top">
            <span>${esc(DIMENSION_NAMES[key])}</span>
            <span class="bar-value">${esc(value)} 分</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width: ${clamp(value, 0, 100)}%"></div></div>
        </div>
      `;
    })
    .join("");
}

function renderShareList(items, emptyText) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return `<p class="muted">${esc(emptyText)}</p>`;
  }
  return `<ul class="feedback-list">${list.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`;
}

function renderImprovements(items) {
  const list = Array.isArray(items) ? items.filter((item) => item && item.text) : [];
  if (!list.length) {
    return '<p class="muted">暂无反馈</p>';
  }
  return `<ul class="feedback-list improvements">${list
    .map(
      (item) => `
        <li>
          <span>${esc(item.text)}</span>
          ${
            item.evidence
              ? `<blockquote class="evidence-quote">依据：${esc(item.evidence)}</blockquote>`
              : '<p class="evidence-missing">建议进一步确认</p>'
          }
        </li>`,
    )
    .join("")}</ul>`;
}

function renderQuestionCard(question) {
  const hasScore = question.score !== null && question.score !== undefined;
  return `
    <div class="card share-question-card">
      <div class="chat-meta">
        <span class="badge badge-neutral">第 ${esc(question.idx)} 题</span>
        ${question.skipped ? '<span class="badge badge-neutral badge-skipped">已跳过</span>' : ""}
        ${question.category_label ? `<span class="tag tag-neutral">${esc(question.category_label)}</span>` : ""}
        ${question.dimension_label ? `<span class="tag tag-neutral">${esc(question.dimension_label)}</span>` : ""}
        ${question.difficulty ? `<span class="tag tag-neutral">${esc(question.difficulty)}</span>` : ""}
        <span class="qa-summary-score">${
          question.skipped ? '<span class="badge badge-neutral">0 分</span>' : hasScore ? `${esc(question.score)} 分` : "未作答"
        }</span>
      </div>
      <p class="question-text">${esc(question.text)}</p>
      <div class="feedback-columns">
        <div>
          <p class="qa-label">做得好的地方</p>
          ${renderShareList(question.strengths, "暂无反馈")}
        </div>
        <div>
          <p class="qa-label">可以改进</p>
          ${renderImprovements(question.improvement_items)}
        </div>
      </div>
    </div>
  `;
}

function renderWeakPoints(items) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return '<p class="muted">暂无知识点数据</p>';
  }
  return `<div class="knowledge-list">${list
    .slice(0, 8)
    .map((item) => {
      if (typeof item === "string") {
        return `<div class="knowledge-row"><div class="knowledge-top"><span>${esc(item)}</span></div></div>`;
      }
      const score = Math.round(Number(item.score) || 0);
      return `
        <div class="knowledge-row">
          <div class="knowledge-top">
            <span>${esc(item.name)}</span>
            <span class="badge ${score < 60 ? "verdict-reject" : score < 80 ? "verdict-hold" : "verdict-pass"}">${esc(item.level || "")} ${esc(score)} 分</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width: ${clamp(score, 0, 100)}%"></div></div>
        </div>`;
    })
    .join("")}</div>`;
}

function renderTrainingNames(items) {
  const names = (Array.isArray(items) ? items : [])
    .map((item) => (typeof item === "string" ? item : item && (item.name || item.knowledge_point)))
    .filter(Boolean);
  if (!names.length) {
    return "";
  }
  return `
    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">建议训练知识点</h2>
          <p class="muted">按薄弱项自动推荐的训练方向。</p>
        </div>
      </div>
      <div class="tag-list">${names.map((name) => `<span class="tag tag-neutral">${esc(name)}</span>`).join("")}</div>
    </div>
  `;
}

function renderError(container, title, text) {
  container.innerHTML = `
    <section class="page">
      <div class="empty-state">
        <div class="empty-title">${esc(title)}</div>
        <p class="empty-text">${esc(text)}</p>
      </div>
    </section>
  `;
}

export async function render(container, params = {}) {
  const token = params.id;
  if (!token) {
    renderError(container, "链接不存在或已撤销", "缺少分享标识。");
    return;
  }

  let payload;
  try {
    payload = await getShare(token);
  } catch (error) {
    if (error.status === 410 || error.code === "SHARE_EXPIRED") {
      renderError(container, "链接已过期", "该分享链接已超过有效期，如需查看请向分享者索取新链接。");
      return;
    }
    if (error.status === 404) {
      renderError(container, "链接不存在或已撤销", "该分享链接不存在，或已被分享者撤销。");
      return;
    }
    renderError(container, "加载失败", error.message || "分享内容加载失败");
    return;
  }

  const interview = payload.interview || {};
  const report = payload.report || {};
  const verdict = HIRE_VERDICTS[report.hire_verdict] || {
    label: report.hire_verdict || "未知",
    tone: "hold",
  };
  const totalScore = Math.round(Number(report.total_score) || 0);
  const total = Number(interview.question_total) || 0;
  const answered = Number(interview.answered_count) || 0;
  const questions = Array.isArray(report.questions) ? report.questions : [];
  const knowledgePoints = report.knowledge_points || report.weak_points || [];
  const trainingPoints = report.training_points || report.training_plan_names || [];

  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>面试报告（分享）</h1>
          <p class="page-sub">${esc(interview.job_title || "模拟面试")} · ${esc(formatDate(interview.created_at))} · 只读脱敏内容</p>
        </div>
      </div>

      <div class="card">
        <div class="score-panel">
          ${renderRing(totalScore, verdict.tone)}
          <div class="score-side">
            <div class="report-meta">
              <span class="badge verdict-${esc(verdict.tone)}">${esc(verdict.label)}</span>
              ${total ? `<span class="badge badge-neutral">完成 ${esc(answered)} / ${esc(total)} 题</span>` : ""}
            </div>
            <h2>${esc(interview.job_title || "模拟面试")}</h2>
            <p class="muted">本页为只读分享：不含简历原文与作答全文。</p>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">六维评分</h2>
          </div>
        </div>
        <div class="dimension-list">${renderDimensions(report.dimension_scores)}</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">逐题表现</h2>
            <p class="muted">仅展示题目、得分与反馈建议，不含回答原文。</p>
          </div>
        </div>
        ${questions.length ? questions.map(renderQuestionCard).join("") : '<p class="muted">暂无题目数据</p>'}
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">薄弱知识点</h2>
          </div>
        </div>
        ${renderWeakPoints(knowledgePoints)}
      </div>

      ${renderTrainingNames(trainingPoints)}
    </section>
  `;
}
