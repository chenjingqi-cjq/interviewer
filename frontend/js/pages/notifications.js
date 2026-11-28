import {
  listNotifications,
  readAllNotifications,
  readNotification,
} from "../api.js";
import { esc, formatDate, navigate, setBusy, setNotice } from "../utils.js";

const PAGE_SIZE = 20;
const NOTIFICATIONS_CHANGE_EVENT = "teae:notifications-change";

const TYPE_META = {
  report_ready: { label: "报告", className: "notif-type-report" },
  training: { label: "训练", className: "notif-type-training" },
  system: { label: "系统", className: "notif-type-system" },
};

function typeMeta(type) {
  return TYPE_META[type] || { label: type || "通知", className: "notif-type-default" };
}

function dispatchChange() {
  try {
    window.dispatchEvent(new Event(NOTIFICATIONS_CHANGE_EVENT));
  } catch (_error) {
    // 非浏览器环境忽略。
  }
}

export async function render(container) {
  container.innerHTML = `
    <section class="page">
      <div class="page-head">
        <div>
          <h1>消息中心</h1>
          <p class="page-sub">报告生成、训练提醒与系统通知；未读消息会同步到顶栏角标。</p>
        </div>
        <div class="actions">
          <button id="notifications-read-all" type="button" class="btn btn-secondary">全部已读</button>
          <a class="btn btn-secondary" href="#/home">返回首页</a>
        </div>
      </div>

      <div id="notifications-notice" class="alert hidden" role="alert"></div>

      <div class="card">
        <div class="card-head">
          <div>
            <h2 class="card-title">全部消息</h2>
            <p class="muted" id="notifications-summary">加载中…</p>
          </div>
        </div>
        <div id="notifications-list"><p class="muted">加载中…</p></div>
        <div id="notifications-pagination" class="pagination"></div>
      </div>
    </section>
  `;

  const notice = container.querySelector("#notifications-notice");
  const listBox = container.querySelector("#notifications-list");
  const summary = container.querySelector("#notifications-summary");
  const pagination = container.querySelector("#notifications-pagination");
  const readAllButton = container.querySelector("#notifications-read-all");

  let items = [];
  let total = 0;
  let unread = 0;
  let page = 1;

  function updateSummary() {
    summary.textContent = total
      ? `共 ${total} 条消息，其中 ${unread} 条未读`
      : "暂无消息";
  }

  function renderPagination() {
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

  function renderItems() {
    updateSummary();
    readAllButton.disabled = unread === 0;
    if (!items.length) {
      listBox.innerHTML = `
        <div class="empty-state">
          <div class="empty-title">暂无消息</div>
          <p class="empty-text">完成面试或开启训练后，报告生成与训练提醒会出现在这里。</p>
          <div class="actions"><a class="btn btn-primary" href="#/history">查看历史记录</a></div>
        </div>`;
      pagination.innerHTML = "";
      return;
    }
    listBox.innerHTML = `<div class="notif-list">${items
      .map((item) => {
        const meta = typeMeta(item.type);
        return `
        <button type="button" class="notif-item ${item.is_read ? "" : "notif-unread"}" data-notif-id="${esc(item.id)}">
          <span class="notif-dot ${item.is_read ? "notif-dot-read" : ""}" aria-hidden="true"></span>
          <span class="notif-main">
            <span class="notif-top">
              <span class="notif-title">${esc(item.title || "通知")}</span>
              <span class="badge badge-neutral ${esc(meta.className)}">${esc(meta.label)}</span>
            </span>
            ${item.body ? `<span class="notif-body">${esc(item.body)}</span>` : ""}
            <span class="notif-time">${esc(formatDate(item.created_at))}</span>
          </span>
        </button>`;
      })
      .join("")}</div>`;
    renderPagination();
  }

  async function load(targetPage = 1) {
    page = targetPage;
    setNotice(notice, "");
    listBox.innerHTML = '<p class="muted">加载中…</p>';
    pagination.innerHTML = "";
    try {
      const data = await listNotifications({ page, page_size: PAGE_SIZE });
      items = Array.isArray(data.items) ? data.items : [];
      total = Number(data.total) || 0;
      unread = Number(data.unread_count) || 0;
      renderItems();
      dispatchChange();
    } catch (error) {
      summary.textContent = "加载失败";
      listBox.innerHTML = `<p class="muted">${esc(error.message || "消息加载失败")}</p>`;
    }
  }

  listBox.addEventListener("click", async (event) => {
    const button = event.target.closest("[data-notif-id]");
    if (!button) {
      return;
    }
    const id = button.dataset.notifId;
    const item = items.find((entry) => String(entry.id) === String(id));
    if (!item) {
      return;
    }
    setNotice(notice, "");
    if (!item.is_read) {
      try {
        await readNotification(item.id);
        item.is_read = true;
        unread = Math.max(0, unread - 1);
        renderItems();
        dispatchChange();
      } catch (error) {
        setNotice(notice, error.message || "标记已读失败");
        return;
      }
    }
    if (item.link) {
      navigate(item.link);
    }
  });

  readAllButton.addEventListener("click", async () => {
    if (unread === 0) {
      return;
    }
    setNotice(notice, "");
    setBusy(readAllButton, true, "处理中…");
    try {
      await readAllNotifications();
      items = items.map((item) => ({ ...item, is_read: true }));
      unread = 0;
      renderItems();
      dispatchChange();
      setNotice(notice, "全部消息已标记为已读", "success");
    } catch (error) {
      setNotice(notice, error.message || "标记全部已读失败");
    } finally {
      setBusy(readAllButton, false);
    }
  });

  pagination.addEventListener("click", (event) => {
    const button = event.target.closest("[data-page]");
    if (!button || button.disabled) {
      return;
    }
    const target = Number(button.dataset.page);
    if (target > 0) {
      load(target);
      window.scrollTo({ top: 0, behavior: "smooth" });
    }
  });

  await load(1);
}
