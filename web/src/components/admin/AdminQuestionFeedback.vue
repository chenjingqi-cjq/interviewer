<script setup>
import { computed, onMounted, ref } from "vue";
import { deleteAdminQuestion, getAdminQuestionFeedback } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";

const { show, showError } = useNotice();

const rows = ref([]);
const loading = ref(false);
const errorText = ref("");
const removingId = ref(null);

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getAdminQuestionFeedback({ days: 30 });
    rows.value = Array.isArray(data) ? data : Array.isArray(data && data.items) ? data.items : [];
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
    showError(error);
  } finally {
    loading.value = false;
  }
}
onMounted(load);

/* ---- 按列排序 ---- */
const sortKey = ref("irrelevant");
const sortDir = ref("desc");

function toggleSort(key) {
  if (sortKey.value === key) {
    sortDir.value = sortDir.value === "asc" ? "desc" : "asc";
    return;
  }
  sortKey.value = key;
  // 文本默认升序，标记数默认降序（先看问题最多的）。
  sortDir.value = key === "text" ? "asc" : "desc";
}

function sortMark(key) {
  if (sortKey.value !== key) return "";
  return sortDir.value === "asc" ? " ▲" : " ▼";
}

const sortedRows = computed(() => {
  const list = rows.value.slice();
  const key = sortKey.value;
  if (!key) return list;
  const dir = sortDir.value === "asc" ? 1 : -1;
  return list.sort((a, b) => {
    if (key === "text") {
      return String(a.text || "").localeCompare(String(b.text || ""), "zh-CN") * dir;
    }
    return ((Number(a[key]) || 0) - (Number(b[key]) || 0)) * dir;
  });
});

const totalMarks = computed(() =>
  rows.value.reduce(
    (sum, row) =>
      sum +
      (Number(row.irrelevant) || 0) +
      (Number(row.too_high) || 0) +
      (Number(row.too_low) || 0),
    0,
  ),
);

/* ---- 下架 ---- */
async function removeRow(row) {
  if (row.question_id === null || row.question_id === undefined) {
    showError({ message: "该题目缺少 ID，无法下架" });
    return;
  }
  if (!window.confirm(`确认下架该题目？下架后新面试不再出现。\n\n${row.text || ""}`)) {
    return;
  }
  removingId.value = row.question_id;
  try {
    await deleteAdminQuestion(row.question_id);
    show("题目已下架", "success");
    await load();
  } catch (error) {
    showError(error);
  } finally {
    removingId.value = null;
  }
}
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">被标记题目</h2>
        <p class="muted">
          近 30 天用户对单题的反馈聚合，共 {{ rows.length }} 题 / {{ totalMarks }} 次标记；点击表头可按列排序。
        </p>
      </div>
    </div>

    <div v-if="loading" class="loading">加载中…</div>
    <div v-else-if="errorText" class="alert-box error">
      加载失败：{{ errorText }}
      <button type="button" class="btn btn-secondary btn-small" style="margin-left: 10px" @click="load">
        重试
      </button>
    </div>
    <div v-else-if="!sortedRows.length" class="empty-state">
      <div class="empty-title">暂无被标记题目</div>
      <p class="empty-text">近 30 天没有用户提交题目级反馈，继续保持。</p>
    </div>
    <div v-else class="admin-table-wrap">
      <table class="admin-table">
        <thead>
          <tr>
            <th class="sortable" title="点击排序" @click="toggleSort('text')">
              题目文本{{ sortMark("text") }}
            </th>
            <th class="sortable marks" title="点击排序" @click="toggleSort('irrelevant')">
              不相关{{ sortMark("irrelevant") }}
            </th>
            <th class="sortable marks" title="点击排序" @click="toggleSort('too_high')">
              评分偏高{{ sortMark("too_high") }}
            </th>
            <th class="sortable marks" title="点击排序" @click="toggleSort('too_low')">
              评分偏低{{ sortMark("too_low") }}
            </th>
            <th class="marks">操作</th>
          </tr>
        </thead>
        <tbody>
          <tr v-for="(row, index) in sortedRows" :key="row.question_id ?? index">
            <td class="question-text">{{ row.text || "—" }}</td>
            <td class="marks">{{ Number(row.irrelevant) || 0 }}</td>
            <td class="marks">{{ Number(row.too_high) || 0 }}</td>
            <td class="marks">{{ Number(row.too_low) || 0 }}</td>
            <td class="marks">
              <button
                type="button"
                class="btn btn-secondary btn-small"
                :disabled="removingId === row.question_id"
                @click="removeRow(row)"
              >
                {{ removingId === row.question_id ? "下架中…" : "下架" }}
              </button>
            </td>
          </tr>
        </tbody>
      </table>
    </div>
  </div>
</template>

<style scoped>
.sortable {
  cursor: pointer;
  user-select: none;
  white-space: nowrap;
}

.sortable:hover {
  color: var(--text);
}

.marks {
  text-align: center;
  white-space: nowrap;
}

.question-text {
  min-width: 260px;
  line-height: 1.5;
}
</style>
