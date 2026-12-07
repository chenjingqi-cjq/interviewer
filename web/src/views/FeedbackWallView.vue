<script setup>
import { computed, onMounted, ref } from "vue";
import { RouterLink } from "vue-router";
import { getFeedbackWall } from "@/api/index.js";
import { formatDate } from "@/utils/format.js";

const loading = ref(false);
const errorText = ref("");
const items = ref([]);
const activeCategory = ref("全部");

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getFeedbackWall();
    items.value = Array.isArray(data) ? data : Array.isArray(data && data.items) ? data.items : [];
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
  } finally {
    loading.value = false;
  }
}
onMounted(load);

const categories = computed(() => {
  const set = new Set();
  items.value.forEach((item) => {
    const category = (item && item.category ? String(item.category) : "").trim();
    if (category) set.add(category);
  });
  return Array.from(set);
});

const filtered = computed(() => {
  if (activeCategory.value === "全部") return items.value;
  return items.value.filter(
    (item) => String((item && item.category) || "").trim() === activeCategory.value,
  );
});

function categoryOf(item) {
  const text = (item && item.category ? String(item.category) : "").trim();
  return text || "其他";
}
</script>

<template>
  <div class="page feedback-wall-page">
    <div class="page-head">
      <div>
        <h1>反馈墙</h1>
        <p class="page-sub">仅展示已获授权、已脱敏的用户反馈，不包含任何联系方式。</p>
      </div>
      <RouterLink to="/" class="btn btn-secondary">返回首页</RouterLink>
    </div>

    <div v-if="loading" class="card"><div class="loading">加载中…</div></div>
    <div v-else-if="errorText" class="card">
      <div class="alert-box error">
        加载失败：{{ errorText }}
        <button type="button" class="btn btn-secondary btn-small" style="margin-left: 10px" @click="load">
          重试
        </button>
      </div>
    </div>
    <template v-else>
      <div v-if="categories.length" class="feedback-filters">
        <button
          type="button"
          class="btn btn-small"
          :class="activeCategory === '全部' ? 'btn-primary' : 'btn-secondary'"
          @click="activeCategory = '全部'"
        >全部（{{ items.length }}）</button>
        <button
          v-for="category in categories"
          :key="category"
          type="button"
          class="btn btn-small"
          :class="activeCategory === category ? 'btn-primary' : 'btn-secondary'"
          @click="activeCategory = category"
        >{{ category }}</button>
      </div>

      <div v-if="!items.length" class="empty-state">
        <div class="empty-title">还没有公开反馈</div>
        <p class="empty-text">后台将反馈标记为「可在反馈墙展示」后，这里会出现脱敏内容。</p>
      </div>
      <div v-else-if="!filtered.length" class="empty-state">
        <div class="empty-title">该分类暂无反馈</div>
        <p class="empty-text">换一个分类看看，或选择「全部」。</p>
      </div>
      <div v-else class="feedback-wall-grid">
        <article v-for="(item, index) in filtered" :key="index" class="card feedback-card">
          <div class="feedback-card-head">
            <span class="badge">{{ categoryOf(item) }}</span>
            <span class="muted">{{ formatDate(item.created_at) }}</span>
          </div>
          <p class="feedback-content">{{ item.content || "（无内容）" }}</p>
        </article>
      </div>
    </template>
  </div>
</template>

<style scoped>
.feedback-filters {
  display: flex;
  flex-wrap: wrap;
  gap: 8px;
}

.feedback-wall-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(260px, 1fr));
  gap: 14px;
  align-items: start;
}

.feedback-card {
  display: flex;
  flex-direction: column;
  gap: 10px;
  padding: 20px;
}

.feedback-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.feedback-content {
  margin: 0;
  line-height: 1.7;
  font-size: 14px;
  white-space: pre-wrap;
  word-break: break-word;
}

@media (max-width: 760px) {
  .feedback-wall-grid {
    grid-template-columns: 1fr;
  }
}

/* 移动端：筛选按钮纵向全宽，卡片与重试按钮保证 44px 触控高度 */
@media (max-width: 640px) {
  .feedback-wall-page > .page-head > .btn {
    width: 100%;
    min-height: 44px;
  }

  .feedback-filters {
    flex-direction: column;
    gap: 8px;
  }

  .feedback-filters .btn {
    width: 100%;
    min-height: 44px;
  }

  .feedback-wall-page .btn-small {
    min-height: 44px;
  }

  .feedback-wall-grid {
    gap: 10px;
  }

  .feedback-card {
    padding: 16px;
  }

  .feedback-card-head {
    flex-wrap: wrap;
  }

  .feedback-content {
    overflow-wrap: anywhere;
  }
}
</style>
