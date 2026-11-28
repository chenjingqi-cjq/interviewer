import {
  getReport,
  getReportStatus,
  getInterview,
  finishInterview,
  markTrainingDone,
  regenerateReport,
  submitReportFeedback,
  createShare,
  revokeShare,
  listServerRecordings,
  fetchRecordingBlob,
  uploadRecording,
} from "../api.js";
import { toSvg } from "../qrcode.js";
import { getRecording, listRecordings, MAX_RECORDING_SIZE } from "../recordings.js";
import {
  DIMENSION_NAMES,
  HIRE_VERDICTS,
  clamp,
  esc,
  formatDate,
  setBusy,
  setNotice,
  videoRetentionLabel,
} from "../utils.js";

const RING_RADIUS = 58;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

function engineLabel(engine) {
  return engine === "llm" ? "LLM 生成" : "规则引擎";
}

// 结束面试、重新生成、提交反馈、生成/撤销分享都会改写这一场的数据，重新生成还会整页重绘；
// 两个请求同时在飞就变成「后回来的旧结果盖掉新结果」，所以同一时刻只放行一个。
let reportActionBusy = false;

function beginReportAction(container) {
  if (reportActionBusy) {
    setNotice(
      container.querySelector("#report-notice"),
      "上一个操作还在处理中，请等它完成后再操作。",
      "warning",
    );
    return false;
  }
  reportActionBusy = true;
  return true;
}

function endReportAction() {
  reportActionBusy = false;
}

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

function renderPlainList(items, className, emptyText) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return `<p class="muted">${esc(emptyText)}</p>`;
  }
  return `<ul class="${className}">${list.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`;
}

function renderSuggestions(items) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return '<p class="muted">暂无改进建议</p>';
  }
  return `<ol class="numbered-list">${list.map((item) => `<li>${esc(item)}</li>`).join("")}</ol>`;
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

function renderRadar(dimensionScores) {
  const scores = dimensionScores && typeof dimensionScores === "object" ? dimensionScores : {};
  const keys = Object.keys(DIMENSION_NAMES);
  const size = 220;
  const center = size / 2;
  const radius = 78;
  const points = keys.map((key, index) => {
    const angle = -Math.PI / 2 + (index * 2 * Math.PI) / keys.length;
    const value = clamp(Math.round(Number(scores[key]) || 0), 0, 100);
    const inner = radius * (value / 100);
    return {
      key,
      value,
      x: center + inner * Math.cos(angle),
      y: center + inner * Math.sin(angle),
      axisX: center + radius * Math.cos(angle),
      axisY: center + radius * Math.sin(angle),
      labelX: center + (radius + 22) * Math.cos(angle),
      labelY: center + (radius + 22) * Math.sin(angle),
    };
  });
  const grid = [25, 50, 75, 100]
    .map((level) => {
      const r = radius * (level / 100);
      return `<circle class="radar-grid" cx="${center}" cy="${center}" r="${r}"></circle>`;
    })
    .join("");
  const axes = points
    .map(
      (point) =>
        `<line class="radar-axis" x1="${center}" y1="${center}" x2="${point.axisX}" y2="${point.axisY}"></line>`,
    )
    .join("");
  const polygon = points.map((point) => `${point.x},${point.y}`).join(" ");
  const labels = points
    .map(
      (point) => `
        <text class="radar-label" x="${point.labelX}" y="${point.labelY}" text-anchor="middle" dominant-baseline="middle">
          ${esc(DIMENSION_NAMES[point.key])} ${point.value}
        </text>`,
    )
    .join("");

  return `
    <svg class="radar-chart" viewBox="0 0 ${size} ${size}" role="img" aria-label="六维能力雷达图">
      ${grid}
      ${axes}
      <polygon class="radar-area" points="${polygon}"></polygon>
      <polygon class="radar-line" points="${polygon}"></polygon>
      ${points.map((point) => `<circle class="radar-dot" cx="${point.x}" cy="${point.y}" r="3"></circle>`).join("")}
      ${labels}
    </svg>
  `;
}

function renderJobMatch(jobMatch) {
  const data = jobMatch && typeof jobMatch === "object" ? jobMatch : {};
  if (data.score === undefined || data.score === null) {
    return '<p class="muted">暂无岗位匹配数据</p>';
  }
  const coverage = Array.isArray(data.coverage) ? data.coverage : [];
  const gaps = Array.isArray(data.gaps) ? data.gaps : [];
  const chips = coverage.length
    ? coverage
        .map(
          (item) =>
            `<span class="tag ${item.status === "matched" ? "tag-success" : "tag-warning"}">${esc(item.skill)}${item.status === "missing" ? " · 待补齐" : ""}</span>`,
        )
        .join("")
    : '<span class="muted">JD 中未识别到明确技能项</span>';
  const gapItems = gaps.length
    ? `<ul class="plain-list weakness">${gaps
        .map(
          (item) =>
            `<li>${item.skill ? `「${esc(item.skill)}」：` : ""}${esc(item.suggestion)}</li>`,
        )
        .join("")}</ul>`
    : '<p class="muted">暂未发现明显能力差距</p>';
  return `
    <div class="job-match-head">
      <span class="job-match-score">${esc(data.score)}<small>分</small></span>
      <span class="field-hint">${esc(data.basis || "")}</span>
    </div>
    <p class="label">技能覆盖</p>
    <div class="tag-list">${chips}</div>
    <p class="label bp-label-gap">能力差距与补齐建议</p>
    ${gapItems}
  `;
}

function renderKnowledgePoints(items) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return '<p class="muted">暂无知识点数据，完成更多题目后自动生成。</p>';
  }
  return `<div class="knowledge-list">${list
    .slice(0, 8)
    .map(
      (item) => `
        <div class="knowledge-row">
          <div class="knowledge-top">
            <span>${esc(item.name)}</span>
            <span class="badge ${item.score < 60 ? "verdict-reject" : item.score < 80 ? "verdict-hold" : "verdict-pass"}">${esc(item.level)} ${esc(item.score)} 分</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width: ${clamp(Number(item.score) || 0, 0, 100)}%"></div></div>
          <p class="field-hint">作答 ${esc(item.count)} 次</p>
        </div>`,
    )
    .join("")}</div>`;
}

function renderReference(reference) {
  if (!reference) {
    return "";
  }
  const points = Array.isArray(reference.points) ? reference.points : [];
  const star = reference.star || {};
  return `
    <div class="reference-block">
      <p class="qa-label">参考答案要点 <span class="badge badge-neutral">AI 生成</span></p>
      <ul class="plain-list">${points.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>
      <details class="star-detail">
        <summary>展开 STAR 示例</summary>
        <p class="qa-text"><b>S 情境：</b>${esc(star.situation || "")}</p>
        <p class="qa-text"><b>T 任务：</b>${esc(star.task || "")}</p>
        <p class="qa-text"><b>A 行动：</b>${esc(star.action || "")}</p>
        <p class="qa-text"><b>R 结果：</b>${esc(star.result || "")}</p>
      </details>
      <p class="field-hint">${esc(reference.disclaimer || "")}</p>
    </div>
  `;
}

function renderFeedbackList(items, className, emptyText) {
  const list = Array.isArray(items) ? items.filter(Boolean) : [];
  if (!list.length) {
    return `<p class="muted">${esc(emptyText)}</p>`;
  }
  return `<ul class="${className}">${list.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`;
}

// 逐题改进建议：优先渲染带证据的 improvement_items，缺失时回退旧 improvements 字符串列表。
function renderImprovementItems(feedback) {
  const items = Array.isArray(feedback.improvement_items)
    ? feedback.improvement_items.filter((item) => item && item.text)
    : [];
  if (!items.length) {
    return renderFeedbackList(feedback.improvements, "feedback-list improvements", "暂无反馈");
  }
  return `<ul class="feedback-list improvements">${items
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

function renderFollowUpDetail(followUp, label) {
  if (!followUp) {
    return "";
  }
  return `
    <div class="follow-up-row">
      <div class="chat-meta">
        <span class="badge verdict-hold">${label}</span>
        <span>${followUp.score === null || followUp.score === undefined ? "未作答" : `${label}得分 ${esc(followUp.score)}`}</span>
      </div>
      <div class="bubble bubble-question">${esc(followUp.text)}</div>
      <div>
        <p class="qa-label">${label}回答</p>
        <p class="qa-text">${followUp.answer ? esc(followUp.answer) : "未作答"}</p>
      </div>
    </div>
  `;
}

function renderQuestionDetail(question, reference, hasRecording = false) {
  const feedback = question.feedback || {};
  const followUp = question.follow_up;
  const followUp2 = question.follow_up2;
  const hasScore = question.answer_score !== null && question.answer_score !== undefined;
  const hasAnswer = Boolean(question.answer_text && String(question.answer_text).trim());
  const dimensionLabel = question.dimension_label || "";
  return `
    <details class="qa-detail">
      <summary>
        <span class="badge badge-neutral">第 ${esc(question.idx)} 题</span>
        <span class="qa-summary-text">${esc(question.text)}</span>
        <span class="qa-summary-score">${
          question.skipped
            ? '<span class="badge badge-neutral">已跳过 · 0 分</span>'
            : hasScore
              ? `${esc(question.answer_score)} 分`
              : "未作答"
        }</span>
      </summary>
      <div class="qa-detail-body">
        <div class="qa-meta-row">
          <span class="tag tag-neutral">${esc(question.category_label || question.category || "")}</span>
          ${dimensionLabel ? `<span class="tag tag-neutral">${esc(dimensionLabel)}</span>` : ""}
          ${question.difficulty ? `<span class="tag tag-neutral">${esc(question.difficulty)}</span>` : ""}
        </div>
        <div>
          <p class="qa-label">题目</p>
          <p class="qa-text">${esc(question.text)}</p>
        </div>
        <div>
          <p class="qa-label">我的回答</p>
          <p class="qa-text">${hasAnswer ? esc(question.answer_text) : "未作答"}</p>
        </div>
        ${
          hasScore
            ? `
              <div>
                <p class="qa-label">单题反馈</p>
                <div class="feedback-columns">
                  <div>
                    <p class="qa-label">做得好的地方</p>
                    ${renderFeedbackList(feedback.strengths, "feedback-list", "暂无反馈")}
                  </div>
                  <div>
                    <p class="qa-label">可以改进</p>
                    ${renderImprovementItems(feedback)}
                  </div>
                </div>
              </div>
            `
            : ""
        }
        ${renderFollowUpDetail(followUp, "追问")}
        ${renderFollowUpDetail(followUp2, "追问 2")}
        ${
          hasRecording
            ? `<div class="qa-recording">
                <button type="button" class="btn btn-secondary btn-small" data-replay="${esc(question.idx)}">回放本题录像</button>
                <div class="qa-recording-body hidden" data-recording-body="${esc(question.idx)}"></div>
              </div>`
            : '<p class="field-hint recording-empty">本题无录像</p>'
        }
        ${renderReference(reference)}
      </div>
    </details>
  `;
}

const ENV_EVENT_LABELS = {
  back_switch: "切后台",
  face_missing: "离开画面",
  multi_person: "检测到多人",
};

// 环境提示：任一事件 > 0 才渲染；仅作提示，不影响评分。
function renderEnvEvents(envEvents) {
  const counts = envEvents && typeof envEvents === "object" ? envEvents : {};
  const rows = Object.keys(ENV_EVENT_LABELS)
    .map((key) => ({ key, count: Number(counts[key]) || 0 }))
    .filter((row) => row.count > 0);
  if (!rows.length) {
    return "";
  }
  return `
    <div class="card" id="env-events-card">
      <div class="card-head">
        <div>
          <h2 class="card-title">环境提示</h2>
          <p class="muted">面试过程中的环境异常记录，仅作提示，不影响评分。</p>
        </div>
      </div>
      <ul class="env-events-list">
        ${rows
          .map(
            (row) =>
              `<li><span class="tag tag-warning">${esc(ENV_EVENT_LABELS[row.key])}</span><span>${esc(row.count)} 次</span></li>`,
          )
          .join("")}
      </ul>
      <p class="field-hint">环境事件由浏览器行为与本地摄像头检测推断，仅供参考。</p>
    </div>
  `;
}

// 难度调整记录：自适应模式下按上一题得分升降档的补题记录。
function renderDifficultyChanges(changes) {
  const list = Array.isArray(changes) ? changes.filter(Boolean) : [];
  if (!list.length) {
    return "";
  }
  const items = list
    .map((item) => {
      const afterIdx = Number(item.after_idx) || 0;
      const from = String(item.from || "");
      const to = String(item.to || "");
      const score = Number(item.reason);
      const scoreText = Number.isFinite(score) ? `（得分 ${score}）` : "";
      return `<li>第 ${esc(Math.max(0, afterIdx - 1))}→${esc(afterIdx)} 题难度 ${esc(from)}→${esc(to)}${scoreText}</li>`;
    })
    .join("");
  return `
    <div class="card" id="difficulty-changes-card">
      <div class="card-head">
        <div>
          <h2 class="card-title">难度调整</h2>
          <p class="muted">自适应模式下按上一题得分自动升降档并从题库补题。</p>
        </div>
      </div>
      <ul class="difficulty-change-list">${items}</ul>
    </div>
  `;
}

// 训练计划：按知识点分组；默认展示今日任务（已到期、未完成的第一天），可打卡。
function renderTrainingGroups(groups) {
  const list = Array.isArray(groups)
    ? groups.filter((group) => group && Array.isArray(group.days) && group.days.length)
    : [];
  if (!list.length) {
    return "";
  }
  return list
    .map((group) => {
      const days = group.days;
      const doneCount = days.filter((day) => Number(day.status) === 2).length;
      const allDone = doneCount >= days.length;
      const undone = days.filter((day) => Number(day.status) !== 2);
      const next = undone.find((day) => day.is_due) || null;
      const locked = undone.length && !next ? undone[0] : null;
      return `
        <div class="training-group">
          <div class="training-group-head">
            <strong>${esc(group.knowledge_point || "知识点")}</strong>
            <span class="badge ${allDone ? "verdict-pass" : "badge-neutral"}">${allDone ? "全部完成" : `${doneCount} / ${days.length} 已完成`}</span>
          </div>
          ${
            next
              ? `
            <div class="training-today">
              <div class="training-task">
                <span class="badge badge-ongoing">今日任务 · 第 ${esc(next.day_index)} 天</span>
                <p>${esc(next.task_text)}</p>
              </div>
              <button type="button" class="btn btn-primary btn-small" data-plan-done="${esc(next.id)}">完成打卡</button>
            </div>`
              : locked
                ? `<p class="field-hint">今日无到期任务，第 ${esc(locked.day_index)} 天在到期后解锁。</p>`
                : '<p class="field-hint">该知识点 7 天任务已全部打卡完成。</p>'
          }
          <details class="training-days">
            <summary>展开全部 ${days.length} 天</summary>
            <ul class="training-day-list">
              ${days
                .map(
                  (day) => `
                  <li class="${Number(day.status) === 2 ? "done" : ""}">
                    <span class="tag tag-neutral">第 ${esc(day.day_index)} 天</span>
                    <span class="training-task-text">${esc(day.task_text)}</span>
                    ${Number(day.status) === 2 ? '<span class="badge verdict-pass">已完成</span>' : ""}
                  </li>`,
                )
                .join("")}
            </ul>
          </details>
        </div>
      `;
    })
    .join("");
}

/* ---------------- 录像补传（面试时断网漏传的题，进报告页按本地副本补一次） ---------------- */

/** 只在服务器列表确实取到时补，离线或接口失败时不动，免得把全部录像重传一遍。 */
async function backfillRecordings(interviewId, localRecords, serverItems) {
  if (!navigator.onLine) {
    return;
  }
  const serverIndexes = new Set(
    serverItems.map((record) => Number(record && record.question_index)),
  );
  const missing = localRecords.filter((record) => {
    const index = Number(record && record.questionIndex);
    return (
      Number.isInteger(index) &&
      !serverIndexes.has(index) &&
      record.blob &&
      record.blob.size > 0 &&
      record.blob.size <= MAX_RECORDING_SIZE
    );
  });
  // 逐题串行，弱网下不并发抢带宽；失败静默，下次进报告页再补。
  for (const record of missing) {
    await uploadRecording(
      interviewId,
      Number(record.questionIndex),
      record.blob,
      record.mime || "video/webm",
      { duration: record.duration, transcript: record.transcript },
    ).catch(() => {});
  }
}

/* ---------------- 报告生成状态（generating 进度轮询 / failed 重新生成） ---------------- */

let reportStatusTimer = null;

function clearReportStatusTimer() {
  if (reportStatusTimer !== null) {
    clearTimeout(reportStatusTimer);
    reportStatusTimer = null;
  }
}

function progressOf(status) {
  return clamp(Math.round(Number(status && status.progress) || 0), 0, 100);
}

function progressText(status) {
  const progress = progressOf(status);
  const estimated =
    status && status.estimated_seconds !== null && status.estimated_seconds !== undefined
      ? `预计还需约 ${Math.max(1, Math.round(Number(status.estimated_seconds) || 0))} 秒`
      : "正在生成，请稍候…";
  return `${progress}% · ${estimated}`;
}

function renderReportFailed(container, id, status) {
  const message =
    (status && (status.message || status.error)) || "报告生成失败，可尝试重新生成。";
  container.innerHTML = `
    <section class="page">
      <div id="report-notice" class="alert hidden" role="alert"></div>
      <div class="empty-state">
        <div class="empty-title">报告生成失败</div>
        <p class="empty-text">${esc(message)}</p>
        <div class="actions">
          <button id="report-regen" type="button" class="btn btn-primary">重新生成</button>
          <a class="btn btn-secondary" href="#/history">返回历史记录</a>
        </div>
      </div>
    </section>
  `;
  const notice = container.querySelector("#report-notice");
  const button = container.querySelector("#report-regen");
  button.addEventListener("click", async () => {
    if (!beginReportAction(container)) {
      return;
    }
    setBusy(button, true, "重新生成中…");
    setNotice(notice, "");
    try {
      await regenerateReport(id);
      renderGenerating(container, id, { status: "generating", progress: 0, estimated_seconds: null });
    } catch (error) {
      setNotice(notice, error.message || "重新生成失败");
      setBusy(button, false);
    } finally {
      endReportAction();
    }
  });
}

function renderGenerating(container, id, status) {
  container.innerHTML = `
    <section class="page">
      <div class="empty-state">
        <div class="empty-title">报告生成中</div>
        <p class="empty-text">AI 正在分析你的作答并生成报告，页面会自动刷新。</p>
        <div class="admin-progress report-progress">
          <div class="admin-progress-bar" id="report-progress-bar" style="width: ${progressOf(status)}%"></div>
        </div>
        <p class="muted" id="report-progress-text">${esc(progressText(status))}</p>
        <div class="actions">
          <a class="btn btn-secondary" href="#/history">返回历史记录</a>
        </div>
      </div>
    </section>
  `;

  clearReportStatusTimer();
  reportStatusTimer = setTimeout(async () => {
    let next = null;
    try {
      next = await getReportStatus(id);
    } catch (_error) {
      next = null;
    }
    if (next && next.status === "ready") {
      clearReportStatusTimer();
      render(container, { id });
      return;
    }
    if (next && next.status === "failed") {
      clearReportStatusTimer();
      renderReportFailed(container, id, next);
      return;
    }
    // generating 或接口异常：保持进度展示并继续每 3 秒轮询。
    renderGenerating(container, id, next || status);
  }, 3000);
}

function renderNotReady(container, id, message) {
  container.innerHTML = `
    <section class="page">
      <div id="report-notice" class="alert hidden" role="alert"></div>
      <div class="empty-state">
        <div class="empty-title">报告尚未生成</div>
        <p class="empty-text">${esc(message || "当前面试还没有总结报告，结束面试后即可生成。")}</p>
        <div class="actions">
          <button id="finish-report" type="button" class="btn btn-primary">结束并生成报告</button>
          <a class="btn btn-secondary" href="#/history">返回历史记录</a>
        </div>
      </div>
    </section>
  `;

  const notice = container.querySelector("#report-notice");
  const finishButton = container.querySelector("#finish-report");

  finishButton.addEventListener("click", async () => {
    if (!beginReportAction(container)) {
      return;
    }
    setBusy(finishButton, true, "生成报告中…");
    setNotice(notice, "");
    try {
      await finishInterview(id);
      endReportAction();
      await render(container, { id });
    } catch (error) {
      setNotice(notice, error.message);
      setBusy(finishButton, false);
    } finally {
      endReportAction();
    }
  });
}

export async function render(container, params = {}) {
  const id = params.id;
  // 进入页面或离开页面时清理上一轮报告状态轮询。
  clearReportStatusTimer();
  window.addEventListener("hashchange", clearReportStatusTimer, { once: true });
  if (!id) {
    container.innerHTML = `
      <section class="page">
        <div id="report-notice" class="alert hidden" role="alert"></div>
        <div class="actions"><a class="btn btn-primary" href="#/history">返回历史记录</a></div>
      </section>
    `;
    setNotice(container.querySelector("#report-notice"), "缺少面试编号，无法加载报告。");
    return;
  }

  // 先查询报告生成状态：generating 展示进度并轮询，failed 提供重新生成。
  try {
    const status = await getReportStatus(id);
    if (status && status.status === "generating") {
      renderGenerating(container, id, status);
      return;
    }
    if (status && status.status === "failed") {
      renderReportFailed(container, id, status);
      return;
    }
  } catch (_error) {
    // 状态接口不可用时按原逻辑直接拉取报告。
  }

  let report;
  try {
    report = await getReport(id);
  } catch (error) {
    if (error.status === 404) {
      renderNotReady(container, id, error.message);
      return;
    }
    container.innerHTML = `
      <section class="page">
        <div id="report-notice" class="alert hidden" role="alert"></div>
        <div class="actions"><a class="btn btn-primary" href="#/history">返回历史记录</a></div>
      </section>
    `;
    setNotice(container.querySelector("#report-notice"), error.message || "报告加载失败");
    return;
  }

  // 报告接口在生成中也可能返回 {status:"generating"}，此时切换到进度视图。
  if (report && report.status === "generating") {
    renderGenerating(container, id, report);
    return;
  }
  if (report && report.status === "failed") {
    renderReportFailed(container, id, report);
    return;
  }

  let interview = null;
  let interviewError = "";
  try {
    interview = await getInterview(id);
  } catch (error) {
    interviewError = error.message || "问答明细加载失败";
  }

  const verdict = HIRE_VERDICTS[report.hire_verdict] || {
    label: report.hire_verdict || "未知",
    tone: "hold",
  };
  const totalScore = Math.round(Number(report.total_score) || 0);
  const total = Number(report.question_total) || 0;
  const answered = Number(report.answered_count) || 0;
  const jobTitle = (interview && interview.job_title) || "面试报告";
  const questions = interview && Array.isArray(interview.questions) ? interview.questions : [];
  const startedAt = interview && interview.created_at ? new Date(interview.created_at) : null;
  const finishedAt = interview && interview.finished_at ? new Date(interview.finished_at) : null;
  let durationText = "—";
  if (startedAt && finishedAt && !Number.isNaN(startedAt.getTime()) && !Number.isNaN(finishedAt.getTime())) {
    const seconds = Math.max(0, Math.round((finishedAt.getTime() - startedAt.getTime()) / 1000));
    durationText = `${Math.floor(seconds / 60)} 分 ${seconds % 60} 秒`;
  }
  const references = report.references || {};
  const regen = report.regenerate || {};
  const feedbackItems = Array.isArray(report.feedback) ? report.feedback : [];
  let recordingIndexes = new Set();
  try {
    const [local, server] = await Promise.all([
      listRecordings(id).catch(() => []),
      listServerRecordings(id).catch(() => null),
    ]);
    const localRecords = Array.isArray(local) ? local : [];
    const serverItems = (server && server.items) || [];
    const indexes = [
      ...localRecords.map((record) => Number(record && record.questionIndex)),
      ...serverItems.map((record) => Number(record && record.question_index)),
    ];
    recordingIndexes = new Set(indexes.filter((index) => Number.isInteger(index)));
    if (server) {
      await backfillRecordings(id, localRecords, serverItems);
    }
  } catch (_error) {
    recordingIndexes = new Set();
  }

  const firstRecording = [...recordingIndexes].sort((a, b) => a - b)[0];
  const replayHint =
    recordingIndexes.size && !interviewError
      ? `
        <div class="actions">
          <p class="muted">共 ${recordingIndexes.size} 题留有作答录像。</p>
          <button id="replay-first-btn" type="button" class="btn btn-secondary btn-small" data-replay-target="${esc(firstRecording)}">
            回看第 ${esc(firstRecording)} 题录像
          </button>
        </div>
      `
      : "";

  const qaSection = interviewError
    ? `<div class="alert alert-info" role="alert">${esc(interviewError)}</div>`
    : questions.length
      ? questions
          .map((question) =>
            renderQuestionDetail(
              question,
              references[String(question.idx)],
              recordingIndexes.has(Number(question.idx)),
            ),
          )
          .join("")
      : '<p class="muted">暂无问答明细</p>';

  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>面试报告</h1>
          <p class="page-sub">${esc(jobTitle)} · ${esc(formatDate(report.created_at))}</p>
        </div>
        <div class="actions">
          <a class="btn btn-primary" href="/api/interviews/${esc(id)}/report.pdf" download>导出 PDF</a>
          <button id="share-btn" type="button" class="btn btn-secondary">分享</button>
          <button id="print-report" type="button" class="btn btn-secondary">打印</button>
          <button id="regenerate-btn" type="button" class="btn btn-secondary" ${regen.allowed ? "" : "disabled"} title="${esc(regen.reason || "")}">重新生成报告</button>
          <a class="btn btn-secondary" href="#/history">返回历史记录</a>
        </div>
      </div>

      <div id="report-notice" class="alert hidden" role="alert"></div>

      <div class="card hidden" id="share-panel">
        <div class="card-head">
          <div>
            <h2 class="card-title">分享报告</h2>
            <p class="muted">生成只读链接与二维码，对方无需登录即可查看脱敏报告。</p>
          </div>
          <button id="share-close" type="button" class="btn btn-ghost btn-small">收起</button>
        </div>
        <div class="share-body">
          <div id="share-qrcode" class="share-qrcode"></div>
          <div class="share-info">
            <p class="label">只读链接</p>
            <div class="share-link-row">
              <input id="share-link" class="share-link-input" type="text" readonly value="">
              <button id="share-copy" type="button" class="btn btn-secondary btn-small">复制链接</button>
            </div>
            <p class="field-hint" id="share-expiry"></p>
            <p class="field-hint">分享内容已脱敏：不含简历原文与作答全文，仅展示分数、维度、建议与知识点。</p>
            <button id="share-revoke" type="button" class="btn btn-danger btn-small">撤销分享</button>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="score-panel">
          ${renderRing(totalScore, verdict.tone)}
          <div class="score-side">
            <div class="report-meta">
              <span class="badge verdict-${esc(verdict.tone)}">${esc(verdict.label)}</span>
              <span class="badge badge-neutral">完成 ${esc(answered)} / ${esc(total)} 题</span>
              <span class="badge badge-neutral">用时 ${esc(durationText)}</span>
              ${interview && interview.mode === "stress" ? '<span class="badge verdict-reject">压力面试</span>' : ""}
              <span class="badge badge-neutral">${esc(engineLabel(report.engine))}</span>
              <span class="badge badge-neutral">第 ${esc(report.version || 1)} 版</span>
            </div>
            <h2>${esc(jobTitle)}</h2>
            <p class="muted">报告生成时间：${esc(formatDate(report.created_at))}</p>
            ${regen.reason ? `<p class="field-hint">${esc(regen.reason)}</p>` : '<p class="field-hint">报告生成后 7 天内可重新生成 1 次，旧版本保留可追溯。</p>'}
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">六维评分</h2>
            <p class="muted">专业能力、逻辑思维、表达沟通、岗位匹配、应变追问、职业素养；追问单独计入应变维度。</p>
          </div>
        </div>
        <div class="dimension-panel">
          ${renderRadar(report.dimension_scores)}
          <div class="dimension-list">${renderDimensions(report.dimension_scores)}</div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位匹配与能力差距</h2>
            <p class="muted">按 JD 技能项与简历标签对比，缺口会给出可执行的补齐建议。</p>
          </div>
        </div>
        ${renderJobMatch(report.job_match)}
      </div>

      ${renderEnvEvents(report.env_events)}
      ${renderDifficultyChanges(report.difficulty_changes)}

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">薄弱知识点排行</h2>
            <p class="muted">按本次作答的知识点掌握度升序排列，优先补齐低分项。</p>
          </div>
        </div>
        ${renderKnowledgePoints(report.knowledge_points)}
      </div>

      ${
        renderTrainingGroups(report.training_plan)
          ? `
      <div class="card" id="training-plan-card">
        <div class="card-head">
          <div>
            <h2 class="card-title">训练计划</h2>
            <p class="muted">按薄弱知识点自动生成 7 天任务，完成一项打一次卡，首页同步展示。</p>
          </div>
        </div>
        <div id="training-plan-body">${renderTrainingGroups(report.training_plan)}</div>
      </div>`
          : ""
      }

      <div class="report-grid">
        <div class="report-card">
          <h3>优势</h3>
          ${renderPlainList(report.strengths, "plain-list", "暂无优势记录")}
        </div>
        <div class="report-card">
          <h3>短板</h3>
          ${renderPlainList(report.weaknesses, "plain-list weakness", "暂无短板记录")}
        </div>
        <div class="report-card">
          <h3>改进建议</h3>
          ${renderSuggestions(report.suggestions)}
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">问答明细</h2>
            <p class="muted">点击可展开每题的回答、反馈与追问。</p>
          </div>
          ${replayHint}
        </div>
        <div id="qa-detail-list">${qaSection}</div>
      </div>

      <div class="card" id="report-feedback">
        <div class="card-head">
          <div>
            <h2 class="card-title">报告反馈</h2>
            <p class="muted">反馈用于改进评分与建议质量；提交内容会保存在部署本产品的服务器数据库中。</p>
          </div>
        </div>
        <form id="feedback-form" class="feedback-form">
          <p class="label">报告准确度</p>
          <div class="radio-row">
            <label class="check-row"><input type="radio" name="rating" value="accurate" checked> <span>准确</span></label>
            <label class="check-row"><input type="radio" name="rating" value="partly"> <span>基本准确</span></label>
            <label class="check-row"><input type="radio" name="rating" value="inaccurate"> <span>不准确</span></label>
          </div>
          <p class="label">问题类型（可多选）</p>
          <div class="switch-grid">
            <label class="check-row"><input type="checkbox" name="category" value="score_high"> <span>评分偏高</span></label>
            <label class="check-row"><input type="checkbox" name="category" value="score_low"> <span>评分偏低</span></label>
            <label class="check-row"><input type="checkbox" name="category" value="suggestion_vague"> <span>建议不具体</span></label>
            <label class="check-row"><input type="checkbox" name="category" value="question_irrelevant"> <span>题目不相关</span></label>
            <label class="check-row"><input type="checkbox" name="category" value="other"> <span>其他</span></label>
          </div>
          <p class="label">整体满意度（选填）</p>
          <div class="star-row" id="satisfaction-stars">
            ${[1, 2, 3, 4, 5]
              .map(
                (value) =>
                  `<button type="button" class="star-btn" data-star="${value}" aria-label="${value} 星">★</button>`,
              )
              .join("")}
            <button type="button" class="btn btn-ghost btn-small" id="satisfaction-clear">清除</button>
          </div>
          <label class="label" for="feedback-message">补充说明（选填）</label>
          <textarea id="feedback-message" rows="3" maxlength="500" placeholder="选填：可补充具体题目或建议"></textarea>
          <div class="actions">
            <button id="feedback-submit" type="submit" class="btn btn-secondary btn-small">提交反馈</button>
          </div>
        </form>
        <div id="feedback-list">${renderFeedbackHistory(feedbackItems)}</div>
      </div>
    </section>
  `;

  const objectUrls = [];
  const revokeRecordingUrls = () => {
    objectUrls.forEach((url) => {
      try {
        URL.revokeObjectURL(url);
      } catch (_error) {
        // 已失效的 URL 忽略。
      }
    });
    objectUrls.length = 0;
  };
  window.addEventListener("hashchange", revokeRecordingUrls, { once: true });

  const qaList = container.querySelector("#qa-detail-list");
  if (qaList) {
    qaList.addEventListener("click", async (event) => {
      const button = event.target.closest("[data-replay]");
      if (!button) {
        return;
      }
      const index = Number(button.dataset.replay);
      const body = qaList.querySelector(`[data-recording-body="${index}"]`);
      if (!body) {
        return;
      }
      if (!body.classList.contains("hidden")) {
        body.classList.add("hidden");
        button.textContent = "回放本题录像";
        return;
      }
      button.disabled = true;
      try {
        const record = await getRecording(id, index);
        let blob = record && record.blob;
        if (!blob) {
          // 本地 IndexedDB 没有（换设备 / 清缓存 / 清站点数据），回退服务端存储。
          try {
            blob = await fetchRecordingBlob(id, index);
          } catch (_serverError) {
            blob = null;
          }
        }
        if (!blob) {
          body.innerHTML = `<p class="muted">录像读取失败，可能已超过 ${esc(videoRetentionLabel())} 保留期或已随面试删除。</p>`;
        } else {
          const url = URL.createObjectURL(blob);
          objectUrls.push(url);
          const transcript = String((record && record.transcript) || "").trim();
          body.innerHTML = `
            <video class="recording-video" controls playsinline preload="metadata" src="${url}"></video>
            <div class="recording-transcript-wrap">
              <p class="label">本题转写</p>
              ${transcript ? `<p class="recording-transcript">${esc(transcript)}</p>` : '<p class="muted">本题无转写文本</p>'}
            </div>`;
          button.textContent = "收起回放";
        }
        body.classList.remove("hidden");
      } catch (_error) {
        body.innerHTML = '<p class="muted">录像加载失败，请稍后重试。</p>';
        body.classList.remove("hidden");
      } finally {
        button.disabled = false;
      }
    });
  }

  const replayFirst = container.querySelector("#replay-first-btn");
  if (replayFirst && qaList) {
    replayFirst.addEventListener("click", () => {
      const index = Number(replayFirst.dataset.replayTarget);
      const button = qaList.querySelector(`[data-replay="${index}"]`);
      if (!button) {
        return;
      }
      // 回放面板在折叠的题目里，先展开再触发原有的回放逻辑。
      const detail = button.closest("details");
      if (detail) {
        detail.open = true;
      }
      button.scrollIntoView({ behavior: "smooth", block: "center" });
      button.click();
    });
  }

  const printButton = container.querySelector("#print-report");
  if (printButton) {
    printButton.addEventListener("click", () => window.print());
  }

  // 分享：生成只读链接 + 本地二维码；支持复制与撤销。
  const shareButton = container.querySelector("#share-btn");
  const sharePanel = container.querySelector("#share-panel");
  const shareLink = container.querySelector("#share-link");
  const shareQr = container.querySelector("#share-qrcode");
  const shareExpiry = container.querySelector("#share-expiry");
  let shareFullUrl = "";
  if (shareButton && sharePanel) {
    shareButton.addEventListener("click", async () => {
      if (!sharePanel.classList.contains("hidden")) {
        sharePanel.classList.add("hidden");
        return;
      }
      if (!beginReportAction(container)) {
        return;
      }
      setBusy(shareButton, true, "生成中…");
      setNotice(container.querySelector("#report-notice"), "");
      try {
        const share = await createShare(id);
        shareFullUrl = `${window.location.origin}${window.location.pathname}${share.url}`;
        shareLink.value = shareFullUrl;
        try {
          shareQr.innerHTML = toSvg(shareFullUrl, 168);
        } catch (_error) {
          shareQr.innerHTML = '<p class="muted">二维码生成失败，请直接复制链接。</p>';
        }
        shareExpiry.textContent = `有效期至 ${formatDate(share.expires_at)}，过期后链接自动失效。${share.reused ? "（复用未过期的既有链接）" : ""}`;
        sharePanel.classList.remove("hidden");
      } catch (error) {
        setNotice(container.querySelector("#report-notice"), error.message);
      } finally {
        setBusy(shareButton, false);
        endReportAction();
      }
    });
    container.querySelector("#share-close").addEventListener("click", () => {
      sharePanel.classList.add("hidden");
    });
    container.querySelector("#share-copy").addEventListener("click", async () => {
      const text = shareLink.value || shareFullUrl;
      let ok = false;
      try {
        await navigator.clipboard.writeText(text);
        ok = true;
      } catch (_error) {
        // 剪贴板 API 不可用（非安全上下文等）时回退到选中复制。
        shareLink.focus();
        shareLink.select();
        try {
          ok = document.execCommand("copy");
        } catch (_err) {
          ok = false;
        }
      }
      setNotice(
        container.querySelector("#report-notice"),
        ok ? "链接已复制" : "复制失败，请手动选择链接复制",
        ok ? "success" : "error",
      );
    });
    container.querySelector("#share-revoke").addEventListener("click", async () => {
      if (!window.confirm("确认撤销分享？撤销后该链接将立即失效。")) {
        return;
      }
      const revokeButton = container.querySelector("#share-revoke");
      if (!beginReportAction(container)) {
        return;
      }
      setBusy(revokeButton, true, "撤销中…");
      setNotice(container.querySelector("#report-notice"), "");
      try {
        await revokeShare(id);
        sharePanel.classList.add("hidden");
        shareFullUrl = "";
        shareLink.value = "";
        setNotice(container.querySelector("#report-notice"), "分享已撤销", "success");
      } catch (error) {
        setNotice(container.querySelector("#report-notice"), error.message);
        setBusy(revokeButton, false);
      } finally {
        endReportAction();
      }
    });
  }

  // 满意度星级：1–5 可选，可清除留空；提交时随反馈一并带上。
  let satisfaction = null;
  const starRow = container.querySelector("#satisfaction-stars");
  if (starRow) {
    const paintStars = () => {
      starRow.querySelectorAll("[data-star]").forEach((button) => {
        button.classList.toggle(
          "star-on",
          satisfaction !== null && Number(button.dataset.star) <= satisfaction,
        );
      });
    };
    starRow.querySelectorAll("[data-star]").forEach((button) => {
      button.addEventListener("click", () => {
        const value = Number(button.dataset.star);
        satisfaction = satisfaction === value ? null : value;
        paintStars();
      });
    });
    container.querySelector("#satisfaction-clear").addEventListener("click", () => {
      satisfaction = null;
      paintStars();
    });
  }

  const regenButton = container.querySelector("#regenerate-btn");
  if (regenButton && regen.allowed) {
    regenButton.addEventListener("click", async () => {
      if (!window.confirm("重新生成会替换当前报告，旧版本仍保留。确认继续？")) {
        return;
      }
      if (!beginReportAction(container)) {
        return;
      }
      setBusy(regenButton, true, "生成中…");
      setNotice(container.querySelector("#report-notice"), "");
      try {
        await regenerateReport(id);
        // 改写已完成，重绘期间不必再占着闸门。
        endReportAction();
        await render(container, { id });
      } catch (error) {
        setNotice(container.querySelector("#report-notice"), error.message);
        setBusy(regenButton, false);
      } finally {
        endReportAction();
      }
    });
  }

  // 训练计划打卡：完成后局部刷新该知识点分组的任务状态。
  const trainingBody = container.querySelector("#training-plan-body");
  if (trainingBody) {
    const planGroups = Array.isArray(report.training_plan) ? report.training_plan : [];
    trainingBody.addEventListener("click", async (event) => {
      const button = event.target.closest("[data-plan-done]");
      if (!button) {
        return;
      }
      const planId = Number(button.dataset.planDone);
      setBusy(button, true, "打卡中…");
      setNotice(container.querySelector("#report-notice"), "");
      try {
        const task = await markTrainingDone(planId);
        planGroups.forEach((group) => {
          (group.days || []).forEach((day) => {
            if (Number(day.id) === planId) {
              day.status = 2;
              day.done_at = task && task.done_at ? task.done_at : day.done_at;
            }
          });
        });
        trainingBody.innerHTML = renderTrainingGroups(planGroups);
        setNotice(container.querySelector("#report-notice"), "训练任务已打卡完成", "success");
      } catch (error) {
        setNotice(container.querySelector("#report-notice"), error.message);
        setBusy(button, false);
      }
    });
  }

  const feedbackForm = container.querySelector("#feedback-form");
  if (feedbackForm) {
    feedbackForm.addEventListener("submit", async (event) => {
      event.preventDefault();
      const submitButton = container.querySelector("#feedback-submit");
      const data = new FormData(feedbackForm);
      const categories = data.getAll("category").map(String);
      const message = String(data.get("message") || "").trim();
      if (!beginReportAction(container)) {
        return;
      }
      setBusy(submitButton, true, "提交中…");
      setNotice(container.querySelector("#report-notice"), "");
      try {
        const payload = {
          rating: String(data.get("rating") || "accurate"),
          categories,
          message,
        };
        if (satisfaction !== null) {
          payload.satisfaction = satisfaction;
        }
        await submitReportFeedback(id, payload);
        const list = container.querySelector("#feedback-list");
        if (list) {
          list.innerHTML = renderFeedbackHistory([
            {
              ...payload,
              created_at: new Date().toISOString(),
            },
            ...feedbackItems,
          ]);
        }
        feedbackForm.reset();
        satisfaction = null;
        if (starRow) {
          starRow.querySelectorAll("[data-star]").forEach((button) => button.classList.remove("star-on"));
        }
        setNotice(container.querySelector("#report-notice"), "反馈已提交，感谢你的建议", "success");
      } catch (error) {
        setNotice(container.querySelector("#report-notice"), error.message);
      } finally {
        setBusy(submitButton, false);
        endReportAction();
      }
    });
  }
}

const FEEDBACK_RATING_LABELS = {
  accurate: "准确",
  partly: "基本准确",
  inaccurate: "不准确",
};
const FEEDBACK_CATEGORY_LABELS = {
  score_high: "评分偏高",
  score_low: "评分偏低",
  suggestion_vague: "建议不具体",
  question_irrelevant: "题目不相关",
  other: "其他",
};

function renderFeedbackHistory(items) {
  const list = Array.isArray(items) ? items : [];
  if (!list.length) {
    return '<p class="muted">还没有反馈记录。</p>';
  }
  return `
    <p class="label">已提交反馈</p>
    <ul class="plain-list">
      ${list
        .map((item) => {
          const rating = FEEDBACK_RATING_LABELS[item.rating] || item.rating || "";
          const categories = (item.categories || [])
            .map((key) => FEEDBACK_CATEGORY_LABELS[key] || key)
            .filter(Boolean);
          const stars = Number(item.satisfaction);
          const starsText =
            Number.isInteger(stars) && stars >= 1 && stars <= 5
              ? ` · 满意度 <span class="star-on">${esc("★".repeat(stars))}</span>`
              : "";
          return `<li>${esc(rating)}${starsText}${categories.length ? ` · ${esc(categories.join("、"))}` : ""}${item.message ? `：${esc(item.message)}` : ""}</li>`;
        })
        .join("")}
    </ul>
  `;
}
