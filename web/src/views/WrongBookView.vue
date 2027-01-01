<script setup>
import { computed, onMounted, ref } from "vue";
import { listWrongQuestions, updateWrongQuestion } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";

const { notice, show, clear } = useNotice();
const items = ref([]);
const stats = ref({ open: 0, mastered: 0, due: 0 });
const total = ref(0);
const page = ref(1);
const pageSize = 12;
const status = ref("open");
const query = ref("");
const loading = ref(false);
const busyId = ref(null);
const errorMessage = ref("");

const tabs = computed(() => [
  { key: "due", label: "今日复习", count: stats.value.due || 0 },
  { key: "open", label: "待攻克", count: stats.value.open },
  { key: "mastered", label: "已掌握", count: stats.value.mastered },
  { key: "all", label: "全部", count: stats.value.open + stats.value.mastered },
]);
const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));

function formatDate(value) {
  if (!value) return "";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value).slice(0, 10);
  return `${date.getFullYear()}.${String(date.getMonth() + 1).padStart(2, "0")}.${String(date.getDate()).padStart(2, "0")}`;
}

async function load(nextPage = 1) {
  loading.value = true;
  errorMessage.value = "";
  try {
    const data = await listWrongQuestions({
      status: status.value,
      q: query.value.trim(),
      page: nextPage,
      page_size: pageSize,
    });
    items.value = data.items || [];
    stats.value = data.stats || { open: 0, mastered: 0, due: 0 };
    total.value = Number(data.total) || 0;
    page.value = Number(data.page) || nextPage;
  } catch (error) {
    errorMessage.value = error.message || "错题本加载失败";
  } finally {
    loading.value = false;
  }
}

function switchTab(key) {
  if (status.value === key) return;
  status.value = key;
  page.value = 1;
  load(1);
}

async function mark(item, nextStatus) {
  if (busyId.value) return;
  busyId.value = item.id;
  try {
    await updateWrongQuestion(item.id, nextStatus);
    show(nextStatus === "mastered" ? "已标记掌握" : "已放回待攻克", "success");
    await load(page.value);
  } catch (error) {
    show(error.message || "操作失败");
  } finally {
    busyId.value = null;
  }
}

onMounted(() => load(1));
</script>

<template>
  <main class="wrong-page">
    <section class="wrap">
      <header class="page-head">
        <p class="kicker mono">错题本</p>
        <h1>把答错的题，练成会的题。</h1>
        <p class="sub">
          报告里低于 60 分的题会自动进入这里；同一道题再次答错会累计次数。先攻克高频错题，再回到完整面试。
        </p>
      </header>

      <div class="stats" aria-label="错题统计">
        <div class="stat">
          <span class="stat-label mono">待攻克</span>
          <strong>{{ stats.open }}</strong>
          <span class="stat-hint">还没标记掌握</span>
        </div>
        <div class="stat">
          <span class="stat-label mono">已掌握</span>
          <strong>{{ stats.mastered }}</strong>
          <span class="stat-hint">你已确认会了</span>
        </div>
        <div class="stat">
          <span class="stat-label mono">累计错误</span>
          <strong>{{ items.reduce((sum, item) => sum + (Number(item.wrong_count) || 0), 0) }}</strong>
          <span class="stat-hint">当前筛选范围内</span>
        </div>
      </div>

      <div class="toolbar">
        <div class="tabs" role="tablist" aria-label="错题状态">
          <button
            v-for="tab in tabs"
            :key="tab.key"
            type="button"
            class="tab"
            :class="{ active: status === tab.key }"
            role="tab"
            :aria-selected="status === tab.key"
            @click="switchTab(tab.key)"
          >
            {{ tab.label }} <span class="tab-count">{{ tab.count }}</span>
          </button>
        </div>
        <form class="search" @submit.prevent="load(1)">
          <input v-model="query" type="search" placeholder="搜题目或技能标签" aria-label="搜索错题" />
          <button type="submit" class="btn btn-secondary btn-small">搜索</button>
        </form>
      </div>

      <div v-if="notice.message" class="notice" :class="`is-${notice.tone}`" role="status" @click="clear">{{ notice.message }}</div>
      <p v-if="errorMessage" class="error" role="alert">{{ errorMessage }}</p>

      <div v-if="loading" class="empty">正在整理你的错题…</div>
      <div v-else-if="!items.length && !errorMessage" class="empty">
        <p class="empty-title">{{ status === "mastered" ? "还没有标记掌握的题" : "暂时没有错题" }}</p>
        <p class="muted">完成一场面试后，低于 60 分的题会自动收进来。</p>
        <router-link class="btn btn-primary btn-large" to="/upload">去练一场</router-link>
      </div>

      <div v-else class="wrong-list">
        <article v-for="(item, index) in items" :key="item.id" class="wrong-card">
          <div class="card-top">
            <span class="index mono">W-{{ String((page - 1) * pageSize + index + 1).padStart(3, "0") }}</span>
            <span class="meta">{{ formatDate(item.updated_at) }}</span>
            <span class="score" :class="{ low: Number(item.last_score) < 50 }">上次 {{ item.last_score ?? "—" }} 分</span>
            <span class="count">错 {{ item.wrong_count }} 次</span>
          </div>
          <h2 class="question">{{ item.question_text }}</h2>
          <div class="tags">
            <span v-for="tag in item.skill_tags" :key="tag" class="tag">{{ tag }}</span>
            <span v-if="!item.skill_tags || !item.skill_tags.length" class="tag tag-muted">综合能力</span>
          </div>
          <div class="actions">
            <button
              v-if="item.status === 'open'"
              type="button"
              class="btn btn-primary btn-small"
              :disabled="busyId === item.id"
              @click="mark(item, 'mastered')"
            >{{ busyId === item.id ? "保存中…" : "标记已掌握" }}</button>
            <button
              v-else
              type="button"
              class="btn btn-secondary btn-small"
              :disabled="busyId === item.id"
              @click="mark(item, 'open')"
            >{{ busyId === item.id ? "保存中…" : "放回待攻克" }}</button>
            <router-link v-if="item.source_interview_id" class="text-link" :to="`/report/${item.source_interview_id}`">看原报告</router-link>
            <router-link class="text-link" to="/upload">再练一场</router-link>
          </div>
        </article>
      </div>

      <div v-if="totalPages > 1" class="pager">
        <button type="button" class="btn btn-ghost btn-small" :disabled="page <= 1" @click="load(page - 1)">上一页</button>
        <span class="mono">{{ page }} / {{ totalPages }}</span>
        <button type="button" class="btn btn-ghost btn-small" :disabled="page >= totalPages" @click="load(page + 1)">下一页</button>
      </div>
    </section>
  </main>
</template>

<style scoped>
.wrong-page {
  min-height: calc(100vh - 64px);
  padding: 48px 0 96px;
}

.wrap {
  width: min(1120px, calc(100% - 48px));
  margin: 0 auto;
}

.page-head {
  max-width: 760px;
}

.kicker {
  margin: 0 0 12px;
  color: var(--signal);
  font-size: 11px;
  letter-spacing: 0.16em;
}

h1 {
  margin: 0;
  color: var(--ink);
  font-family: var(--serif);
  font-size: clamp(34px, 4.6vw, 56px);
  font-weight: 600;
  letter-spacing: -0.04em;
  line-height: 1.08;
}

.sub {
  margin: 16px 0 0;
  color: var(--muted);
  font-size: 14px;
  line-height: 1.85;
}

.stats {
  display: grid;
  grid-template-columns: repeat(3, 1fr);
  gap: 1px;
  margin: 32px 0 28px;
  border: 1px solid var(--line);
  background: var(--line);
}

.stat {
  display: flex;
  flex-direction: column;
  gap: 4px;
  padding: 18px 20px;
  background: var(--paper);
}

.stat-label {
  color: var(--muted);
  font-size: 10px;
  letter-spacing: 0.1em;
}

.stat strong {
  color: var(--ink);
  font-family: var(--serif);
  font-size: 34px;
  font-weight: 600;
  line-height: 1;
}

.stat-hint {
  color: var(--muted);
  font-size: 11px;
}

.toolbar {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 16px;
  margin-bottom: 18px;
  padding-bottom: 12px;
  border-bottom: 1px solid var(--line);
}

.tabs {
  display: flex;
  gap: 4px;
  flex-wrap: wrap;
}

.tab {
  padding: 8px 12px;
  border: 0;
  border-radius: 999px;
  background: transparent;
  color: var(--muted);
  font: inherit;
  font-size: 13px;
  cursor: pointer;
}

.tab:hover {
  color: var(--ink);
}

.tab.active {
  background: var(--ink);
  color: var(--paper);
}

.tab-count {
  margin-left: 4px;
  font-family: var(--mono);
  font-size: 10px;
  opacity: 0.7;
}

.search {
  display: flex;
  gap: 8px;
}

.search input {
  width: 220px;
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: 8px;
  background: var(--paper);
  color: var(--ink);
  font: inherit;
  font-size: 12px;
}

.notice {
  margin-bottom: 12px;
  padding: 10px 12px;
  border-left: 3px solid var(--signal);
  background: var(--signal-soft);
  color: var(--ink-2);
  font-size: 12px;
  cursor: pointer;
}

.notice.is-success {
  border-left-color: #2f7d4a;
  background: #eaf5ee;
}

.error {
  color: var(--danger, #b42318);
  font-size: 13px;
}

.empty {
  padding: 52px 0;
  text-align: center;
}

.empty-title {
  margin: 0 0 6px;
  color: var(--ink);
  font-family: var(--serif);
  font-size: 22px;
}

.muted {
  color: var(--muted);
  font-size: 13px;
}

.empty .btn {
  margin-top: 18px;
}

.wrong-list {
  display: grid;
  gap: 0;
  border-top: 1px solid var(--line);
}

.wrong-card {
  padding: 22px 0 20px;
  border-bottom: 1px solid var(--line);
}

.card-top {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 10px 16px;
  color: var(--muted);
  font-family: var(--mono);
  font-size: 10.5px;
  letter-spacing: 0.05em;
}

.index {
  color: var(--signal);
}

.score {
  color: var(--ink-2);
}

.score.low {
  color: #b42318;
}

.count {
  margin-left: auto;
  color: var(--ink-2);
}

.question {
  max-width: 900px;
  margin: 12px 0 10px;
  color: var(--ink);
  font-family: var(--serif);
  font-size: 21px;
  font-weight: 600;
  line-height: 1.45;
}

.tags {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
}

.tag {
  padding: 3px 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  color: var(--ink-2);
  font-size: 11px;
}

.tag-muted {
  color: var(--muted);
}

.actions {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12px;
  margin-top: 14px;
}

.text-link {
  color: var(--ink-2);
  font-size: 12px;
  text-decoration: underline;
  text-underline-offset: 3px;
}

.text-link:hover {
  color: var(--signal);
}

.pager {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: 18px;
  margin-top: 28px;
  color: var(--muted);
  font-size: 12px;
}

@media (max-width: 760px) {
  .wrong-page {
    padding-top: 28px;
  }

  .stats {
    grid-template-columns: 1fr;
  }

  .toolbar {
    align-items: stretch;
    flex-direction: column;
  }

  .search input {
    width: 100%;
  }

  .search {
    width: 100%;
  }

  .card-top .count {
    margin-left: 0;
  }

  .question {
    font-size: 18px;
  }
}

/* 手机端收尾：触控目标 ≥44px、长文本不撑破 */
@media (max-width: 640px) {
  .wrap {
    width: 100%;
  }

  .page-head h1 {
    font-size: 30px;
  }

  .search input {
    min-width: 0;
    min-height: 44px;
    font-size: 16px;
  }

  .search .btn,
  .actions .btn,
  .pager .btn {
    min-height: 44px;
    height: auto;
  }

  .tab {
    min-height: 44px;
    padding: 10px 14px;
  }

  .text-link {
    display: inline-flex;
    align-items: center;
    min-height: 44px;
  }

  .question {
    overflow-wrap: anywhere;
    word-break: break-word;
  }

  .wrong-card {
    padding: 18px 0 16px;
  }
}
</style>
