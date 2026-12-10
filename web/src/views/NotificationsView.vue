<script setup>
import { computed, onMounted, reactive, ref, watch } from "vue";
import { useRouter } from "vue-router";
import {
  listNotifications,
  readAllNotifications,
  readNotification,
} from "@/api/index.js";
import { formatDate } from "@/utils/format.js";
import { localeState } from "@/i18n/index.js";
import { useUiStore } from "@/stores/ui.js";
import { useBusyFlag, useNotice } from "@/composables/ui.js";
import {
  disable as disablePush,
  enable as enablePush,
  pushSupported,
  status as pushStatus,
  test as testPush,
} from "@/utils/push.js";
import AlertBox from "@/components/ui/AlertBox.vue";

const PAGE_SIZE = 20;
const TYPE_META = {
  report_ready: { label: "报告", className: "notif-type-report" },
  training: { label: "训练", className: "notif-type-training" },
  system: { label: "系统", className: "notif-type-system" },
};
function typeMeta(type) {
  return TYPE_META[type] || { label: type || "通知", className: "notif-type-default" };
}

const router = useRouter();
const ui = useUiStore();
const { notice, show, clear } = useNotice();
const readAllBusy = useBusyFlag();

const items = ref([]);
const total = ref(0);
const unread = ref(0);
const page = ref(1);
const loading = ref(true);
const loadError = ref("");
const language = computed(() => (localeState.locale === "en" ? "en" : "zh"));

const push = reactive({
  supported: pushSupported(),
  subscribed: false,
  busy: false,
});
async function refreshPush() {
  const state = await pushStatus();
  push.supported = state.supported;
  push.subscribed = state.subscribed;
}
async function togglePush() {
  if (push.busy) return;
  push.busy = true;
  try {
    if (push.subscribed) {
      await disablePush();
      show("桌面提醒已关闭", "success");
    } else {
      await enablePush();
      show("桌面提醒已开启", "success");
    }
    await refreshPush();
  } catch (error) {
    show(error.message || "桌面提醒设置失败", "error");
  } finally {
    push.busy = false;
  }
}
async function onTestPush() {
  if (push.busy) return;
  push.busy = true;
  try {
    await testPush();
    show("测试通知已发送", "success");
  } catch (error) {
    show(error.message || "测试通知发送失败", "error");
  } finally {
    push.busy = false;
  }
}

const pages = computed(() => Math.max(1, Math.ceil(total.value / PAGE_SIZE)));
const summary = computed(() =>
  total.value ? `共 ${total.value} 条消息，其中 ${unread.value} 条未读` : "暂无消息",
);

async function load(targetPage = 1) {
  page.value = targetPage;
  clear();
  loadError.value = "";
  loading.value = true;
  try {
    const data = await listNotifications({
      page: targetPage,
      page_size: PAGE_SIZE,
      lang: language.value,
    });
    items.value = Array.isArray(data.items) ? data.items : [];
    total.value = Number(data.total) || 0;
    unread.value = Number(data.unread_count) || 0;
    await ui.refreshUnreadCount(true);
  } catch (error) {
    loadError.value = error.message || "消息加载失败";
    items.value = [];
  } finally {
    loading.value = false;
  }
}

async function onClickItem(item) {
  clear();
  if (!item.is_read) {
    try {
      await readNotification(item.id);
      item.is_read = true;
      unread.value = Math.max(0, unread.value - 1);
      await ui.refreshUnreadCount(true);
    } catch (error) {
      show(error.message || "标记已读失败");
      return;
    }
  }
  if (item.link) router.push(item.link);
}

async function onReadAll() {
  if (unread.value === 0) return;
  clear();
  await readAllBusy.run(async () => {
    try {
      await readAllNotifications();
      items.value = items.value.map((it) => ({ ...it, is_read: true }));
      unread.value = 0;
      await ui.refreshUnreadCount(true);
      show("全部消息已标记为已读", "success");
    } catch (error) {
      show(error.message || "标记全部已读失败");
    }
  });
}

function goPage(target) {
  if (target > 0 && target <= pages.value) {
    load(target);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }
}

onMounted(() => {
  load(1);
  refreshPush();
});
// 通知标题/正文由服务端按语言返回，切换语言后重新拉取。
watch(language, () => load(1));
</script>

<template>
  <section class="page">
    <div class="page-head">
      <div>
        <h1>消息中心</h1>
        <p class="page-sub">报告生成、训练提醒与系统通知；未读消息会同步到顶栏角标。</p>
      </div>
      <div class="actions">
        <button class="btn btn-secondary" type="button" :disabled="unread === 0 || readAllBusy.busy.value" @click="onReadAll">{{ readAllBusy.busy.value ? '处理中…' : '全部已读' }}</button>
        <router-link class="btn btn-secondary" to="/home">返回首页</router-link>
      </div>
    </div>

    <AlertBox :tone="notice.tone" :message="notice.message" />

    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">桌面提醒</h2>
          <p class="muted">训练任务到期或多天未练习时，发一条浏览器通知。只在你开启后生效。</p>
        </div>
      </div>
      <div class="push-row">
        <span class="push-state">
          {{ !push.supported ? "当前浏览器不支持桌面提醒" : push.subscribed ? "已开启" : "未开启" }}
        </span>
        <button
          class="btn btn-secondary"
          type="button"
          :disabled="push.busy || !push.supported"
          @click="togglePush"
        >
          {{ push.busy ? "处理中…" : push.subscribed ? "关闭提醒" : "开启提醒" }}
        </button>
        <button
          class="btn btn-ghost btn-small"
          type="button"
          :disabled="push.busy || !push.subscribed"
          @click="onTestPush"
        >
          发送测试
        </button>
      </div>
    </div>

    <div class="card">
      <div class="card-head">
        <div>
          <h2 class="card-title">全部消息</h2>
          <p class="muted">{{ loading ? '加载中…' : summary }}</p>
        </div>
      </div>

      <div v-if="loading"><p class="muted">加载中…</p></div>
      <div v-else-if="loadError"><p class="muted">{{ loadError }}</p></div>
      <div v-else-if="!items.length">
        <div class="empty-state">
          <div class="empty-title">暂无消息</div>
          <p class="empty-text">完成面试或开启训练后，报告生成与训练提醒会出现在这里。</p>
          <div class="actions"><router-link class="btn btn-primary" to="/history">查看历史记录</router-link></div>
        </div>
      </div>
      <div v-else>
        <div class="notif-list">
          <button v-for="item in items" :key="item.id" type="button" class="notif-item" :class="{ 'notif-unread': !item.is_read }" @click="onClickItem(item)">
            <span class="notif-dot" :class="{ 'notif-dot-read': item.is_read }" aria-hidden="true"></span>
            <span class="notif-main">
              <span class="notif-top">
                <span class="notif-title">{{ item.title || '通知' }}</span>
                <span class="badge badge-neutral" :class="typeMeta(item.type).className">{{ typeMeta(item.type).label }}</span>
              </span>
              <span v-if="item.body" class="notif-body">{{ item.body }}</span>
              <span class="notif-time">{{ formatDate(item.created_at) }}</span>
            </span>
          </button>
        </div>
        <div v-if="pages > 1" class="pagination">
          <button type="button" class="btn btn-secondary btn-small" :disabled="page <= 1" @click="goPage(page - 1)">上一页</button>
          <span class="page-info">第 {{ page }} / {{ pages }} 页</span>
          <button type="button" class="btn btn-secondary btn-small" :disabled="page >= pages" @click="goPage(page + 1)">下一页</button>
        </div>
      </div>
    </div>
  </section>
</template>

<style scoped>
.push-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  margin-top: 12px;
}

.push-state {
  color: var(--muted);
  font-size: 12px;
}

@media (max-width: 760px) {
  .page-head {
    flex-direction: column;
    align-items: stretch;
    gap: 12px;
  }

  .card-head {
    flex-wrap: wrap;
  }
}

@media (max-width: 640px) {
  .actions .btn {
    min-height: 44px;
    height: auto;
  }

  .notif-title {
    overflow-wrap: anywhere;
  }

  .pagination {
    flex-wrap: wrap;
    gap: 10px;
  }

  .pagination .btn {
    min-height: 44px;
    height: auto;
  }
}
</style>
