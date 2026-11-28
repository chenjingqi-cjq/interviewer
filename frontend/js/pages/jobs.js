import { getPosition, listPositions } from "../api.js";
import {
  esc,
  formatDate,
  navigate,
  renderTags,
  saveInterviewPreset,
  setNotice,
} from "../utils.js";

const PAGE_SIZE = 12;

const FILTER_FIELDS = [
  { key: "industry", label: "行业", source: "industries" },
  { key: "city", label: "城市", source: "cities" },
  { key: "education", label: "学历", source: "educations" },
  { key: "experience", label: "经验", source: "experiences" },
];

function renderAnalysisBlock(title, content, emptyText) {
  return `
    <div class="analysis-block">
      <p class="label">${esc(title)}</p>
      ${content || `<p class="muted">${esc(emptyText)}</p>`}
    </div>`;
}

function renderAnalysis(analysis) {
  const data = analysis && typeof analysis === "object" ? analysis : {};
  const keywords = Array.isArray(data.keywords) ? data.keywords.filter(Boolean) : [];
  const abilities = Array.isArray(data.core_abilities)
    ? data.core_abilities.filter(Boolean)
    : [];
  const risks = Array.isArray(data.risks) ? data.risks.filter(Boolean) : [];
  return `
    <div class="analysis-grid">
      ${renderAnalysisBlock(
        "岗位关键词",
        keywords.length
          ? `<div class="tag-list">${renderTags(keywords, "neutral", "暂无关键词")}</div>`
          : "",
        "JD 中未识别到明确关键词",
      )}
      ${renderAnalysisBlock(
        "核心能力",
        abilities.length
          ? `<ul class="plain-list">${abilities.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`
          : "",
        "JD 中未识别到明确的任职要求",
      )}
      ${renderAnalysisBlock(
        "风险提示",
        risks.length
          ? `<ul class="plain-list weakness">${risks.map((item) => `<li>${esc(item)}</li>`).join("")}</ul>`
          : "",
        "暂未识别到明显门槛或额外条件",
      )}
    </div>`;
}

function renderPositionCard(item) {
  const skills = Array.isArray(item.skills) ? item.skills.filter(Boolean) : [];
  return `
    <a class="job-card" href="#/jobs/${esc(item.id)}">
      <div class="job-card-head">
        <strong class="job-title">${esc(item.title || "未命名岗位")}</strong>
        <span class="job-company">${esc(item.company || "公司未标注")}</span>
      </div>
      <div class="job-meta">
        <span>${esc(item.city || "城市不限")}</span>
        <span>${esc(item.experience || "经验不限")}</span>
        <span>${esc(item.education || "学历不限")}</span>
        ${item.industry ? `<span class="badge badge-neutral">${esc(item.industry)}</span>` : ""}
      </div>
      <div class="tag-list job-skills">${renderTags(skills.slice(0, 6), "neutral", "未标注技能")}</div>
    </a>`;
}

async function renderDetail(container, id) {
  container.innerHTML = `
    <section class="page">
      <div id="job-detail-notice" class="alert hidden" role="alert"></div>
      <div class="loading">加载中…</div>
    </section>
  `;
  let position;
  try {
    position = await getPosition(id);
  } catch (error) {
    container.innerHTML = `
      <section class="page">
        <div id="job-detail-notice" class="alert hidden" role="alert"></div>
        <div class="empty-state">
          <div class="empty-title">${error.status === 404 ? "岗位不存在或已下架" : "岗位加载失败"}</div>
          <p class="empty-text">${esc(error.message || "请稍后重试")}</p>
          <div class="actions">
            <a class="btn btn-primary" href="#/jobs">返回岗位库</a>
          </div>
        </div>
      </section>
    `;
    return;
  }

  const skills = Array.isArray(position.skills) ? position.skills.filter(Boolean) : [];
  const jdText = position.jd_text || "";
  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>${esc(position.title || "岗位详情")}</h1>
          <p class="page-sub">${esc(position.company || "公司未标注")} · ${esc(position.city || "城市不限")} · ${esc(position.experience || "经验不限")} · ${esc(position.education || "学历不限")}</p>
        </div>
        <div class="actions">
          <a class="btn btn-secondary" href="#/jobs">返回岗位库</a>
          <button id="job-start-interview" type="button" class="btn btn-primary">开始面试</button>
        </div>
      </div>

      <div id="job-detail-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位信息</h2>
            <p class="muted">${position.industry ? `所属行业：${esc(position.industry)}` : "行业未标注"}${position.updated_at ? ` · 更新于 ${esc(formatDate(position.updated_at))}` : ""}</p>
          </div>
        </div>
        <div class="tag-list">${renderTags(skills, "neutral", "未标注技能关键词")}</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位 JD</h2>
            <p class="muted">开始面试后，题目与报告都会围绕这份 JD 生成。</p>
          </div>
        </div>
        <div class="jd-text">${jdText ? esc(jdText) : '<span class="muted">该岗位暂未提供完整 JD。</span>'}</div>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位分析</h2>
            <p class="muted">由 JD 规则提取，仅作准备参考。</p>
          </div>
        </div>
        ${renderAnalysis(position.analysis)}
      </div>

      <div class="card">
        <div class="actions">
          <button id="job-start-interview-bottom" type="button" class="btn btn-primary">开始面试</button>
          <a class="btn btn-secondary" href="#/jobs">再看看其他岗位</a>
        </div>
        <p class="field-hint">点击后会把岗位名称与 JD 带入新建面试页，上传简历即可开始。</p>
      </div>
    </section>
  `;

  const start = () => {
    saveInterviewPreset({ job_title: position.title || "", jd_text: jdText });
    navigate("#/upload");
  };
  const topButton = container.querySelector("#job-start-interview");
  const bottomButton = container.querySelector("#job-start-interview-bottom");
  if (topButton) {
    topButton.addEventListener("click", start);
  }
  if (bottomButton) {
    bottomButton.addEventListener("click", start);
  }
}

function renderList(container) {
  const state = {
    q: "",
    industry: "",
    city: "",
    education: "",
    experience: "",
    page: 1,
  };

  const filterFields = FILTER_FIELDS.map(
    (field) => `
      <div class="field">
        <label class="label" for="jobs-${esc(field.key)}">${esc(field.label)}</label>
        <select id="jobs-${esc(field.key)}" data-filter="${esc(field.key)}">
          <option value="">不限</option>
        </select>
      </div>`,
  ).join("");

  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>岗位库</h1>
          <p class="page-sub">按关键词与条件筛选岗位，查看 JD 与岗位分析，一键带入模拟面试。</p>
        </div>
      </div>

      <div id="jobs-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <form id="jobs-filter-form" class="jobs-filter" novalidate>
          <div class="field jobs-search">
            <label class="label" for="jobs-q">关键词</label>
            <input id="jobs-q" type="search" maxlength="60" placeholder="岗位名称、公司或 JD 关键词">
          </div>
          ${filterFields}
          <div class="actions jobs-filter-actions">
            <button id="jobs-search-btn" type="submit" class="btn btn-primary">搜索</button>
            <button id="jobs-reset-btn" type="button" class="btn btn-secondary">重置</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位列表</h2>
            <p class="muted" id="jobs-summary">加载中…</p>
          </div>
        </div>
        <div id="jobs-list"><p class="muted">加载中…</p></div>
        <div id="jobs-pagination" class="pagination"></div>
      </div>
    </section>
  `;

  const notice = container.querySelector("#jobs-notice");
  const form = container.querySelector("#jobs-filter-form");
  const searchInput = container.querySelector("#jobs-q");
  const listBox = container.querySelector("#jobs-list");
  const summary = container.querySelector("#jobs-summary");
  const pagination = container.querySelector("#jobs-pagination");

  function fillSelects(filters) {
    FILTER_FIELDS.forEach((field) => {
      const select = container.querySelector(`[data-filter="${field.key}"]`);
      if (!select) {
        return;
      }
      const values = Array.isArray(filters && filters[field.source])
        ? filters[field.source]
        : [];
      select.innerHTML =
        '<option value="">不限</option>' +
        values
          .map((value) => `<option value="${esc(value)}">${esc(value)}</option>`)
          .join("");
      const current = state[field.key];
      select.value = values.includes(current) ? current : "";
    });
  }

  function renderPagination(page, total) {
    const pages = Math.max(1, Math.ceil(total / PAGE_SIZE));
    if (pages <= 1) {
      pagination.innerHTML = "";
      return;
    }
    pagination.innerHTML = `
      <button type="button" class="btn btn-secondary btn-small" data-page="${page - 1}" ${page <= 1 ? "disabled" : ""}>上一页</button>
      <span class="page-info">第 ${esc(page)} / ${esc(pages)} 页</span>
      <button type="button" class="btn btn-secondary btn-small" data-page="${page + 1}" ${page >= pages ? "disabled" : ""}>下一页</button>`;
  }

  function renderEmpty() {
    listBox.innerHTML = `
      <div class="empty-state">
        <div class="empty-title">没有匹配的岗位</div>
        <p class="empty-text">试试减少筛选条件，或换一个关键词重新搜索。</p>
        <div class="actions"><button type="button" class="btn btn-secondary btn-small" data-jobs-reset>清空筛选</button></div>
      </div>`;
    pagination.innerHTML = "";
  }

  async function load(page = 1) {
    state.page = page;
    setNotice(notice, "");
    listBox.innerHTML = '<p class="muted">加载中…</p>';
    pagination.innerHTML = "";
    try {
      const data = await listPositions({
        q: state.q,
        industry: state.industry,
        city: state.city,
        education: state.education,
        experience: state.experience,
        page,
        page_size: PAGE_SIZE,
      });
      fillSelects(data.filters || {});
      const items = Array.isArray(data.items) ? data.items : [];
      const total = Number(data.total) || 0;
      summary.textContent = total
        ? `共 ${total} 个岗位，当前第 ${page} 页`
        : "没有匹配的岗位";
      if (!items.length) {
        renderEmpty();
        return;
      }
      listBox.innerHTML = `<div class="job-grid">${items.map(renderPositionCard).join("")}</div>`;
      renderPagination(page, total);
    } catch (error) {
      summary.textContent = "加载失败";
      listBox.innerHTML = `<p class="muted">${esc(error.message || "岗位加载失败")}</p>`;
    }
  }

  function syncFiltersFromInputs() {
    state.q = searchInput.value.trim();
    FILTER_FIELDS.forEach((field) => {
      const select = container.querySelector(`[data-filter="${field.key}"]`);
      state[field.key] = select ? select.value : "";
    });
  }

  function resetFilters() {
    state.q = "";
    state.industry = "";
    state.city = "";
    state.education = "";
    state.experience = "";
    if (searchInput) {
      searchInput.value = "";
    }
    FILTER_FIELDS.forEach((field) => {
      const select = container.querySelector(`[data-filter="${field.key}"]`);
      if (select) {
        select.value = "";
      }
    });
    load(1);
  }

  form.addEventListener("submit", (event) => {
    event.preventDefault();
    syncFiltersFromInputs();
    load(1);
  });

  FILTER_FIELDS.forEach((field) => {
    const select = container.querySelector(`[data-filter="${field.key}"]`);
    if (select) {
      select.addEventListener("change", () => {
        syncFiltersFromInputs();
        load(1);
      });
    }
  });

  container.querySelector("#jobs-reset-btn").addEventListener("click", resetFilters);

  listBox.addEventListener("click", (event) => {
    if (event.target.closest("[data-jobs-reset]")) {
      resetFilters();
    }
  });

  pagination.addEventListener("click", (event) => {
    const button = event.target.closest("[data-page]");
    if (!button || button.disabled) {
      return;
    }
    const page = Number(button.dataset.page);
    if (page > 0) {
      load(page);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  });

  load(1);
}

export async function render(container, params = {}) {
  if (params.id) {
    await renderDetail(container, params.id);
    return;
  }
  renderList(container);
}
