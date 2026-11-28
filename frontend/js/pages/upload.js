import {
  uploadResume,
  screenResume,
  createInterview,
  previewInterview,
  listInterviews,
  listInterviewJobTitles,
  listTemplates,
  createTemplate,
  updateTemplate,
  deleteTemplate,
} from "../api.js";
import {
  CUSTOM_JOB,
  esc,
  formatDate,
  jobTitleOptions,
  navigate,
  saveScreening,
  renderTags,
  setNotice,
  setBusy,
  takeInterviewPreset,
  videoRetentionLabel,
} from "../utils.js";

const ALLOWED_EXTENSIONS = [".txt", ".md", ".pdf", ".docx"];
const MAX_FILE_SIZE = 5 * 1024 * 1024;

export async function render(container) {
  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>新建面试</h1>
          <p class="page-sub">上传简历并填写岗位 JD，AI 会先给出量化筛选结论，再开始一对一模拟面试。</p>
        </div>
      </div>

      <div id="upload-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <form id="upload-form" class="upload-form" novalidate>
          <p class="label" id="file-label">简历文件<span class="required-mark" aria-hidden="true">*</span></p>
          <div id="dropzone" class="dropzone" tabindex="0" role="button" aria-labelledby="file-label">
            <span class="dropzone-icon" aria-hidden="true">
              <svg viewBox="0 0 24 24" width="22" height="22" focusable="false">
                <path d="M12 16V4m0 0-4 4m4-4 4 4" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"/>
                <path d="M5 16.5v1A2.5 2.5 0 0 0 7.5 20h9a2.5 2.5 0 0 0 2.5-2.5v-1" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>
              </svg>
            </span>
            <p class="dropzone-title">点击选择文件，或将简历拖拽到此处</p>
            <p class="dropzone-hint">支持 .txt / .md / .pdf / .docx，单个文件不超过 5MB</p>
            <p id="file-name" class="file-chip hidden"></p>
          </div>
          <input id="file-input" type="file" accept=".txt,.md,.pdf,.docx" hidden>

          <div class="form-grid">
            <div class="field">
              <label class="label" for="job-title">岗位名称<span class="required-mark" aria-hidden="true">*</span></label>
              <select id="job-title" required aria-required="true">
                <option value="">请选择岗位</option>
                ${jobTitleOptions()}
              </select>
              <input id="job-title-custom" type="text" maxlength="80" placeholder="请输入岗位名称" aria-required="true" class="hidden" list="job-title-history" autocomplete="off">
              <datalist id="job-title-history"></datalist>
              <p id="job-quota-hint" class="field-hint quota-hint hidden"></p>
              <p class="field-hint">面试题库按岗位方向匹配：IT 类题库与水生医学类题库相互独立。</p>
            </div>
          </div>

          <div id="focus-tag" class="focus-tag hidden"></div>

          <div class="field">
            <label class="label" for="jd-text">岗位 JD</label>
            <div class="template-fill">
              <select id="template-picker" aria-label="从模板填充 JD">
                <option value="">从岗位模板填充 JD…</option>
              </select>
            </div>
            <textarea id="jd-text" rows="8" placeholder="粘贴岗位描述，说明职责、必备技能与经验要求"></textarea>
            <p class="field-hint">筛选报告与面试题目都会使用这份 JD；留空仍可直接开始面试。</p>
          </div>

          <div class="actions">
            <button id="upload-btn" type="submit" class="btn btn-primary">上传并解析</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">岗位模板库</h2>
            <p class="muted">常用岗位可存为模板，上传时一键填充 JD。内置模板不可删除。</p>
          </div>
        </div>
        <div id="template-notice" class="alert hidden" role="alert"></div>
        <div id="template-list" class="list"></div>
        <details class="hint" id="template-details">
          <summary id="template-details-summary">新建模板</summary>
          <div class="inline-form">
            <label class="label" for="template-title">模板名称</label>
            <input id="template-title" type="text" maxlength="60" placeholder="例如：后端工程师">
            <label class="label" for="template-jd">模板 JD</label>
            <textarea id="template-jd" rows="5" placeholder="粘贴岗位职责与任职要求"></textarea>
            <div class="actions">
              <button id="template-save" type="button" class="btn btn-primary btn-small">保存模板</button>
              <button id="template-cancel" type="button" class="btn btn-ghost btn-small hidden">取消编辑</button>
            </div>
          </div>
        </details>
      </div>

      <div id="result-section" class="hidden"></div>
    </section>
  `;

  const refs = {
    notice: container.querySelector("#upload-notice"),
    form: container.querySelector("#upload-form"),
    dropzone: container.querySelector("#dropzone"),
    fileInput: container.querySelector("#file-input"),
    fileName: container.querySelector("#file-name"),
    jobTitle: container.querySelector("#job-title"),
    jobTitleCustom: container.querySelector("#job-title-custom"),
    jobTitleHistory: container.querySelector("#job-title-history"),
    jdText: container.querySelector("#jd-text"),
    uploadBtn: container.querySelector("#upload-btn"),
    result: container.querySelector("#result-section"),
    focusTag: container.querySelector("#focus-tag"),
    quotaHint: container.querySelector("#job-quota-hint"),
  };

  let selectedFile = null;
  let uploaded = null;
  let templates = [];
  let editingTemplateId = null;
  let refreshBlueprintFn = null;

  // 读取首页 / 历史页写入的预设（模式 / 是否聚焦 JD / 专项聚焦知识点），一次性消费。
  const sessionPreset = takeInterviewPreset();
  let focusKnowledge =
    typeof sessionPreset.focusKnowledge === "string"
      ? sessionPreset.focusKnowledge.trim()
      : "";
  if (sessionPreset.focus === "jd") {
    refs.jdText.focus();
    refs.jdText.scrollIntoView({ block: "center", behavior: "smooth" });
  }
  if (typeof sessionPreset.job_title === "string" && sessionPreset.job_title.trim()) {
    const wanted = sessionPreset.job_title.trim();
    const option = Array.from(refs.jobTitle.options).find(
      (item) => item.value === wanted,
    );
    if (option) {
      refs.jobTitle.value = wanted;
      refs.jobTitleCustom.classList.add("hidden");
      refs.jobTitleCustom.value = "";
    } else {
      refs.jobTitle.value = CUSTOM_JOB;
      refs.jobTitleCustom.value = wanted;
      refs.jobTitleCustom.classList.remove("hidden");
    }
  }
  if (typeof sessionPreset.jd_text === "string" && sessionPreset.jd_text.trim()) {
    refs.jdText.value = sessionPreset.jd_text;
  }

  const templateRefs = {
    picker: container.querySelector("#template-picker"),
    notice: container.querySelector("#template-notice"),
    list: container.querySelector("#template-list"),
    details: container.querySelector("#template-details"),
    summary: container.querySelector("#template-details-summary"),
    title: container.querySelector("#template-title"),
    jd: container.querySelector("#template-jd"),
    save: container.querySelector("#template-save"),
    cancel: container.querySelector("#template-cancel"),
  };

  function applyTemplate(template) {
    refs.jdText.value = template.jd_text || "";
    const options = Array.from(refs.jobTitle.options).map((option) => option.value);
    if (options.includes(template.title)) {
      refs.jobTitle.value = template.title;
      refs.jobTitleCustom.value = "";
      refs.jobTitleCustom.classList.add("hidden");
    } else {
      refs.jobTitle.value = CUSTOM_JOB;
      refs.jobTitleCustom.value = template.title;
      refs.jobTitleCustom.classList.remove("hidden");
    }
    scheduleQuotaHint();
  }

  function renderTemplatePicker() {
    const current = templateRefs.picker.value;
    templateRefs.picker.innerHTML =
      '<option value="">从岗位模板填充 JD…</option>' +
      templates
        .map(
          (item) =>
            `<option value="${esc(item.id)}">${esc(item.title)}（${esc(item.domain_label || "")}）</option>`,
        )
        .join("");
    templateRefs.picker.value = current;
  }

  function renderTemplateList() {
    if (!templates.length) {
      templateRefs.list.innerHTML = '<p class="muted">暂无模板，可在下方新建。</p>';
      return;
    }
    templateRefs.list.innerHTML = templates
      .map(
        (item) => `
        <div class="list-item">
          <div class="list-main">
            <div class="list-title">${esc(item.title)}</div>
            <div class="list-meta">
              <span class="badge badge-neutral">${esc(item.domain_label || "")}</span>
              ${item.builtin ? '<span class="badge badge-neutral">内置</span>' : ""}
            </div>
            <p class="list-desc">${esc((item.jd_text || "").slice(0, 80))}${(item.jd_text || "").length > 80 ? "…" : ""}</p>
          </div>
          <div class="item-actions">
            <button type="button" class="btn btn-secondary btn-small" data-template-action="fill" data-id="${esc(item.id)}">填充</button>
            <button type="button" class="btn btn-secondary btn-small" data-template-action="edit" data-id="${esc(item.id)}">编辑</button>
            ${
              item.builtin
                ? ""
                : `<button type="button" class="btn btn-danger btn-small" data-template-action="delete" data-id="${esc(item.id)}">删除</button>`
            }
          </div>
        </div>`,
      )
      .join("");
  }

  function resetTemplateForm() {
    editingTemplateId = null;
    templateRefs.title.value = "";
    templateRefs.jd.value = "";
    templateRefs.save.textContent = "保存模板";
    templateRefs.summary.textContent = "新建模板";
    templateRefs.cancel.classList.add("hidden");
  }

  async function loadTemplates() {
    try {
      const data = await listTemplates();
      templates = Array.isArray(data.items) ? data.items : [];
      renderTemplatePicker();
      renderTemplateList();
    } catch (error) {
      setNotice(templateRefs.notice, error.message);
    }
  }

  templateRefs.picker.addEventListener("change", () => {
    const id = Number(templateRefs.picker.value);
    const template = templates.find((item) => Number(item.id) === id);
    if (template) {
      applyTemplate(template);
      setNotice(refs.notice, `已按模板「${template.title}」填充岗位与 JD`, "success");
    }
  });

  templateRefs.save.addEventListener("click", async () => {
    const title = templateRefs.title.value.trim();
    const jd = templateRefs.jd.value.trim();
    if (!title) {
      setNotice(templateRefs.notice, "请填写模板名称");
      templateRefs.title.focus();
      return;
    }
    setBusy(templateRefs.save, true, "保存中…");
    setNotice(templateRefs.notice, "");
    try {
      if (editingTemplateId) {
        await updateTemplate(editingTemplateId, { title, jd_text: jd });
      } else {
        await createTemplate({ title, jd_text: jd });
      }
      resetTemplateForm();
      templateRefs.details.open = false;
      await loadTemplates();
      setNotice(templateRefs.notice, "模板已保存", "success");
    } catch (error) {
      setNotice(templateRefs.notice, error.message);
    } finally {
      setBusy(templateRefs.save, false);
    }
  });

  templateRefs.cancel.addEventListener("click", () => {
    resetTemplateForm();
    templateRefs.details.open = false;
  });

  templateRefs.list.addEventListener("click", async (event) => {
    const trigger = event.target.closest("[data-template-action]");
    if (!trigger) {
      return;
    }
    const id = Number(trigger.dataset.id);
    const template = templates.find((item) => Number(item.id) === id);
    const action = trigger.dataset.templateAction;
    if (!template) {
      return;
    }
    if (action === "fill") {
      applyTemplate(template);
      setNotice(refs.notice, `已按模板「${template.title}」填充岗位与 JD`, "success");
      window.scrollTo({ top: 0, behavior: "smooth" });
      return;
    }
    if (action === "edit") {
      editingTemplateId = id;
      templateRefs.title.value = template.title;
      templateRefs.jd.value = template.jd_text || "";
      templateRefs.save.textContent = "保存修改";
      templateRefs.summary.textContent = `编辑模板：${template.title}`;
      templateRefs.cancel.classList.remove("hidden");
      templateRefs.details.open = true;
      return;
    }
    if (action === "delete") {
      if (!window.confirm(`确认删除模板「${template.title}」？`)) {
        return;
      }
      setBusy(trigger, true, "删除中…");
      setNotice(templateRefs.notice, "");
      try {
        await deleteTemplate(id);
        await loadTemplates();
      } catch (error) {
        setNotice(templateRefs.notice, error.message);
        setBusy(trigger, false);
      }
    }
  });

  loadTemplates();
  loadJobTitleHistory();

  // 自定义岗位名重进页面就没了：用历史面试过的岗位名作候选。
  async function loadJobTitleHistory() {
    try {
      const data = await listInterviewJobTitles();
      const titles = (Array.isArray(data.items) ? data.items : [])
        .map((item) => String(item.job_title || "").trim())
        .filter(Boolean);
      refs.jobTitleHistory.innerHTML = titles
        .map((title) => `<option value="${esc(title)}"></option>`)
        .join("");
    } catch (_error) {
      refs.jobTitleHistory.innerHTML = "";
    }
  }

  function getJobTitle() {
    if (refs.jobTitle.value === CUSTOM_JOB) {
      return refs.jobTitleCustom.value.trim();
    }
    return refs.jobTitle.value.trim();
  }

  function ensureJobTitle() {
    if (getJobTitle()) {
      return true;
    }
    const custom = refs.jobTitle.value === CUSTOM_JOB;
    setNotice(refs.notice, custom ? "请填写自定义岗位名称" : "请选择岗位名称");
    (custom ? refs.jobTitleCustom : refs.jobTitle).focus();
    return false;
  }

  refs.jobTitle.addEventListener("change", () => {
    const custom = refs.jobTitle.value === CUSTOM_JOB;
    refs.jobTitleCustom.classList.toggle("hidden", !custom);
    if (!custom) {
      refs.jobTitleCustom.value = "";
    }
    scheduleQuotaHint();
  });

  // 专项聚焦标签：来自历史页薄弱点入口，可一键清除。
  function renderFocusTag() {
    if (!refs.focusTag) {
      return;
    }
    if (!focusKnowledge) {
      refs.focusTag.innerHTML = "";
      refs.focusTag.classList.add("hidden");
      return;
    }
    refs.focusTag.innerHTML = `
      <span class="focus-chip">
        专项聚焦：${esc(focusKnowledge)}
        <button type="button" class="focus-clear" id="focus-clear" aria-label="清除专项聚焦">✕</button>
      </span>`;
    refs.focusTag.classList.remove("hidden");
  }

  refs.focusTag.addEventListener("click", (event) => {
    if (!event.target.closest("#focus-clear")) {
      return;
    }
    focusKnowledge = "";
    renderFocusTag();
    if (refreshBlueprintFn) {
      refreshBlueprintFn();
    }
  });
  renderFocusTag();

  // 岗位 24h 剩余次数提示（创建前的轻量校验；409 限流时由错误提示兜底）。
  function currentInterviewMode() {
    const modeSelect = refs.result.querySelector("#interview-mode");
    return modeSelect ? modeSelect.value : "";
  }

  function renderQuotaHint(used, mode) {
    if (!refs.quotaHint) {
      return;
    }
    if (!getJobTitle()) {
      refs.quotaHint.classList.add("hidden");
      return;
    }
    if (mode === "practice") {
      refs.quotaHint.textContent = "专项练习不限次数";
      refs.quotaHint.classList.remove("hidden", "quota-warn");
      return;
    }
    const remain = Math.max(0, 3 - used);
    if (remain <= 0) {
      refs.quotaHint.textContent = "今日次数已用完，明日再练或选择专项练习";
      refs.quotaHint.classList.remove("hidden");
      refs.quotaHint.classList.add("quota-warn");
    } else {
      refs.quotaHint.textContent = `该岗位 24h 内剩余 ${remain} 次（已用 ${used}/3）`;
      refs.quotaHint.classList.remove("hidden", "quota-warn");
    }
  }

  async function refreshQuotaHint() {
    const jobTitle = getJobTitle();
    if (!refs.quotaHint) {
      return;
    }
    if (!jobTitle) {
      refs.quotaHint.classList.add("hidden");
      return;
    }
    try {
      const data = await listInterviews(1, 1, { jobTitle, days: 1 });
      renderQuotaHint(Number(data.total) || 0, currentInterviewMode());
    } catch (_error) {
      refs.quotaHint.classList.add("hidden");
    }
  }

  let quotaTimer = null;
  function scheduleQuotaHint() {
    if (quotaTimer) {
      clearTimeout(quotaTimer);
    }
    quotaTimer = setTimeout(refreshQuotaHint, 300);
  }
  refs.jobTitleCustom.addEventListener("input", scheduleQuotaHint);

  function pickFile(file) {
    if (!file) {
      return;
    }
    const name = String(file.name || "").toLowerCase();
    const extension = ALLOWED_EXTENSIONS.find((item) => name.endsWith(item));
    if (!extension) {
      setNotice(refs.notice, "仅支持 .txt、.md、.pdf 或 .docx 格式的简历");
      return;
    }
    if (file.size > MAX_FILE_SIZE) {
      setNotice(refs.notice, "文件大小不能超过 5MB");
      return;
    }
    selectedFile = file;
    refs.fileName.textContent = `${file.name} · ${(file.size / 1024).toFixed(1)} KB`;
    refs.fileName.classList.remove("hidden");
    setNotice(refs.notice, "");
  }

  refs.dropzone.addEventListener("click", () => refs.fileInput.click());
  refs.dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      refs.fileInput.click();
    }
  });
  refs.fileInput.addEventListener("change", () => {
    pickFile(refs.fileInput.files && refs.fileInput.files[0]);
  });
  refs.dropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    refs.dropzone.classList.add("dragover");
  });
  refs.dropzone.addEventListener("dragleave", () => {
    refs.dropzone.classList.remove("dragover");
  });
  refs.dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    refs.dropzone.classList.remove("dragover");
    const file = event.dataTransfer && event.dataTransfer.files
      ? event.dataTransfer.files[0]
      : null;
    pickFile(file);
  });

  refs.form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!selectedFile) {
      setNotice(refs.notice, "请先选择一份简历文件");
      refs.dropzone.focus();
      return;
    }
    if (!ensureJobTitle()) {
      return;
    }

    const formData = new FormData();
    formData.append("file", selectedFile);
    formData.append("job_title", getJobTitle());
    formData.append("jd_text", refs.jdText.value.trim());

    setBusy(refs.uploadBtn, true);
    setNotice(refs.notice, "");
    try {
      const data = await uploadResume(formData);
      uploaded = data;
      renderResult(data);
      setNotice(refs.notice, "简历已解析，请核对下方信息。", "success");
    } catch (error) {
      setNotice(refs.notice, error.message);
    } finally {
      setBusy(refs.uploadBtn, false);
    }
  });

  function renderResult(data) {
    const parsed = data.parsed || {};
    const education = Array.isArray(parsed.education) ? parsed.education : [];
    const work = Array.isArray(parsed.work) ? parsed.work : [];
    const projects = Array.isArray(parsed.projects) ? parsed.projects : [];
    const skills = Array.isArray(parsed.skills) ? parsed.skills : [];

    refs.result.innerHTML = `
      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">解析结果</h2>
            <p class="muted">${esc(data.filename)} · ${esc(String(data.file_type || "").toUpperCase())} · ${formatDate(data.created_at)}</p>
          </div>
          <span class="badge badge-neutral">已解析</span>
        </div>

        <dl class="info-grid">
          <div class="info-item">
            <dt class="info-label">姓名</dt>
            <dd class="info-value">${esc(parsed.name || "未识别")}</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">邮箱</dt>
            <dd class="info-value">${esc(parsed.email || "未识别")}</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">电话</dt>
            <dd class="info-value">${esc(parsed.phone || "未识别")}</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">教育经历</dt>
            <dd class="info-value">${education.length} 段</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">工作经历</dt>
            <dd class="info-value">${work.length} 段</dd>
          </div>
          <div class="info-item">
            <dt class="info-label">项目经历</dt>
            <dd class="info-value">${projects.length} 段</dd>
          </div>
        </dl>

        <div class="section">
          <p class="section-title">技能标签</p>
          <div class="tag-list">${renderTags(skills, "neutral", "未识别到技能标签")}</div>
        </div>

        <div class="section">
          <p class="section-title">简历原文摘要</p>
          <div class="preview-box">${esc(data.text_preview || "无可用文本")}</div>
        </div>

        <div class="section">
          <p class="section-title">面试配置</p>
          <div class="form-grid">
            <div class="field">
              <label class="label" for="interview-mode">面试模式</label>
              <select id="interview-mode">
                <option value="quick">快速（5 题 / 约 10 分钟）</option>
                <option value="standard" selected>标准（8 题 / 约 20 分钟）</option>
                <option value="deep">深度（12 题 / 约 35 分钟）</option>
                <option value="practice">专项练习（自定义题量与时长）</option>
                <option value="stress">压力面试（困难题 + 连续追问）</option>
              </select>
              <p class="field-hint" id="interview-mode-hint">标准模式：8 道题，覆盖动机、项目、技术、协作与问题解决。</p>
            </div>
            <div class="field">
              <label class="label" for="interview-difficulty">难度</label>
              <select id="interview-difficulty">
                <option value="adaptive" selected>自适应（由浅入深）</option>
                <option value="basic">初级</option>
                <option value="mid">中级</option>
                <option value="hard">高级</option>
              </select>
            </div>
            <div class="field hidden" id="practice-count-field">
              <label class="label" for="practice-count">专项题量</label>
              <select id="practice-count">
                <option value="5">5 题</option>
                <option value="6" selected>6 题</option>
                <option value="7">7 题</option>
                <option value="8">8 题</option>
                <option value="9">9 题</option>
                <option value="10">10 题</option>
                <option value="11">11 题</option>
                <option value="12">12 题</option>
              </select>
            </div>
            <div class="field hidden" id="practice-duration-field">
              <label class="label" for="practice-duration">专项时长</label>
              <select id="practice-duration">
                <option value="10" selected>10 分钟</option>
                <option value="20">20 分钟</option>
                <option value="35">35 分钟</option>
              </select>
            </div>
            <div class="field">
              <label class="label" for="interview-voice">面试官音色</label>
              <select id="interview-voice">
                <option value="female_warm" selected>女声 · 温和</option>
                <option value="female_bright">女声 · 明亮</option>
                <option value="male_calm">男声 · 沉稳</option>
                <option value="male_energetic">男声 · 有力</option>
              </select>
            </div>
            <div class="field">
              <label class="label" for="interview-rate">语速</label>
              <select id="interview-rate">
                <option value="0.85">稍慢（0.85x）</option>
                <option value="1" selected>标准（1.0x）</option>
                <option value="1.15">稍快（1.15x）</option>
              </select>
            </div>
            <div class="field">
              <label class="label" for="prep-seconds">每题准备时间</label>
              <select id="prep-seconds">
                <option value="15">15 秒</option>
                <option value="30" selected>30 秒</option>
                <option value="45">45 秒</option>
              </select>
            </div>
            <div class="field">
              <label class="label" for="answer-seconds">单题作答时间</label>
              <select id="answer-seconds">
                <option value="120">2 分钟</option>
                <option value="180" selected>3 分钟</option>
                <option value="300">5 分钟</option>
              </select>
            </div>
            <div class="field">
              <label class="label" for="followup-seconds">追问作答时间</label>
              <select id="followup-seconds">
                <option value="60">60 秒</option>
                <option value="90" selected>90 秒</option>
                <option value="120">120 秒</option>
              </select>
            </div>
          </div>
          <div class="switch-grid">
            <label class="check-row"><input id="opt-subtitles" type="checkbox" checked> <span>显示字幕</span></label>
            <label class="check-row"><input id="opt-dynamic-followup" type="checkbox" checked> <span>动态追问</span></label>
            <label class="check-row"><input id="opt-video-recording" type="checkbox"> <span>开启视频录制</span></label>
            <label class="check-row"><input id="opt-strict-timing" type="checkbox" checked> <span>严格计时（超时自动提交）</span></label>
          </div>
          <p class="field-hint">开启视频录制后，作答录像会上传到本服务器保存并在本机留存副本，保留 <span data-video-retention>${esc(videoRetentionLabel())}</span>后自动清理；关闭严格计时后，超时只提醒、不自动提交。</p>
        </div>

        <div class="section">
          <p class="section-title">面试须知</p>
          <ul class="notice-list" id="interview-notice">
            <li>建议使用 Chrome / Edge，并允许麦克风与摄像头权限；未开启视频录制时，摄像头仅本地预览。</li>
            <li>简历与作答内容保存在部署本产品的服务器数据库中，不会上传或传输给第三方。</li>
            <li>同一道题可重录一次，重录以最后一次提交为准；跳过需二次确认。</li>
            <li>评分由规则引擎与 AI 综合生成，仅用于练习参考，不构成录用结论。</li>
          </ul>
          <label class="check-row check-required"><input id="notice-confirm" type="checkbox"> <span>我已阅读并同意以上须知</span></label>
        </div>

        <div class="section">
          <div class="card-head">
            <p class="section-title">面试蓝图预览</p>
            <button id="preview-refresh" type="button" class="btn btn-ghost btn-small">刷新预览</button>
          </div>
          <div id="blueprint-body" class="blueprint-body">
            <p class="muted">正在生成面试蓝图…</p>
          </div>
          <p class="field-hint">预览与创建使用同一套题目规划；确认后才创建面试记录。</p>
        </div>

        <div class="actions" style="margin-top: 20px;">
          <button id="screen-btn" type="button" class="btn btn-primary">生成筛选报告</button>
          <button id="interview-btn" type="button" class="btn btn-secondary" disabled>确认并开始面试</button>
        </div>
        <p class="field-hint" style="margin-top: 10px;">筛选与面试都会使用上方填写的岗位名称与 JD，可在提交前修改。</p>
      </div>
    `;
    refs.result.classList.remove("hidden");

    const screenBtn = refs.result.querySelector("#screen-btn");
    const interviewBtn = refs.result.querySelector("#interview-btn");
    const previewRefresh = refs.result.querySelector("#preview-refresh");
    const blueprintBody = refs.result.querySelector("#blueprint-body");
    const noticeConfirm = refs.result.querySelector("#notice-confirm");
    const noticeList = refs.result.querySelector("#interview-notice");
    const modeSelect = refs.result.querySelector("#interview-mode");
    const modeHint = refs.result.querySelector("#interview-mode-hint");
    const difficultySelect = refs.result.querySelector("#interview-difficulty");
    const practiceCountField = refs.result.querySelector("#practice-count-field");
    const practiceDurationField = refs.result.querySelector("#practice-duration-field");
    const practiceCount = refs.result.querySelector("#practice-count");
    const practiceDuration = refs.result.querySelector("#practice-duration");
    const voiceSelect = refs.result.querySelector("#interview-voice");
    const rateSelect = refs.result.querySelector("#interview-rate");
    const prepSelect = refs.result.querySelector("#prep-seconds");
    const answerSelect = refs.result.querySelector("#answer-seconds");
    const followupSelect = refs.result.querySelector("#followup-seconds");
    const subtitlesOpt = refs.result.querySelector("#opt-subtitles");
    const dynamicOpt = refs.result.querySelector("#opt-dynamic-followup");
    const videoOpt = refs.result.querySelector("#opt-video-recording");
    const strictOpt = refs.result.querySelector("#opt-strict-timing");

    const MODE_PRESETS = {
      quick: { count: 5, duration: 10, hint: "快速模式：5 道核心题，适合时间有限的初筛练习。" },
      standard: { count: 8, duration: 20, hint: "标准模式：8 道题，覆盖动机、项目、技术、协作与问题解决。" },
      deep: { count: 12, duration: 35, hint: "深度模式：12 道题，覆盖面更广，适合完整模拟。" },
      practice: { count: 6, duration: 10, hint: "专项练习：自定义题量（5–12）与时长（10 / 20 / 35 分钟）。" },
      stress: { count: 8, duration: 20, hint: "压力面试：困难题为主，弱项会触发连续追问。" },
    };
    const DIFFICULTY_LABELS = {
      adaptive: "自适应",
      basic: "初级",
      mid: "中级",
      hard: "高级",
    };
    const VOICE_LABELS = {
      female_warm: "女声 · 温和",
      female_bright: "女声 · 明亮",
      male_calm: "男声 · 沉稳",
      male_energetic: "男声 · 有力",
    };

    let previewReady = false;
    let previewToken = 0;
    let previewTimer = null;

    const syncModeFields = () => {
      const mode = modeSelect.value;
      const preset = MODE_PRESETS[mode] || MODE_PRESETS.standard;
      const isPractice = mode === "practice";
      practiceCountField.classList.toggle("hidden", !isPractice);
      practiceDurationField.classList.toggle("hidden", !isPractice);
      modeHint.textContent = preset.hint;
    };

    const syncInterviewButton = () => {
      interviewBtn.disabled = !previewReady || !noticeConfirm.checked;
    };

    const collectSettings = () => ({
      voice: voiceSelect.value,
      rate: Number(rateSelect.value),
      subtitles: subtitlesOpt.checked,
      dynamic_followup: dynamicOpt.checked,
      video_recording: videoOpt.checked,
      strict_timing: strictOpt.checked,
      prep_seconds: Number(prepSelect.value),
      answer_seconds: Number(answerSelect.value),
      followup_seconds: Number(followupSelect.value),
    });

    const buildPayload = (confirmNotice) => {
      const mode = modeSelect.value;
      const preset = MODE_PRESETS[mode] || MODE_PRESETS.standard;
      const isPractice = mode === "practice";
      const payload = {
        resume_id: uploaded.id,
        job_title: getJobTitle(),
        jd_text: refs.jdText.value.trim(),
        mode,
        difficulty: difficultySelect.value,
        question_count: isPractice ? Number(practiceCount.value) : preset.count,
        duration_minutes: isPractice ? Number(practiceDuration.value) : preset.duration,
        settings: collectSettings(),
        confirm_notice: confirmNotice,
      };
      if (focusKnowledge) {
        payload.focus_knowledge = focusKnowledge;
      }
      return payload;
    };

    function renderBlueprint(data) {
      // 须知文案以服务端 NOTICE_ITEMS 为唯一来源，模板里的静态列表只是预览前的兜底。
      if (noticeList && Array.isArray(data.notice) && data.notice.length) {
        noticeList.innerHTML = data.notice
          .map((item) => `<li>${esc((item && item.text) || "")}</li>`)
          .join("");
      }
      const bp = data.blueprint || {};
      const total = bp.question_count || 0;
      const settings = bp.settings || {};
      const categories = bp.categories || [];
      const dimensions = bp.dimensions || [];
      const scoring = bp.scoring_dimensions || [];
      const questions = data.questions || [];
      const categoryRows = categories
        .map((item) => {
          const percent = total ? Math.round((item.count / total) * 100) : 0;
          return `
            <div class="bp-bar-row">
              <span class="bp-bar-label">${esc(item.label)}</span>
              <span class="bp-bar"><i style="width:${percent}%"></i></span>
              <span class="bp-bar-count">${item.count}</span>
            </div>`;
        })
        .join("");
      const dimensionChips = dimensions
        .filter((item) => item.count > 0)
        .map(
          (item) =>
            `<span class="tag tag-neutral">${esc(item.label)} × ${item.count}</span>`,
        )
        .join("");
      const scoringChips = scoring
        .map((item) => `<span class="tag tag-neutral">${esc(item.label)}</span>`)
        .join("");
      const focusBadge = bp.focus_knowledge
        ? `<span class="badge badge-ongoing">专项聚焦：${esc(bp.focus_knowledge)}${
            Number(bp.focus_matched) > 0 ? ` · 聚焦命中 ${bp.focus_matched} 题` : ""
          }</span>`
        : "";

      blueprintBody.innerHTML = `
        <div class="bp-summary">
          <span class="badge badge-neutral">${esc(bp.mode_label || "")}</span>
          <span class="badge badge-neutral">${esc(DIFFICULTY_LABELS[bp.difficulty] || "")}</span>
          <span class="badge badge-neutral">${total} 题</span>
          <span class="badge badge-neutral">约 ${bp.duration_minutes} 分钟</span>
          <span class="badge badge-neutral">${esc(VOICE_LABELS[settings.voice] || "")}</span>
          ${focusBadge}
        </div>
        <div class="bp-timing">
          <span>准备 ${bp.prep_seconds} 秒</span>
          <span>作答 ${Math.round(bp.answer_seconds / 60)} 分钟</span>
          <span>追问 ${bp.followup_seconds} 秒</span>
          <span>${settings.strict_timing ? "严格计时" : "宽松计时"}</span>
          <span>${settings.dynamic_followup ? "动态追问" : "固定题目"}</span>
          <span>${settings.subtitles ? "显示字幕" : "隐藏字幕"}</span>
          <span>${settings.video_recording ? "开启录制" : "不录制"}</span>
        </div>
        <div class="bp-columns">
          <div>
            <p class="label">题型分布</p>
            ${categoryRows || '<p class="muted">暂无</p>'}
          </div>
          <div>
            <p class="label">六维覆盖</p>
            <div class="tag-list">${dimensionChips || '<span class="muted">暂无</span>'}</div>
            <p class="label bp-label-gap">评分维度</p>
            <div class="tag-list">${scoringChips}</div>
          </div>
        </div>
        <details class="bp-questions">
          <summary>查看题目预览（${questions.length} 题）</summary>
          <ol class="question-preview">
            ${questions
              .map(
                (item) => `
                <li>
                  <span class="badge badge-neutral">${esc(item.category_label || item.category)}</span>
                  <span class="muted">${esc(item.dimension_label || "")} · ${esc(item.difficulty || "")}</span>
                  <p>${esc(item.text)}</p>
                </li>`,
              )
              .join("")}
          </ol>
        </details>
      `;
    }

    async function loadBlueprint() {
      if (!uploaded) {
        return;
      }
      const token = ++previewToken;
      previewReady = false;
      syncInterviewButton();
      blueprintBody.innerHTML = '<p class="muted">正在生成面试蓝图…</p>';
      try {
        const data = await previewInterview(buildPayload(false));
        if (token !== previewToken) {
          return;
        }
        renderBlueprint(data);
        previewReady = true;
      } catch (error) {
        if (token !== previewToken) {
          return;
        }
        blueprintBody.innerHTML = `<div class="alert alert-error" role="alert">${esc(error.message)}</div>`;
        previewReady = false;
      }
      syncInterviewButton();
    }

    function schedulePreview() {
      if (previewTimer) {
        clearTimeout(previewTimer);
      }
      previewTimer = setTimeout(loadBlueprint, 300);
    }

    modeSelect.addEventListener("change", () => {
      syncModeFields();
      schedulePreview();
      scheduleQuotaHint();
    });
    [
      difficultySelect,
      practiceCount,
      practiceDuration,
      voiceSelect,
      rateSelect,
      prepSelect,
      answerSelect,
      followupSelect,
      subtitlesOpt,
      dynamicOpt,
      videoOpt,
      strictOpt,
    ].forEach((element) => element.addEventListener("change", schedulePreview));
    refs.jdText.addEventListener("input", schedulePreview);
    refs.jobTitle.addEventListener("change", schedulePreview);
    refs.jobTitleCustom.addEventListener("input", schedulePreview);
    noticeConfirm.addEventListener("change", syncInterviewButton);
    previewRefresh.addEventListener("click", loadBlueprint);

    if (sessionPreset.mode && MODE_PRESETS[sessionPreset.mode]) {
      modeSelect.value = sessionPreset.mode;
    }
    syncModeFields();
    refreshBlueprintFn = loadBlueprint;
    loadBlueprint();
    refreshQuotaHint();

    screenBtn.addEventListener("click", async () => {
      if (!uploaded) {
        return;
      }
      if (!ensureJobTitle()) {
        return;
      }
      setBusy(screenBtn, true);
      try {
        const result = await screenResume(uploaded.id, {
          job_title: getJobTitle(),
          jd_text: refs.jdText.value.trim(),
        });
        saveScreening(result, { id: uploaded.id, filename: uploaded.filename });
        navigate("#/screening");
      } catch (error) {
        setNotice(refs.notice, error.message);
      } finally {
        setBusy(screenBtn, false);
      }
    });

    interviewBtn.addEventListener("click", async () => {
      if (!uploaded) {
        return;
      }
      if (!ensureJobTitle()) {
        return;
      }
      if (!noticeConfirm.checked) {
        setNotice(refs.notice, "请先勾选「我已阅读并同意以上须知」");
        noticeConfirm.focus();
        return;
      }
      if (!previewReady) {
        await loadBlueprint();
      }
      if (!previewReady) {
        setNotice(refs.notice, "面试蓝图尚未生成，请稍后再试");
        return;
      }
      setBusy(interviewBtn, true);
      try {
        const created = await createInterview(buildPayload(true));
        navigate(`#/prepare/${created.interview_id}`);
      } catch (error) {
        setNotice(refs.notice, error.message);
      } finally {
        setBusy(interviewBtn, false);
      }
    });
  }
}
