import {
  clearInterviews,
  compareInterviews,
  deleteInterview,
  deleteResume,
  listInterviewJobTitles,
  listInterviews,
  listResumes,
  listScoreTrend,
  listTemplates,
  listWeakPoints,
  screenResume,
} from "../api.js";
import {
  deleteAllRecordings,
  deleteRecordings,
} from "../recordings.js";
import {
  CUSTOM_JOB,
  esc,
  formatDate,
  jobTitleOptions,
  navigate,
  saveInterviewPreset,
  saveScreening,
  setBusy,
  setNotice,
} from "../utils.js";

const PAGE_SIZE = 20;

// 筛选条件和页码原先只活在 render 的局部变量里，去报告页再返回就全丢。
// 存 sessionStorage：同一标签页内可复原，关标签页自然清空。
const HISTORY_VIEW_KEY = "teae-history-view";
const FILTER_STATUS_VALUES = new Set(["", "finished", "ongoing", "expired"]);
const FILTER_SCORE_VALUES = new Set(["", "80-100", "60-79", "0-59"]);
const FILTER_DAYS_VALUES = new Set(["", "7", "30", "90"]);

function readHistoryView() {
  try {
    const raw = sessionStorage.getItem(HISTORY_VIEW_KEY);
    const data = raw ? JSON.parse(raw) : null;
    return data && typeof data === "object" ? data : {};
  } catch (_error) {
    return {};
  }
}

function writeHistoryView(patch) {
  try {
    sessionStorage.setItem(
      HISTORY_VIEW_KEY,
      JSON.stringify({ ...readHistoryView(), ...patch }),
    );
  } catch (_error) {
    // 隐私模式等场景下 sessionStorage 不可用，记不住状态但不影响浏览。
  }
}

function engineLabel(engine) {
  return engine === "llm" ? "LLM" : "规则引擎";
}

function renderPager(state) {
  const totalPages = Math.max(1, state.totalPages);
  return `
    <div class="pager">
      <span class="pager-info">第 ${esc(state.page)} / ${esc(totalPages)} 页 · 共 ${esc(state.total)} 条</span>
      <div class="actions">
        <button type="button" class="btn btn-secondary btn-small" data-page="${state.page - 1}" ${state.page <= 1 ? "disabled" : ""}>上一页</button>
        <button type="button" class="btn btn-secondary btn-small" data-page="${state.page + 1}" ${state.page >= state.totalPages ? "disabled" : ""}>下一页</button>
      </div>
    </div>
  `;
}

let templateCache = [];
// 服务端历史岗位名：筛选框不能只列当前页出现过的岗位。
let jobTitleCache = [];

// 清空与删除会同时改写服务端记录和本地录像，回包后又整块重绘列表；
// 两个动作同时在飞就会出现「删到已删的行报 404」「旧回包把新列表盖回去」。
let historyActionBusy = false;

function setHistoryControlsDisabled(container, disabled) {
  const selector = [
    "#clear-interviews",
    '[data-action="delete"]',
    '[data-action="delete-interview"]',
    "[data-page]",
  ].join(", ");
  container.querySelectorAll(selector).forEach((el) => {
    if (disabled) {
      if (el.disabled) {
        return;
      }
      el.disabled = true;
      el.dataset.historyLocked = "1";
    } else if (el.dataset.historyLocked) {
      delete el.dataset.historyLocked;
      el.disabled = false;
    }
  });
}

function beginHistoryAction(container, notice) {
  if (historyActionBusy) {
    setNotice(notice, "上一个操作还在处理中，请等它完成后再操作。", "warning");
    return false;
  }
  historyActionBusy = true;
  setHistoryControlsDisabled(container, true);
  return true;
}

function endHistoryAction(container) {
  historyActionBusy = false;
  setHistoryControlsDisabled(container, false);
}

function renderResumeItem(item) {
  const parsed = item.parsed || {};
  const name = parsed.name || "未识别姓名";
  const templateOptions = templateCache
    .map((template) => `<option value="${esc(template.id)}">${esc(template.title)}</option>`)
    .join("");
  return `
    <div class="list-item">
      <div class="list-main">
        <div class="list-title">${esc(item.filename || "未命名简历")}</div>
        <div class="list-meta">
          <span class="badge badge-neutral">${esc(String(item.file_type || "").toUpperCase() || "未知格式")}</span>
          <span>${esc(name)}</span>
          <span>${esc(formatDate(item.created_at))}</span>
        </div>
        <p class="list-desc">${esc(item.text_preview || "暂无文本摘要")}</p>
      </div>
      <div class="item-actions">
        <button type="button" class="btn btn-secondary btn-small" data-action="screen-toggle" data-id="${esc(item.id)}">生成筛选报告</button>
        <button type="button" class="btn btn-danger btn-small" data-action="delete" data-id="${esc(item.id)}">删除</button>
      </div>
      <div class="inline-form hidden" data-inline-form="${esc(item.id)}">
        <label class="label" for="job-title-${esc(item.id)}">岗位名称<span class="required-mark" aria-hidden="true">*</span></label>
        <select id="job-title-${esc(item.id)}" data-role="job-title">
          ${jobTitleOptions()}
        </select>
        <input id="job-title-custom-${esc(item.id)}" data-role="job-title-custom" type="text" maxlength="80" placeholder="请输入岗位名称" class="hidden">
        <div class="template-fill">
          <select data-role="template" aria-label="从岗位模板填充 JD">
            <option value="">从岗位模板填充 JD…</option>
            ${templateOptions}
          </select>
        </div>
        <label class="label" for="jd-input-${esc(item.id)}">岗位 JD</label>
        <textarea id="jd-input-${esc(item.id)}" data-role="jd" rows="4" placeholder="可手动填写，或从岗位模板填充"></textarea>
        <div class="actions">
          <button type="button" class="btn btn-primary btn-small" data-action="screen-submit" data-id="${esc(item.id)}">确认生成</button>
          <button type="button" class="btn btn-ghost btn-small" data-action="screen-cancel" data-id="${esc(item.id)}">取消</button>
        </div>
      </div>
    </div>
  `;
}

function renderComparison(data) {
  const left = data.left || {};
  const right = data.right || {};
  const comparison = data.comparison || {};
  const dimensions = comparison.dimensions || [];
  const knowledge = (comparison.knowledge || []).slice(0, 8);
  const delta = Number(comparison.total_delta) || 0;
  const deltaTone = delta > 0 ? "pass" : delta < 0 ? "reject" : "hold";
  const deltaText = delta > 0 ? `+${delta}` : String(delta);

  const dimensionRows = dimensions
    .map((row) => {
      const tone = row.delta > 0 ? "pass" : row.delta < 0 ? "reject" : "hold";
      const sign = row.delta > 0 ? `+${row.delta}` : String(row.delta);
      return `<tr>
        <td>${esc(row.name)}</td>
        <td>${esc(row.left)}</td>
        <td>${esc(row.right)}</td>
        <td><span class="badge verdict-${tone}">${esc(sign)}</span></td>
      </tr>`;
    })
    .join("");

  const knowledgeRows = knowledge
    .map((row) => {
      const leftValue = row.left === null || row.left === undefined ? "—" : row.left;
      const rightValue = row.right === null || row.right === undefined ? "—" : row.right;
      const tone = row.delta > 0 ? "pass" : row.delta < 0 ? "reject" : "hold";
      const sign = row.delta > 0 ? `+${row.delta}` : String(row.delta);
      return `<tr>
        <td>${esc(row.name)}</td>
        <td>${esc(leftValue)}</td>
        <td>${esc(rightValue)}</td>
        <td><span class="badge verdict-${tone}">${esc(sign)}</span></td>
      </tr>`;
    })
    .join("");

  return `
    <div class="compare-result-card">
      <div class="compare-head">
        <div>
          <p class="label">较早面试</p>
          <strong>${esc(left.job_title || "未命名岗位")}</strong>
          <p class="field-hint">${esc(formatDate(left.created_at))} · ${esc(left.mode_label || "")} · ${esc(left.total_score)} 分</p>
        </div>
        <span class="badge verdict-${deltaTone}">总分 ${esc(deltaText)}</span>
        <div>
          <p class="label">较新面试</p>
          <strong>${esc(right.job_title || "未命名岗位")}</strong>
          <p class="field-hint">${esc(formatDate(right.created_at))} · ${esc(right.mode_label || "")} · ${esc(right.total_score)} 分</p>
        </div>
      </div>
      <div class="compare-tables">
        <div>
          <p class="label">六维变化</p>
          <table class="compare-table">
            <thead><tr><th>维度</th><th>较早</th><th>较新</th><th>变化</th></tr></thead>
            <tbody>${dimensionRows || '<tr><td colspan="4">暂无维度数据</td></tr>'}</tbody>
          </table>
        </div>
        <div>
          <p class="label">知识点变化</p>
          <table class="compare-table">
            <thead><tr><th>知识点</th><th>较早</th><th>较新</th><th>变化</th></tr></thead>
            <tbody>${knowledgeRows || '<tr><td colspan="4">暂无知识点数据</td></tr>'}</tbody>
          </table>
        </div>
      </div>
    </div>
  `;
}

function renderInterviewItem(item) {
  const finished = item.status === "finished";
  const expired = item.status === "expired";
  const statusBadge = finished
    ? '<span class="badge badge-finished">已结束</span>'
    : expired
      ? '<span class="badge badge-expired">已过期</span>'
      : '<span class="badge badge-ongoing">进行中</span>';
  const answered = Number(item.answered_count) || 0;
  const total = Number(item.question_total) || 0;
  const hasScore = item.total_score !== null && item.total_score !== undefined;
  const score = hasScore ? Math.round(Number(item.total_score)) : null;
  const tone = score === null ? "hold" : score >= 75 ? "pass" : score >= 60 ? "hold" : "reject";
  return `
    <div class="list-item">
      <div class="list-main">
        <div class="list-title">${esc(item.job_title || "未命名岗位")}</div>
        <div class="list-meta">
          ${statusBadge}
          <span class="badge ${item.mode === "stress" ? "verdict-reject" : "badge-neutral"}">${esc(item.mode_label || (item.mode === "stress" ? "压力面试" : "面试"))}</span>
          ${score === null ? "" : `<span class="badge verdict-${tone}">${esc(score)} 分</span>`}
          <span>${esc(answered)} / ${esc(total)} 题</span>
          <span>${esc(formatDate(item.created_at))}</span>
          <span>引擎：${esc(engineLabel(item.engine))}</span>
        </div>
        <p class="list-desc">${esc(item.jd_text || "未填写岗位 JD")}</p>
      </div>
      <div class="item-actions">
        ${
          finished
            ? `<label class="check-row compare-check"><input type="checkbox" data-compare-id="${esc(item.id)}"> <span>对比</span></label>`
            : ""
        }
        <button type="button" class="btn btn-secondary btn-small" data-action="view" data-id="${esc(item.id)}">查看</button>
        <button type="button" class="btn btn-danger btn-small" data-action="delete-interview" data-id="${esc(item.id)}">删除</button>
      </div>
    </div>
  `;
}

export async function render(container) {
  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>历史记录</h1>
          <p class="page-sub">回看已上传简历与模拟面试，可继续作答或查看报告。</p>
        </div>
        <div class="actions">
          <a class="btn btn-primary" href="#/upload">上传新简历</a>
        </div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">简历</h2>
            <p class="muted">管理已解析的简历，可直接发起筛选或删除。</p>
          </div>
        </div>
        <div id="resume-notice" class="alert hidden" role="alert"></div>
        <div id="resume-list" class="list"></div>
        <div id="resume-pager"></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">面试</h2>
            <p class="muted">查看进行中的面试或已生成的面试报告。</p>
          </div>
          <button id="clear-interviews" type="button" class="btn btn-danger btn-small">清空全部面试记录</button>
        </div>
        <div id="interview-notice" class="alert hidden" role="alert"></div>
        <form id="interview-filter" class="filter-bar">
          <div class="filter-field">
            <label class="label" for="filter-job">岗位</label>
            <input id="filter-job" type="text" list="filter-job-options" placeholder="岗位关键词，可留空">
            <datalist id="filter-job-options"></datalist>
          </div>
          <div class="filter-field">
            <label class="label" for="filter-status">状态</label>
            <select id="filter-status">
              <option value="">全部</option>
              <option value="finished">已结束</option>
              <option value="ongoing">进行中</option>
              <option value="expired">已过期</option>
            </select>
          </div>
          <div class="filter-field">
            <label class="label" for="filter-score">分数区间</label>
            <select id="filter-score">
              <option value="">不限</option>
              <option value="80-100">80–100 分</option>
              <option value="60-79">60–79 分</option>
              <option value="0-59">60 分以下</option>
            </select>
          </div>
          <div class="filter-field">
            <label class="label" for="filter-days">时间</label>
            <select id="filter-days">
              <option value="">不限</option>
              <option value="7">最近 7 天</option>
              <option value="30">最近 30 天</option>
              <option value="90">最近 90 天</option>
            </select>
          </div>
          <div class="actions filter-actions">
            <button type="submit" class="btn btn-primary btn-small">筛选</button>
            <button type="reset" class="btn btn-ghost btn-small">重置</button>
          </div>
        </form>
        <div id="interview-list" class="list"></div>
        <div id="interview-pager"></div>
        <div class="compare-bar">
          <span class="muted">勾选两份已完成报告，查看六维与知识点变化。</span>
          <button id="compare-btn" type="button" class="btn btn-secondary btn-small" disabled>对比选中面试</button>
        </div>
        <div id="compare-result"></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">分数趋势</h2>
            <p class="muted">最近 10 次同岗位（或全部已完成）面试的总分与六维变化。</p>
          </div>
        </div>
        <div id="score-trend"><p class="muted">加载中…</p></div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">薄弱知识点排行</h2>
            <p class="muted">跨全部已完成面试汇总，分数越低越优先补齐；显示最近一次相对最早一次的变化。</p>
          </div>
        </div>
        <div id="weak-points"><p class="muted">加载中…</p></div>
      </div>
    </section>
  `;

  const refs = {
    resumeNotice: container.querySelector("#resume-notice"),
    resumeList: container.querySelector("#resume-list"),
    resumePager: container.querySelector("#resume-pager"),
    interviewNotice: container.querySelector("#interview-notice"),
    interviewList: container.querySelector("#interview-list"),
    interviewPager: container.querySelector("#interview-pager"),
    compareButton: container.querySelector("#compare-btn"),
    compareResult: container.querySelector("#compare-result"),
    weakPoints: container.querySelector("#weak-points"),
    trend: container.querySelector("#score-trend"),
    filterForm: container.querySelector("#interview-filter"),
    filterJob: container.querySelector("#filter-job"),
    filterStatus: container.querySelector("#filter-status"),
    filterScore: container.querySelector("#filter-score"),
    filterDays: container.querySelector("#filter-days"),
    filterJobOptions: container.querySelector("#filter-job-options"),
    clearButton: container.querySelector("#clear-interviews"),
  };

  const savedView = readHistoryView();
  const savedFilters =
    savedView.filters && typeof savedView.filters === "object" ? savedView.filters : {};
  const resumeState = { page: 1, items: [], total: 0, totalPages: 0 };
  const interviewState = { page: 1, items: [], total: 0, totalPages: 0 };
  const interviewFilters = { jobTitle: "", status: "", minScore: "", maxScore: "", days: "" };
  const compareSelection = new Set();

  // 先回填上次的筛选控件，再走一遍 readFilters，保证内存里的条件和界面显示同源。
  refs.filterJob.value = typeof savedFilters.jobTitle === "string" ? savedFilters.jobTitle : "";
  refs.filterStatus.value = FILTER_STATUS_VALUES.has(savedFilters.status) ? savedFilters.status : "";
  refs.filterScore.value = FILTER_SCORE_VALUES.has(savedFilters.score) ? savedFilters.score : "";
  refs.filterDays.value = FILTER_DAYS_VALUES.has(savedFilters.days) ? savedFilters.days : "";
  readFilters();

  function persistFilters() {
    writeHistoryView({
      filters: {
        jobTitle: refs.filterJob.value.trim(),
        status: refs.filterStatus.value,
        score: refs.filterScore.value,
        days: refs.filterDays.value,
      },
    });
  }

  function syncCompareButton() {
    refs.compareButton.disabled = compareSelection.size !== 2;
  }

  function renderWeakPoints(items) {
    const list = Array.isArray(items) ? items : [];
    if (!list.length) {
      return '<p class="muted">暂无足够数据，完成 2–3 次面试后会自动汇总薄弱知识点。</p>';
    }
    return `<div class="knowledge-list">${list
      .map((item) => {
        const score = Number(item.score) || 0;
        const delta = Number(item.delta) || 0;
        const deltaText = delta > 0 ? `+${delta}` : String(delta);
        const deltaClass = delta > 0 ? "delta-up" : delta < 0 ? "delta-down" : "";
        return `
          <div class="knowledge-row">
            <div class="knowledge-top">
              <span>${esc(item.name)}</span>
              <span class="knowledge-top-actions">
                <span class="badge ${score < 60 ? "verdict-reject" : score < 80 ? "verdict-hold" : "verdict-pass"}">${esc(item.level)} ${esc(score)} 分</span>
                <button type="button" class="btn btn-secondary btn-small" data-practice="${esc(item.name)}">专项练习</button>
              </span>
            </div>
            <div class="bar-track"><div class="bar-fill" style="width: ${Math.max(0, Math.min(100, score))}%"></div></div>
            <p class="field-hint">作答 ${esc(item.count)} 次 · 变化 <span class="${deltaClass}">${esc(deltaText)}</span></p>
          </div>`;
      })
      .join("")}</div>`;
  }

  function renderTrend(data) {
    const items = Array.isArray(data.items) ? data.items : [];
    if (!items.length) {
      return '<p class="muted">暂无已完成面试，完成 2 次后即可看到趋势。</p>';
    }
    const width = 320;
    const height = 150;
    const padX = 26;
    const padY = 20;
    const scores = items.map((item) => Math.round(Number(item.total_score) || 0));
    const step = items.length > 1 ? (width - padX * 2) / (items.length - 1) : 0;
    const xFor = (index) => padX + step * index;
    const yFor = (value) => padY + ((100 - value) / 100) * (height - padY * 2);
    const line = scores.map((value, index) => `${xFor(index)},${yFor(value)}`).join(" ");
    const grid = [0, 50, 100]
      .map(
        (value) =>
          `<line class="trend-grid" x1="${padX}" y1="${yFor(value)}" x2="${width - padX}" y2="${yFor(value)}"></line>
           <text class="trend-axis" x="4" y="${yFor(value) + 4}">${value}</text>`,
      )
      .join("");
    const dots = scores
      .map(
        (value, index) => `
          <circle class="trend-dot" cx="${xFor(index)}" cy="${yFor(value)}" r="3"></circle>
          <text class="trend-value" x="${xFor(index)}" y="${yFor(value) - 8}" text-anchor="middle">${value}</text>`,
      )
      .join("");
    const order = items
      .map(
        (item, index) =>
          `<text class="trend-axis" x="${xFor(index)}" y="${height - 4}" text-anchor="middle">${index + 1}</text>`,
      )
      .join("");

    const labels = data.dimension_labels || {};
    const first = items[0].dimension_scores || {};
    const last = items[items.length - 1].dimension_scores || {};
    const dimensionRows = Object.keys(labels)
      .map((key) => {
        const before = Number(first[key]);
        const after = Number(last[key]);
        if (!Number.isFinite(before) || !Number.isFinite(after)) {
          return "";
        }
        const delta = after - before;
        const tone = delta > 0 ? "pass" : delta < 0 ? "reject" : "hold";
        const sign = delta > 0 ? `+${delta}` : String(delta);
        return `<span class="badge verdict-${tone}">${esc(labels[key])} ${esc(sign)}</span>`;
      })
      .join("");

    const spanText =
      items.length > 1
        ? `第 1 次 ${esc(formatDate(items[0].created_at))} → 第 ${items.length} 次 ${esc(formatDate(items[items.length - 1].created_at))}`
        : `仅 1 次记录（${esc(formatDate(items[0].created_at))}）`;

    return `
      <svg class="trend-chart" viewBox="0 0 ${width} ${height}" role="img" aria-label="最近面试总分趋势">
        ${grid}
        ${items.length > 1 ? `<polyline class="trend-line" points="${line}"></polyline>` : ""}
        ${dots}
        ${order}
      </svg>
      <p class="field-hint">${spanText}${data.job_title ? ` · 岗位「${esc(data.job_title)}」` : " · 全部岗位"}</p>
      <p class="label bp-label-gap">六维变化（首次 → 最近）</p>
      <div class="tag-list">${dimensionRows || '<span class="muted">暂无维度数据</span>'}</div>
    `;
  }

  function paintResumes() {
    if (!resumeState.items.length) {
      refs.resumeList.innerHTML = `
        <div class="empty-state">
          <div class="empty-title">暂无简历</div>
          <p class="empty-text">先上传一份简历，就能生成筛选报告并开始模拟面试。</p>
          <div class="actions"><a class="btn btn-primary" href="#/upload">去上传简历</a></div>
        </div>
      `;
      refs.resumePager.innerHTML = "";
      return;
    }
    refs.resumeList.innerHTML = resumeState.items.map((item) => renderResumeItem(item)).join("");
    refs.resumePager.innerHTML = renderPager(resumeState);
  }

  function paintInterviews() {
    if (!interviewState.items.length) {
      refs.interviewList.innerHTML = `
        <div class="empty-state">
          <div class="empty-title">暂无面试记录</div>
          <p class="empty-text">上传简历并生成筛选报告后，即可开始一对一模拟面试。</p>
          <div class="actions"><a class="btn btn-primary" href="#/upload">去新建面试</a></div>
        </div>
      `;
      refs.interviewPager.innerHTML = "";
      return;
    }
    refs.interviewList.innerHTML = interviewState.items
      .map((item) => renderInterviewItem(item))
      .join("");
    refs.interviewPager.innerHTML = renderPager(interviewState);
    compareSelection.forEach((id) => {
      const box = refs.interviewList.querySelector(`[data-compare-id="${id}"]`);
      if (box) {
        box.checked = true;
      } else {
        compareSelection.delete(id);
      }
    });
    syncCompareButton();
  }

  // 列表刷新会并发作答（删除后刷新 + 用户同时翻页），只让最后一次请求的结果落地。
  let resumeToken = 0;
  let interviewToken = 0;

  async function loadResumes(page) {
    const target = Math.max(1, Number(page) || 1);
    setNotice(refs.resumeNotice, "");
    const token = ++resumeToken;
    try {
      const data = await listResumes(target, PAGE_SIZE);
      if (token !== resumeToken) {
        return;
      }
      const items = Array.isArray(data.items) ? data.items : [];
      const lastPage = Math.max(1, Number(data.total_pages) || 1);
      if (!items.length && target > 1 && lastPage < target) {
        // 恢复的页码会因删除或改筛选而越界，按 total_pages 一次收敛，不必逐页回退。
        await loadResumes(lastPage);
        return;
      }
      resumeState.page = Number(data.page) || target;
      writeHistoryView({ resumePage: resumeState.page });
      resumeState.total = Number(data.total) || 0;
      resumeState.totalPages = Number(data.total_pages) || 0;
      resumeState.items = items;
      paintResumes();
    } catch (error) {
      if (token !== resumeToken) {
        return;
      }
      setNotice(refs.resumeNotice, error.message);
      refs.resumeList.innerHTML = "";
      refs.resumePager.innerHTML = "";
    }
  }

  async function loadInterviews(page, options = {}) {
    const target = Math.max(1, Number(page) || 1);
    if (!options.keepNotice) {
      setNotice(refs.interviewNotice, "");
    }
    const token = ++interviewToken;
    try {
      const data = await listInterviews(target, PAGE_SIZE, interviewFilters);
      if (token !== interviewToken) {
        return;
      }
      const items = Array.isArray(data.items) ? data.items : [];
      const lastPage = Math.max(1, Number(data.total_pages) || 1);
      if (!items.length && target > 1 && lastPage < target) {
        await loadInterviews(lastPage, options);
        return;
      }
      interviewState.page = Number(data.page) || target;
      writeHistoryView({ interviewPage: interviewState.page });
      interviewState.total = Number(data.total) || 0;
      interviewState.totalPages = Number(data.total_pages) || 0;
      interviewState.items = items;
      paintInterviews();
      updateJobOptions(items);
    } catch (error) {
      if (token !== interviewToken) {
        return;
      }
      setNotice(refs.interviewNotice, error.message);
      refs.interviewList.innerHTML = "";
      refs.interviewPager.innerHTML = "";
    }
  }

  function updateJobOptions(items) {
    const titles = new Set(jobTitleCache);
    templateCache.forEach((template) => titles.add(template.title));
    items.forEach((item) => {
      if (item.job_title) {
        titles.add(item.job_title);
      }
    });
    refs.filterJobOptions.innerHTML = Array.from(titles)
      .filter((title) => String(title || "").trim())
      .map((title) => `<option value="${esc(title)}"></option>`)
      .join("");
  }

  function readFilters() {
    interviewFilters.jobTitle = refs.filterJob.value.trim();
    interviewFilters.status = refs.filterStatus.value;
    const score = refs.filterScore.value;
    if (score) {
      const [min, max] = score.split("-");
      interviewFilters.minScore = Number(min);
      interviewFilters.maxScore = Number(max);
    } else {
      interviewFilters.minScore = "";
      interviewFilters.maxScore = "";
    }
    interviewFilters.days = refs.filterDays.value;
  }

  async function loadTrend() {
    refs.trend.innerHTML = '<p class="muted">加载中…</p>';
    try {
      const data = await listScoreTrend(interviewFilters.jobTitle, 10);
      refs.trend.innerHTML = renderTrend(data);
    } catch (error) {
      refs.trend.innerHTML = `<p class="muted">${esc(error.message)}</p>`;
    }
  }

  async function loadJobTitles() {
    try {
      const data = await listInterviewJobTitles();
      jobTitleCache = (Array.isArray(data.items) ? data.items : [])
        .map((item) => String(item.job_title || "").trim())
        .filter(Boolean);
      updateJobOptions(interviewState.items);
    } catch (error) {
      jobTitleCache = [];
    }
  }

  async function loadTemplates() {
    try {
      const data = await listTemplates();
      templateCache = Array.isArray(data.items) ? data.items : [];
      updateJobOptions(interviewState.items);
      if (resumeState.items.length) {
        paintResumes();
      }
    } catch (error) {
      templateCache = [];
    }
  }

  async function loadWeakPoints() {
    try {
      const data = await listWeakPoints(6);
      refs.weakPoints.innerHTML = renderWeakPoints(data.items || []);
    } catch (error) {
      refs.weakPoints.innerHTML = `<p class="muted">${esc(error.message)}</p>`;
    }
  }

  // 薄弱知识点一键转专项练习：写入预设（practice + focusKnowledge）后跳转上传页。
  refs.weakPoints.addEventListener("click", (event) => {
    const button = event.target.closest("[data-practice]");
    if (!button) {
      return;
    }
    saveInterviewPreset({
      mode: "practice",
      focusKnowledge: button.dataset.practice,
    });
    navigate("#/upload");
  });

  // 清空全部面试记录：级联删除题目与报告（含训练计划），简历保留。
  refs.clearButton.addEventListener("click", async () => {
    if (
      !window.confirm(
        "将删除全部面试、题目与报告（含训练计划），简历保留。确认清空？",
      )
    ) {
      return;
    }
    if (!beginHistoryAction(container, refs.interviewNotice)) {
      return;
    }
    setBusy(refs.clearButton, true, "清空中…");
    setNotice(refs.interviewNotice, "");
    try {
      const result = await clearInterviews();
      // 面试已从服务端删除，同步清理浏览器里留存的作答录像。
      await deleteAllRecordings();
      compareSelection.clear();
      syncCompareButton();
      refs.compareResult.innerHTML = "";
      setNotice(
        refs.interviewNotice,
        `已清空 ${Number(result.deleted) || 0} 条面试记录，简历已保留`,
        "success",
      );
      // 刷新若顺手清空提示条，这句回执会在同一帧里被抹掉，永远看不见。
      await Promise.all([
        loadInterviews(1, { keepNotice: true }),
        loadJobTitles(),
        loadWeakPoints(),
        loadTrend(),
      ]);
    } catch (error) {
      setNotice(refs.interviewNotice, error.message);
    } finally {
      setBusy(refs.clearButton, false);
      endHistoryAction(container);
    }
  });

  refs.resumePager.addEventListener("click", (event) => {
    const button = event.target.closest("[data-page]");
    if (!button || button.disabled) {
      return;
    }
    loadResumes(Number(button.dataset.page));
  });

  refs.interviewPager.addEventListener("click", (event) => {
    const button = event.target.closest("[data-page]");
    if (!button || button.disabled) {
      return;
    }
    loadInterviews(Number(button.dataset.page));
  });

  refs.resumeList.addEventListener("change", (event) => {
    const templateSelect = event.target.closest("[data-role='template']");
    if (templateSelect) {
      const form = templateSelect.closest("[data-inline-form]");
      const template = templateCache.find(
        (row) => String(row.id) === templateSelect.value,
      );
      if (form && template) {
        const jdInput = form.querySelector("[data-role='jd']");
        if (jdInput) {
          jdInput.value = template.jd_text || "";
        }
        const titleSelect = form.querySelector("[data-role='job-title']");
        const customInput = form.querySelector("[data-role='job-title-custom']");
        const values = Array.from(titleSelect.options).map((option) => option.value);
        if (values.includes(template.title)) {
          titleSelect.value = template.title;
          customInput.value = "";
          customInput.classList.add("hidden");
        } else {
          titleSelect.value = CUSTOM_JOB;
          customInput.value = template.title;
          customInput.classList.remove("hidden");
        }
      }
      return;
    }
    const titleSelect = event.target.closest("[data-role='job-title']");
    if (titleSelect) {
      const form = titleSelect.closest("[data-inline-form]");
      const customInput = form.querySelector("[data-role='job-title-custom']");
      customInput.classList.toggle("hidden", titleSelect.value !== CUSTOM_JOB);
      if (titleSelect.value === CUSTOM_JOB) {
        customInput.focus();
      }
    }
  });

  refs.resumeList.addEventListener("click", async (event) => {
    const trigger = event.target.closest("[data-action]");
    if (!trigger || !refs.resumeList.contains(trigger)) {
      return;
    }
    const id = Number(trigger.dataset.id);
    const action = trigger.dataset.action;
    const item = resumeState.items.find((row) => Number(row.id) === id);

    if (action === "screen-toggle" || action === "screen-cancel") {
      const form = refs.resumeList.querySelector(`[data-inline-form="${id}"]`);
      if (!form) {
        return;
      }
      if (action === "screen-cancel") {
        form.classList.add("hidden");
        return;
      }
      form.classList.toggle("hidden");
      if (!form.classList.contains("hidden")) {
        const textarea = form.querySelector("textarea");
        if (textarea) {
          textarea.focus();
        }
      }
      return;
    }

    if (action === "screen-submit") {
      const form = refs.resumeList.querySelector(`[data-inline-form="${id}"]`);
      const titleSelect = form ? form.querySelector("[data-role='job-title']") : null;
      const customInput = form ? form.querySelector("[data-role='job-title-custom']") : null;
      const textarea = form ? form.querySelector("[data-role='jd']") : null;
      const jobTitle =
        titleSelect && titleSelect.value !== CUSTOM_JOB
          ? titleSelect.value
          : customInput
            ? customInput.value.trim()
            : "";
      const jdText = textarea ? textarea.value.trim() : "";
      if (!jobTitle) {
        setNotice(refs.resumeNotice, "请选择岗位，或填写自定义岗位名称");
        if (customInput) {
          customInput.focus();
        }
        return;
      }
      if (!jdText) {
        setNotice(refs.resumeNotice, "请从岗位模板填充 JD，或直接填写岗位 JD");
        if (textarea) {
          textarea.focus();
        }
        return;
      }
      setBusy(trigger, true, "生成中…");
      setNotice(refs.resumeNotice, "");
      try {
        const result = await screenResume(id, { job_title: jobTitle, jd_text: jdText });
        saveScreening(result, {
          id,
          filename: item ? item.filename : "",
        });
        navigate("#/screening");
      } catch (error) {
        setNotice(refs.resumeNotice, error.message);
        setBusy(trigger, false);
      }
      return;
    }

    if (action === "delete") {
      const filename = item ? item.filename : `#${id}`;
      if (!window.confirm(`确认删除简历「${filename}」？其筛选报告与面试记录会一并删除。`)) {
        return;
      }
      if (!beginHistoryAction(container, refs.resumeNotice)) {
        return;
      }
      setBusy(trigger, true, "删除中…");
      setNotice(refs.resumeNotice, "");
      try {
        await deleteResume(id);
        await Promise.all([
          loadResumes(resumeState.page),
          loadInterviews(interviewState.page),
        ]);
      } catch (error) {
        setNotice(refs.resumeNotice, error.message);
        setBusy(trigger, false);
      } finally {
        endHistoryAction(container);
      }
    }
  });

  refs.interviewList.addEventListener("click", async (event) => {
    const trigger = event.target.closest("[data-action]");
    if (!trigger || !refs.interviewList.contains(trigger)) {
      return;
    }
    const id = Number(trigger.dataset.id);
    const action = trigger.dataset.action;
    const item = interviewState.items.find((row) => Number(row.id) === id);

    if (action === "view") {
      // answered_count 把「跳过」也算作已作答，过期面试据此判定有报告就会点进 404；
      // 服务端列表接口的 report_id 才是「报告到底存不存在」的权威来源。
      const hasReport = Boolean(item && item.report_id);
      navigate(hasReport ? `#/report/${id}` : `#/interview/${id}`);
      return;
    }

    if (action === "delete-interview") {
      const title = item ? item.job_title || `#${id}` : `#${id}`;
      if (!window.confirm(`确认删除面试「${title}」？问答与报告会一并删除。`)) {
        return;
      }
      if (!beginHistoryAction(container, refs.interviewNotice)) {
        return;
      }
      setBusy(trigger, true, "删除中…");
      setNotice(refs.interviewNotice, "");
      try {
        await deleteInterview(id);
        // 同步删除本地录像，避免删除后仍能在本机回放。
        await deleteRecordings(id);
        compareSelection.delete(id);
        await Promise.all([
          loadInterviews(interviewState.page),
          loadJobTitles(),
          loadTrend(),
          loadWeakPoints(),
        ]);
      } catch (error) {
        setNotice(refs.interviewNotice, error.message);
        setBusy(trigger, false);
      } finally {
        endHistoryAction(container);
      }
    }
  });

  refs.interviewList.addEventListener("change", (event) => {
    const box = event.target.closest("[data-compare-id]");
    if (!box) {
      return;
    }
    const id = Number(box.dataset.compareId);
    if (box.checked) {
      if (compareSelection.size >= 2) {
        box.checked = false;
        setNotice(refs.interviewNotice, "最多选择两份已完成报告进行对比");
        return;
      }
      compareSelection.add(id);
    } else {
      compareSelection.delete(id);
    }
    syncCompareButton();
  });

  refs.compareButton.addEventListener("click", async () => {
    const ids = Array.from(compareSelection);
    if (ids.length !== 2) {
      return;
    }
    const rows = ids
      .map((id) => interviewState.items.find((item) => Number(item.id) === id))
      .filter(Boolean)
      .sort((a, b) => String(a.created_at).localeCompare(String(b.created_at)));
    const pair = rows.length === 2 ? rows.map((row) => Number(row.id)) : ids;
    setBusy(refs.compareButton, true, "对比中…");
    refs.compareResult.innerHTML = '<p class="muted">正在生成对比…</p>';
    try {
      const data = await compareInterviews(pair[0], pair[1]);
      refs.compareResult.innerHTML = renderComparison(data);
    } catch (error) {
      refs.compareResult.innerHTML = `<div class="alert alert-error" role="alert">${esc(error.message)}</div>`;
    } finally {
      setBusy(refs.compareButton, false);
    }
  });

  refs.filterForm.addEventListener("submit", (event) => {
    event.preventDefault();
    readFilters();
    persistFilters();
    compareSelection.clear();
    syncCompareButton();
    refs.compareResult.innerHTML = "";
    loadInterviews(1);
    loadTrend();
  });

  refs.filterForm.addEventListener("reset", () => {
    window.setTimeout(() => {
      readFilters();
      persistFilters();
      compareSelection.clear();
      syncCompareButton();
      refs.compareResult.innerHTML = "";
      loadInterviews(1);
      loadTrend();
    }, 0);
  });

  await Promise.all([
    loadTemplates(),
    loadJobTitles(),
    loadResumes(savedView.resumePage),
    loadInterviews(savedView.interviewPage),
    loadWeakPoints(),
    loadTrend(),
  ]);
}
