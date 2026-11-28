import {
  createBatch,
  listBatches,
  getBatch,
  deleteBatch,
  listTemplates,
} from "../api.js";
import {
  CUSTOM_JOB,
  SCREENING_VERDICTS,
  esc,
  formatDate,
  jobTitleOptions,
  navigate,
  setBusy,
  setNotice,
} from "../utils.js";

const MAX_BATCH_FILES = 20;
const ALLOWED_EXTENSIONS = [".txt", ".md", ".pdf", ".docx"];

function verdictMeta(verdict) {
  return SCREENING_VERDICTS[verdict] || { label: verdict || "未筛选", tone: "hold" };
}

function statusLabel(batch) {
  return batch.status === "finished" ? "已完成" : "筛选中";
}

/* ---------------- 批次列表 + 新建批次 ---------------- */

function renderBatchListPage(container) {
  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>批量筛选</h1>
          <p class="page-sub">一次上传多份简历（最多 ${MAX_BATCH_FILES} 份），后台串行筛选并生成匹配度排行。</p>
        </div>
      </div>

      <div id="batch-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">新建批次</h2>
            <p class="muted">同一批次使用同一份岗位名称与 JD 进行筛选。</p>
          </div>
        </div>
        <form id="batch-form" class="upload-form" novalidate>
          <p class="label" id="files-label">简历文件<span class="required-mark" aria-hidden="true">*</span></p>
          <div id="batch-dropzone" class="dropzone" tabindex="0" role="button" aria-labelledby="files-label">
            <p class="dropzone-title">点击选择多份简历，或拖拽到此处</p>
            <p class="dropzone-hint">支持 .txt / .md / .pdf / .docx，单份不超过 5MB，最多 ${MAX_BATCH_FILES} 份</p>
          </div>
          <input id="batch-files" type="file" accept=".txt,.md,.pdf,.docx" multiple hidden>
          <ul id="batch-file-list" class="multi-file-list"></ul>

          <div class="form-grid">
            <div class="field">
              <label class="label" for="batch-job-title">岗位名称<span class="required-mark" aria-hidden="true">*</span></label>
              <select id="batch-job-title" required aria-required="true">
                <option value="">请选择岗位</option>
                ${jobTitleOptions()}
              </select>
              <input id="batch-job-title-custom" type="text" maxlength="80" placeholder="请输入岗位名称" aria-required="true" class="hidden">
              <p class="field-hint">整批简历按同一岗位方向（IT 类 / 水生医学类）筛选。</p>
            </div>
          </div>

          <div class="field">
            <label class="label" for="batch-jd-text">岗位 JD<span class="required-mark" aria-hidden="true">*</span></label>
            <div class="template-fill">
              <select id="batch-template-picker" aria-label="从模板填充 JD">
                <option value="">从岗位模板填充 JD…</option>
              </select>
            </div>
            <textarea id="batch-jd-text" rows="6" placeholder="粘贴岗位描述，说明职责、必备技能与经验要求"></textarea>
          </div>

          <div class="actions">
            <button id="batch-submit" type="submit" class="btn btn-primary">开始批量筛选</button>
          </div>
        </form>
      </div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">历史批次</h2>
            <p class="muted">点击查看排行明细与导出 CSV。</p>
          </div>
        </div>
        <div id="batch-list" class="list"></div>
      </div>
    </section>
  `;

  const refs = {
    notice: container.querySelector("#batch-notice"),
    form: container.querySelector("#batch-form"),
    dropzone: container.querySelector("#batch-dropzone"),
    filesInput: container.querySelector("#batch-files"),
    fileList: container.querySelector("#batch-file-list"),
    jobTitle: container.querySelector("#batch-job-title"),
    jobTitleCustom: container.querySelector("#batch-job-title-custom"),
    jdText: container.querySelector("#batch-jd-text"),
    templatePicker: container.querySelector("#batch-template-picker"),
    submit: container.querySelector("#batch-submit"),
    list: container.querySelector("#batch-list"),
  };

  let selectedFiles = [];

  listTemplates()
    .then((data) => {
      const items = Array.isArray(data.items) ? data.items : [];
      refs.templatePicker.innerHTML =
        '<option value="">从岗位模板填充 JD…</option>' +
        items
          .map((item) => `<option value="${esc(item.id)}">${esc(item.title)}（${esc(item.domain_label || "")}）</option>`)
          .join("");
      refs.templatePicker.addEventListener("change", () => {
        const template = items.find((item) => Number(item.id) === Number(refs.templatePicker.value));
        if (template) {
          refs.jdText.value = template.jd_text || "";
          if (!getJobTitle()) {
            applyJobTitle(template.title);
          }
        }
      });
    })
    .catch(() => {});

  function getJobTitle() {
    if (refs.jobTitle.value === CUSTOM_JOB) {
      return refs.jobTitleCustom.value.trim();
    }
    return refs.jobTitle.value.trim();
  }

  // 模板标题若在下拉选项中则直接选中，否则落到自定义输入。
  function applyJobTitle(title) {
    const options = Array.from(refs.jobTitle.options).map((option) => option.value);
    if (options.includes(title)) {
      refs.jobTitle.value = title;
      refs.jobTitleCustom.value = "";
      refs.jobTitleCustom.classList.add("hidden");
    } else {
      refs.jobTitle.value = CUSTOM_JOB;
      refs.jobTitleCustom.value = title;
      refs.jobTitleCustom.classList.remove("hidden");
    }
  }

  refs.jobTitle.addEventListener("change", () => {
    const custom = refs.jobTitle.value === CUSTOM_JOB;
    refs.jobTitleCustom.classList.toggle("hidden", !custom);
    if (!custom) {
      refs.jobTitleCustom.value = "";
    }
  });

  function paintFileList() {
    refs.fileList.innerHTML = selectedFiles
      .map((file) => `<li>${esc(file.name)} · ${(file.size / 1024).toFixed(1)} KB</li>`)
      .join("");
  }

  function addFiles(fileList) {
    const incoming = Array.from(fileList || []);
    for (const file of incoming) {
      const name = String(file.name || "").toLowerCase();
      if (!ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext))) {
        setNotice(refs.notice, `「${file.name}」格式不支持，仅接受 .txt/.md/.pdf/.docx`);
        continue;
      }
      if (file.size > 5 * 1024 * 1024) {
        setNotice(refs.notice, `「${file.name}」超过 5MB，已跳过`);
        continue;
      }
      selectedFiles.push(file);
    }
    if (selectedFiles.length > MAX_BATCH_FILES) {
      setNotice(refs.notice, `一次最多 ${MAX_BATCH_FILES} 份，已截取前 ${MAX_BATCH_FILES} 份`);
      selectedFiles = selectedFiles.slice(0, MAX_BATCH_FILES);
    }
    paintFileList();
  }

  refs.dropzone.addEventListener("click", () => refs.filesInput.click());
  refs.dropzone.addEventListener("keydown", (event) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      refs.filesInput.click();
    }
  });
  refs.filesInput.addEventListener("change", () => addFiles(refs.filesInput.files));
  refs.dropzone.addEventListener("dragover", (event) => {
    event.preventDefault();
    refs.dropzone.classList.add("dragover");
  });
  refs.dropzone.addEventListener("dragleave", () => refs.dropzone.classList.remove("dragover"));
  refs.dropzone.addEventListener("drop", (event) => {
    event.preventDefault();
    refs.dropzone.classList.remove("dragover");
    addFiles(event.dataTransfer && event.dataTransfer.files);
  });

  refs.form.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!selectedFiles.length) {
      setNotice(refs.notice, "请先选择至少一份简历文件");
      return;
    }
    const jobTitle = getJobTitle();
    if (!jobTitle) {
      const custom = refs.jobTitle.value === CUSTOM_JOB;
      setNotice(refs.notice, custom ? "请填写自定义岗位名称" : "请选择岗位名称");
      (custom ? refs.jobTitleCustom : refs.jobTitle).focus();
      return;
    }
    if (!refs.jdText.value.trim()) {
      setNotice(refs.notice, "批量筛选需要岗位 JD，请先填写");
      refs.jdText.focus();
      return;
    }
    const formData = new FormData();
    selectedFiles.forEach((file) => formData.append("files", file));
    formData.append("job_title", jobTitle);
    formData.append("jd_text", refs.jdText.value.trim());
    setBusy(refs.submit, true, "创建中…");
    setNotice(refs.notice, "");
    try {
      const batch = await createBatch(formData);
      navigate(`#/batches/${batch.id}`);
    } catch (error) {
      setNotice(refs.notice, error.message);
      setBusy(refs.submit, false);
    }
  });

  async function loadList() {
    try {
      const data = await listBatches();
      const items = Array.isArray(data.items) ? data.items : [];
      if (!items.length) {
        refs.list.innerHTML = `
          <div class="empty-state">
            <div class="empty-title">暂无批次</div>
            <p class="empty-text">创建第一个批量筛选批次，快速比较多份简历。</p>
          </div>`;
        return;
      }
      refs.list.innerHTML = items
        .map(
          (batch) => `
          <div class="list-item">
            <div class="list-main">
              <div class="list-title">${esc(batch.job_title)}</div>
              <div class="list-meta">
                <span class="badge ${batch.status === "finished" ? "badge-finished" : "badge-ongoing"}">${statusLabel(batch)}</span>
                <span>${esc(batch.finished_count)} / ${esc(batch.total)} 份</span>
                <span>通过 ${esc(batch.pass_count)} · 待定 ${esc(batch.hold_count)} · 不通过 ${esc(batch.reject_count)}</span>
                <span>${esc(formatDate(batch.created_at))}</span>
              </div>
            </div>
            <div class="item-actions">
              <button type="button" class="btn btn-secondary btn-small" data-batch-action="view" data-id="${esc(batch.id)}">查看排行</button>
              <button type="button" class="btn btn-danger btn-small" data-batch-action="delete" data-id="${esc(batch.id)}">删除</button>
            </div>
          </div>`,
        )
        .join("");
    } catch (error) {
      setNotice(refs.notice, error.message);
    }
  }

  refs.list.addEventListener("click", async (event) => {
    const trigger = event.target.closest("[data-batch-action]");
    if (!trigger) {
      return;
    }
    const id = Number(trigger.dataset.id);
    if (trigger.dataset.batchAction === "view") {
      navigate(`#/batches/${id}`);
      return;
    }
    if (trigger.dataset.batchAction === "delete") {
      if (!window.confirm("确认删除该批次？批次内上传的简历与筛选记录会一并删除。")) {
        return;
      }
      setBusy(trigger, true, "删除中…");
      try {
        await deleteBatch(id);
        await loadList();
      } catch (error) {
        setNotice(refs.notice, error.message);
        setBusy(trigger, false);
      }
    }
  });

  loadList();
}

/* ---------------- 批次排行详情 ---------------- */

function renderBatchDetailPage(container, id) {
  let timer = null;

  function stopPolling() {
    if (timer) {
      clearTimeout(timer);
      timer = null;
    }
  }
  window.addEventListener("hashchange", stopPolling, { once: true });

  function paint(batch) {
    const items = Array.isArray(batch.items) ? batch.items : [];
    const running = batch.status !== "finished";
    const rows = items
      .map((item, index) => {
        const meta = verdictMeta(item.verdict);
        const statusCell =
          item.status === "done"
            ? `<span class="badge verdict-${esc(meta.tone)}">${esc(meta.label)}</span>`
            : item.status === "pending"
              ? '<span class="badge badge-ongoing">排队中</span>'
              : `<span class="badge verdict-reject">失败</span>`;
        const scoreCell =
          item.score === null || item.score === undefined
            ? "—"
            : `<strong>${esc(item.score)}</strong>`;
        const note = item.error
          ? `<span class="muted">${esc(item.error)}</span>`
          : esc(item.summary || "");
        return `
          <tr>
            <td>${item.status === "done" ? esc(index + 1) : "—"}</td>
            <td>${esc(item.filename)}</td>
            <td>${scoreCell}</td>
            <td>${statusCell}</td>
            <td>${note}</td>
          </tr>`;
      })
      .join("");

    container.innerHTML = `
      <section class="page">
        <div class="page-head">
          <div>
            <h1>筛选排行 · ${esc(batch.job_title)}</h1>
            <p class="page-sub">${esc(batch.domain_label || "")} · ${esc(formatDate(batch.created_at))} · ${running ? `筛选中 ${esc(batch.finished_count)}/${esc(batch.total)}` : "已完成"}</p>
          </div>
          <div class="actions">
            <a class="btn btn-secondary" href="/api/batches/${esc(id)}/csv" download>导出 CSV</a>
            <a class="btn btn-secondary" href="#/batches">返回批次列表</a>
          </div>
        </div>

        <div class="batch-stats">
          <div class="stat-chip"><strong>${esc(batch.total)}</strong>简历总数</div>
          <div class="stat-chip"><strong>${esc(batch.pass_count)}</strong>通过</div>
          <div class="stat-chip"><strong>${esc(batch.hold_count)}</strong>待定</div>
          <div class="stat-chip"><strong>${esc(batch.reject_count)}</strong>不通过</div>
        </div>

        <div class="card">
          <table class="rank-table">
            <thead>
              <tr><th>名次</th><th>文件名</th><th>匹配分</th><th>结论</th><th>摘要 / 备注</th></tr>
            </thead>
            <tbody>${rows || '<tr><td colspan="5" class="muted">暂无数据</td></tr>'}</tbody>
          </table>
        </div>
        ${running ? '<p class="muted">筛选进行中，页面会自动刷新…</p>' : ""}
      </section>
    `;
  }

  async function poll() {
    try {
      const batch = await getBatch(id);
      paint(batch);
      if (batch.status !== "finished") {
        timer = setTimeout(poll, 2000);
      }
    } catch (error) {
      container.innerHTML = `
        <section class="page">
          <div class="alert alert-error" role="alert">${esc(error.message)}</div>
          <div class="actions"><a class="btn btn-primary" href="#/batches">返回批次列表</a></div>
        </section>`;
    }
  }

  poll();
}

export async function render(container, params = {}) {
  if (params.id) {
    renderBatchDetailPage(container, params.id);
    return;
  }
  renderBatchListPage(container);
}
