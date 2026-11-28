import { createInterview } from "../api.js";
import {
  SCREENING_VERDICTS,
  clamp,
  esc,
  formatDate,
  loadStoredScreening,
  navigate,
  setBusy,
  setNotice,
} from "../utils.js";

const RING_RADIUS = 58;
const RING_LENGTH = 2 * Math.PI * RING_RADIUS;

function listOf(value) {
  return Array.isArray(value) ? value.filter(Boolean) : [];
}

function renderRing(score, tone) {
  const percent = clamp(score, 0, 100);
  const offset = RING_LENGTH * (1 - percent / 100);
  return `
    <div class="score-ring ring-${esc(tone)}">
      <svg viewBox="0 0 140 140" role="img" aria-label="匹配分 ${esc(score)}">
        <circle class="ring-track" cx="70" cy="70" r="${RING_RADIUS}"></circle>
        <circle class="ring-fill" cx="70" cy="70" r="${RING_RADIUS}" stroke-dasharray="${RING_LENGTH.toFixed(2)}" stroke-dashoffset="${offset.toFixed(2)}"></circle>
      </svg>
      <div class="score-ring-center">
        <span class="score-big">${esc(score)}</span>
        <span class="score-unit">匹配分 / 100</span>
      </div>
    </div>
  `;
}

function renderSkills(items, tone, emptyText) {
  const list = listOf(items);
  if (!list.length) {
    return `<span class="muted">${esc(emptyText)}</span>`;
  }
  return list
    .map((item) => `<span class="tag tag-${tone}">${esc(item)}</span>`)
    .join("");
}

function renderDetails(details) {
  const list = Array.isArray(details) ? details.filter(Boolean) : [];
  if (!list.length) {
    return '<p class="muted">暂无维度明细</p>';
  }
  return list
    .map((item) => {
      const score = Number(item.score);
      const max = Number(item.max);
      const percent = max > 0 && Number.isFinite(score) ? clamp((score / max) * 100, 0, 100) : 0;
      return `
        <div class="bar-row">
          <div class="bar-top">
            <span>${esc(item.name || "未命名维度")}</span>
            <span class="bar-value">${esc(Number.isFinite(score) ? score : 0)} / ${esc(Number.isFinite(max) ? max : "—")}</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width: ${percent.toFixed(1)}%"></div></div>
          ${item.note ? `<p class="bar-note">${esc(item.note)}</p>` : ""}
        </div>
      `;
    })
    .join("");
}

export async function render(container) {
  const stored = loadStoredScreening();
  if (!stored) {
    container.innerHTML = `
      <section class="page">
        <div class="empty-state">
          <div class="empty-title">请先上传简历并生成筛选报告</div>
          <p class="empty-text">筛选报告保存在当前会话中。请先上传简历、填写岗位 JD，再点击「生成筛选报告」。</p>
          <div class="actions">
            <button id="screening-go-upload" type="button" class="btn btn-primary">返回上传页</button>
          </div>
        </div>
      </section>
    `;
    const backButton = container.querySelector("#screening-go-upload");
    if (backButton) {
      backButton.addEventListener("click", () => navigate("#/upload"));
    }
    return;
  }

  const result = stored.result || {};
  const resume = stored.resume || {};
  const resumeId = resume.id ?? result.resume_id;
  const jobTitle = result.job_title || "";
  const jdText = result.jd_text || "";
  const score = Math.round(Number(result.score) || 0);
  const verdict = SCREENING_VERDICTS[result.verdict] || { label: result.verdict || "未知", tone: "hold" };
  const matchedSkills = listOf(result.matched_skills);
  const missingSkills = listOf(result.missing_skills);
  const risks = listOf(result.risks);
  const summary = result.summary || "暂无结论摘要";
  const details = Array.isArray(result.details) ? result.details : [];
  const engineLabel = result.engine === "llm" ? "LLM 生成" : "规则引擎";
  const filename = resume.filename || "上次上传的简历";
  const createdAt = formatDate(result.created_at || stored.saved_at);

  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>筛选报告</h1>
          <p class="page-sub">基于简历与岗位 JD 的量化匹配结论，确认后即可开始模拟面试。</p>
        </div>
        <div class="actions">
          <a class="btn btn-secondary" href="#/upload">重新上传</a>
        </div>
      </div>

      <div id="screening-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <div class="score-panel">
          ${renderRing(score, verdict.tone)}
          <div class="score-side">
            <div class="report-meta">
              <span class="badge verdict-${esc(verdict.tone)}">${esc(verdict.label)}</span>
              <span class="badge badge-neutral">${esc(engineLabel)}</span>
            </div>
            <h2>${esc(jobTitle || "未填写岗位名称")}</h2>
            <p class="summary-text">${esc(summary)}</p>
            <p class="muted">简历：${esc(filename)} · 生成时间：${esc(createdAt)}</p>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">技能匹配</h2>
            <p class="muted">命中 ${matchedSkills.length} 项 · 缺失 ${missingSkills.length} 项</p>
          </div>
        </div>
        <div class="split-grid">
          <div class="pill-block">
            <p class="section-title">命中技能</p>
            <div class="tag-list">${renderSkills(matchedSkills, "matched", "暂无命中技能")}</div>
          </div>
          <div class="pill-block">
            <p class="section-title">缺失技能</p>
            <div class="tag-list">${renderSkills(missingSkills, "missing", "暂无缺失技能")}</div>
          </div>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">风险点</h2>
            <p class="muted">共 ${risks.length} 项需要留意</p>
          </div>
        </div>
        ${risks.length
          ? `<ul class="risk-list">${risks.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`
          : '<p class="muted">未发现明显风险点。</p>'}
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">维度明细</h2>
            <p class="muted">各维度得分与计算说明</p>
          </div>
        </div>
        <div>${renderDetails(details)}</div>
      </div>

      <div class="actions">
        <label class="label" for="screening-mode" style="margin: 0;">面试模式</label>
        <select id="screening-mode" aria-label="面试模式">
          <option value="normal">常规面试</option>
          <option value="stress">压力面试（困难题 + 连续追问）</option>
        </select>
        <button id="screening-start" type="button" class="btn btn-primary">开始面试</button>
        <a class="btn btn-secondary" href="#/history">查看历史记录</a>
      </div>
    </section>
  `;

  const notice = container.querySelector("#screening-notice");
  const startButton = container.querySelector("#screening-start");

  startButton.addEventListener("click", async () => {
    if (!resumeId) {
      setNotice(notice, "简历信息缺失，请重新上传简历后再开始面试");
      return;
    }
    setBusy(startButton, true, "创建面试中…");
    setNotice(notice, "");
    try {
      const modeSelect = container.querySelector("#screening-mode");
      const created = await createInterview({
        resume_id: resumeId,
        job_title: jobTitle,
        jd_text: jdText,
        question_count: 6,
        mode: modeSelect ? modeSelect.value : "normal",
      });
      navigate(`#/interview/${created.interview_id}`);
    } catch (error) {
      setNotice(notice, error.message);
      setBusy(startButton, false);
    }
  });
}
