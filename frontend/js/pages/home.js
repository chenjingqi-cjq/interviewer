import {
  listInterviews,
  listResumes,
  listTraining,
  listWeakPoints,
  markTrainingDone,
} from "../api.js";
import {
  HIRE_VERDICTS,
  esc,
  formatDate,
  navigate,
  saveInterviewPreset,
  setNotice,
} from "../utils.js";

function scoreTone(score) {
  if (score >= 75) {
    return "pass";
  }
  if (score >= 60) {
    return "hold";
  }
  return "reject";
}

function renderEntryCards(ongoing) {
  let continueCard;
  if (ongoing && ongoing.status === "expired") {
    // 已过期：隐藏继续入口；已生成报告则替换为「查看报告」，否则不显示入口。
    const hasReport = Number(ongoing.answered_count) > 0;
    continueCard = hasReport
      ? `
      <button type="button" class="entry-card" data-action="view-report" data-id="${esc(ongoing.id)}">
        <span class="entry-kind">上次面试已过期</span>
        <strong class="entry-title">${esc(ongoing.job_title || "未命名岗位")}</strong>
        <span class="entry-desc">超过 24 小时未活动，已按已答题目自动收尾 · ${esc(formatDate(ongoing.created_at))}</span>
        <span class="entry-link">查看报告 →</span>
      </button>`
      : "";
  } else if (ongoing) {
    continueCard = `
      <button type="button" class="entry-card" data-action="continue" data-id="${esc(ongoing.id)}">
        <span class="entry-kind">继续上次面试</span>
        <strong class="entry-title">${esc(ongoing.job_title || "未命名岗位")}</strong>
        <span class="entry-desc">${esc(ongoing.mode_label || "")} · 第 ${esc(ongoing.current_index)} / ${esc(ongoing.question_total)} 题 · ${esc(formatDate(ongoing.created_at))}</span>
        <span class="entry-link">继续作答 →</span>
      </button>`;
  } else {
    continueCard = `
      <div class="entry-card entry-card-disabled">
        <span class="entry-kind">继续上次面试</span>
        <strong class="entry-title">暂无进行中的面试</strong>
        <span class="entry-desc">开始一场面试后，中途退出可在 24 小时内回来继续。</span>
      </div>`;
  }

  return `
    <div class="entry-grid">
      <button type="button" class="entry-card" data-action="by-job">
        <span class="entry-kind">按岗位面试</span>
        <strong class="entry-title">选定岗位，直接开练</strong>
        <span class="entry-desc">从常用岗位或岗位模板开始，系统按岗位方向抽题。</span>
        <span class="entry-link">去新建面试 →</span>
      </button>
      <button type="button" class="entry-card" data-action="by-jd">
        <span class="entry-kind">按 JD 面试</span>
        <strong class="entry-title">粘贴真实 JD</strong>
        <span class="entry-desc">把招聘网站上的 JD 贴进来，题目与报告围绕该 JD 生成。</span>
        <span class="entry-link">输入 JD →</span>
      </button>
      <button type="button" class="entry-card" data-action="practice">
        <span class="entry-kind">专项练习</span>
        <strong class="entry-title">自选题量与时长</strong>
        <span class="entry-desc">5–12 题、10 / 20 / 35 分钟，集中练薄弱环节。</span>
        <span class="entry-link">开始专项练习 →</span>
      </button>
      <button type="button" class="entry-card" data-action="resume-check">
        <span class="entry-kind">简历诊断</span>
        <strong class="entry-title">先看简历再练面试</strong>
        <span class="entry-desc">上传简历生成诊断报告，再按薄弱项针对性面试。</span>
        <span class="entry-link">去诊断简历 →</span>
      </button>
      ${continueCard}
    </div>
  `;
}

function renderRecent(recent) {
  if (!recent.length) {
    return `
      <div class="empty-state">
        <div class="empty-title">还没有已完成的面试</div>
        <p class="empty-text">完成第一场模拟面试后，这里会展示得分与复盘入口。</p>
        <div class="actions"><a class="btn btn-primary" href="#/upload">开始第一场</a></div>
      </div>`;
  }
  const latest = recent[0];
  const score = Math.round(Number(latest.total_score) || 0);
  const verdict = HIRE_VERDICTS[latest.hire_verdict] || null;
  return `
    <div class="home-score">
      <div class="home-score-main">
        <span class="home-score-value">${esc(score)}<small>分</small></span>
        <div class="badge-row">
          <span class="badge verdict-${esc(scoreTone(score))}">${esc(latest.mode_label || "面试")}</span>
          ${verdict ? `<span class="badge verdict-${esc(verdict.tone)}">${esc(verdict.label)}</span>` : ""}
        </div>
        <p class="field-hint">${esc(latest.job_title || "未命名岗位")} · ${esc(formatDate(latest.created_at))}</p>
      </div>
      <div class="actions">
        <a class="btn btn-secondary btn-small" href="#/report/${esc(latest.id)}">查看最近报告</a>
      </div>
    </div>
    <div class="recent-list">
      ${recent
        .slice(0, 3)
        .map((item) => {
          const value = Math.round(Number(item.total_score) || 0);
          return `
            <a class="recent-row" href="#/report/${esc(item.id)}">
              <span>${esc(item.job_title || "未命名岗位")}</span>
              <span class="muted">${esc(formatDate(item.created_at))}</span>
              <span class="badge verdict-${esc(scoreTone(value))}">${esc(value)} 分</span>
            </a>`;
        })
        .join("")}
    </div>
  `;
}

function renderWeak(items) {
  if (!items.length) {
    return '<p class="muted">完成 2–3 次面试后，会自动汇总薄弱知识点与变化。</p>';
  }
  return `<div class="knowledge-list">${items
    .map((item) => {
      const score = Math.round(Number(item.score) || 0);
      return `
        <div class="knowledge-row">
          <div class="knowledge-top">
            <span>${esc(item.name)}</span>
            <span class="badge ${score < 60 ? "verdict-reject" : score < 80 ? "verdict-hold" : "verdict-pass"}">${esc(item.level)} ${esc(score)} 分</span>
          </div>
          <div class="bar-track"><div class="bar-fill" style="width: ${Math.max(0, Math.min(100, score))}%"></div></div>
        </div>`;
    })
    .join("")}</div>`;
}

// 今日训练任务：7 天计划按生成日期逐日解锁，「今日待打卡」与「累计待完成」是两个数。
function renderTraining(data) {
  const pending = Number(data.pending) || 0;
  const total = Number(data.total) || 0;
  const rate = Number(data.completion_rate) || 0;
  const today = Array.isArray(data.today) ? data.today.filter(Boolean) : [];
  const summary = `<p class="field-hint training-summary">今日待打卡 ${today.length} 项 · 累计待完成 ${pending} / ${total} 项 · 完成度 ${rate}%</p>`;
  if (!total) {
    return `${summary}<p class="muted">暂无训练任务：完成一场面试并生成报告后，会按薄弱知识点自动生成 7 天训练计划。</p>`;
  }
  if (!today.length) {
    const note = pending
      ? `今日任务已全部打卡，剩余 ${pending} 项会随后续几天陆续解锁。`
      : "本周期训练任务已全部完成，可以再做一场面试检验薄弱点是否收敛。";
    return `${summary}<p class="muted">${note}</p>`;
  }
  return `${summary}<div class="training-today-list">${today
    .map(
      (task) => `
      <div class="training-today">
        <div class="training-task">
          <span class="tag tag-neutral">${esc(task.knowledge_point)}</span>
          <span class="badge badge-ongoing">第 ${esc(task.day_index)} 天</span>
          <p>${esc(task.task_text)}</p>
        </div>
        <button type="button" class="btn btn-primary btn-small" data-plan-done="${esc(task.id)}">完成打卡</button>
      </div>`,
    )
    .join("")}</div>`;
}

export async function render(container) {
  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>首页</h1>
          <p class="page-sub">从一次模拟面试开始：选岗位或粘贴 JD，练完立刻拿到六维报告。</p>
        </div>
        <div class="actions">
          <a class="btn btn-primary" href="#/upload">上传新简历</a>
          <a class="btn btn-secondary" href="#/history">历史记录</a>
        </div>
      </div>

      <div id="home-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">面试入口</h2>
            <p class="muted">四种入口都可在上传页确认面试蓝图后再开始。</p>
          </div>
        </div>
        <div id="home-entries"><p class="muted">加载中…</p></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">最近战绩</h2>
            <p class="muted">按完成时间倒序，展示最近一次得分与最近三场面试。</p>
          </div>
        </div>
        <div id="home-recent"><p class="muted">加载中…</p></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">今日训练任务</h2>
            <p class="muted">来自面试报告的 7 天训练计划，完成一项打一次卡。</p>
          </div>
        </div>
        <div id="home-training"><p class="muted">加载中…</p></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">薄弱知识点</h2>
            <p class="muted">跨全部已完成面试汇总，分数越低越优先补齐。</p>
          </div>
        </div>
        <div id="home-weak"><p class="muted">加载中…</p></div>
      </div>
    </section>
  `;

  const refs = {
    notice: container.querySelector("#home-notice"),
    entries: container.querySelector("#home-entries"),
    recent: container.querySelector("#home-recent"),
    training: container.querySelector("#home-training"),
    weak: container.querySelector("#home-weak"),
  };

  const [finished, ongoing, resumes, weak, lastDay, training] = await Promise.all([
    listInterviews(1, 10, { status: "finished" }).catch(() => ({ items: [], total: 0 })),
    listInterviews(1, 3, { status: "ongoing" }).catch(() => ({ items: [], total: 0 })),
    listResumes(1, 1).catch(() => ({ total: 0 })),
    listWeakPoints(5).catch(() => ({ items: [] })),
    listInterviews(1, 1, { days: 1 }).catch(() => ({ total: 0 })),
    listTraining().catch(() => ({ pending: 0, total: 0, completion_rate: 0, today: [] })),
  ]);

  const finishedItems = (finished.items || []).filter(
    (item) => item.total_score !== null && item.total_score !== undefined,
  );
  const ongoingItem = (ongoing.items || [])[0] || null;

  refs.entries.innerHTML = renderEntryCards(ongoingItem);
  refs.recent.innerHTML = `
    <div class="stat-grid">
      <div class="stat-card"><span class="stat-label">已完成面试</span><strong class="stat-value">${esc(finished.total || 0)}</strong></div>
      <div class="stat-card"><span class="stat-label">简历数</span><strong class="stat-value">${esc(resumes.total || 0)}</strong></div>
      <div class="stat-card"><span class="stat-label">近 10 次平均分</span><strong class="stat-value">${
        finishedItems.length
          ? esc(
              Math.round(
                finishedItems.reduce((sum, item) => sum + (Number(item.total_score) || 0), 0) /
                  finishedItems.length,
              ),
            )
          : "—"
      }</strong></div>
      <div class="stat-card"><span class="stat-label">24h 内已创建</span><strong class="stat-value">${esc(lastDay.total || 0)}</strong></div>
      <div class="stat-card"><span class="stat-label">今日待打卡训练</span><strong class="stat-value">${esc((training.today || []).length)}</strong></div>
    </div>
    ${renderRecent(finishedItems)}
  `;
  refs.training.innerHTML = renderTraining(training);
  refs.weak.innerHTML = renderWeak((weak.items || []).slice(0, 5));

  // 今日任务打卡：完成后重新拉取训练概览，刷新待完成数与任务列表。
  refs.training.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-plan-done]");
    if (!button) {
      return;
    }
    setNotice(refs.notice, "");
    try {
      await markTrainingDone(Number(button.dataset.planDone));
      setNotice(refs.notice, "训练任务已打卡完成", "success");
      const fresh = await listTraining().catch(() => null);
      if (fresh) {
        refs.training.innerHTML = renderTraining(fresh);
      } else {
        setBusy(button, false);
      }
    } catch (error) {
      setNotice(refs.notice, error.message);
      setBusy(button, false);
    }
  });

  refs.entries.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-action]");
    if (!trigger) {
      return;
    }
    const action = trigger.dataset.action;
    if (action === "by-job") {
      saveInterviewPreset({});
      navigate("#/upload");
      return;
    }
    if (action === "by-jd") {
      saveInterviewPreset({ focus: "jd" });
      navigate("#/upload");
      return;
    }
    if (action === "practice") {
      saveInterviewPreset({ mode: "practice" });
      navigate("#/upload");
      return;
    }
    if (action === "resume-check") {
      navigate("#/upload");
      return;
    }
    if (action === "continue") {
      const id = Number(trigger.dataset.id);
      if (id) {
        navigate(`#/interview/${id}`);
      }
      return;
    }
    if (action === "view-report") {
      const id = Number(trigger.dataset.id);
      if (id) {
        navigate(`#/report/${id}`);
      }
      return;
    }
    setNotice(refs.notice, "该入口暂不可用");
  });
}
