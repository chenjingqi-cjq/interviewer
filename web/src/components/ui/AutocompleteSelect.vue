<script setup>
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from "vue";

const props = defineProps({
  modelValue: { type: String, default: "" },
  fetchSuggestions: { type: Function, required: true },
  placeholder: { type: String, default: "输入关键词搜索岗位…" },
  label: { type: String, default: "岗位名称" },
  limit: { type: Number, default: 15 },
  // 当候选列表外选中某个岗位时，可通过此 prop 外部控制已选中项的完整数据
  selectedItem: { type: Object, default: null },
  // 是否允许手动输入任意值（不选下拉项也能填入）
  allowCustom: { type: Boolean, default: true },
});

const emit = defineEmits(["update:modelValue", "select", "input"]);

const input = ref("");
const suggestions = ref([]);
const loading = ref(false);
const open = ref(false);
const highlightedIndex = ref(-1);
const container = ref(null);
let debounceTimer = null;
let requestSeq = 0;
// 每个实例独立的 listbox id，页面内多个下拉不会互相覆盖 ARIA 关联。
const listboxId = `autocomplete-listbox-${Math.random().toString(36).slice(2, 9)}`;

// 外部 modelValue 同步到内部 input（仅当初始化或外部选中项变更时）
watch(
  () => props.modelValue,
  (val) => {
    if (val !== input.value) input.value = val || "";
  },
  { immediate: true },
);

const hasItems = computed(() => suggestions.value.length > 0);

const HTML_ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };

function escapeHtml(value) {
  return String(value == null ? "" : value).replace(
    /[&<>"']/g,
    (ch) => HTML_ESCAPES[ch],
  );
}

function renderHighlight(text, q) {
  const raw = String(text == null ? "" : text);
  if (!q) return escapeHtml(raw);
  const safe = String(q).replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const re = new RegExp(`(${safe})`, "gi");
  // 用分隔后的下标判断命中段，避免复用带 g 的正则 test() 造成 lastIndex 串位；
  // 同时对所有片段做 HTML 转义，防止岗位标题注入脚本。
  return raw
    .split(re)
    .map((part, index) =>
      index % 2 === 1 ? `<mark>${escapeHtml(part)}</mark>` : escapeHtml(part),
    )
    .join("");
}

async function runFetch(q) {
  const seq = ++requestSeq;
  loading.value = true;
  try {
    const data = await props.fetchSuggestions(q, props.limit);
    if (seq !== requestSeq) return; // 旧请求结果丢弃
    suggestions.value = Array.isArray(data) ? data : [];
  } catch (_err) {
    if (seq !== requestSeq) return;
    suggestions.value = [];
  } finally {
    if (seq === requestSeq) loading.value = false;
  }
}

function onInputChange(e) {
  const val = e.target.value;
  input.value = val;
  emit("input", val);
  emit("update:modelValue", val);

  if (debounceTimer) clearTimeout(debounceTimer);
  if (!val.trim()) {
    suggestions.value = [];
    open.value = false;
    highlightedIndex.value = -1;
    return;
  }
  debounceTimer = setTimeout(() => {
    runFetch(val.trim()).then(() => {
      open.value = true;
      highlightedIndex.value = -1;
    });
  }, 150);
}

function onFocus() {
  if (input.value.trim() && suggestions.value.length) {
    open.value = true;
  }
}

function selectItem(item) {
  input.value = item.title;
  emit("update:modelValue", item.title);
  emit("select", item);
  open.value = false;
  highlightedIndex.value = -1;
}

function onMouseDownItem(item, e) {
  // 用 mousedown 而不是 click，避免 input 先 blur 关闭下拉
  e.preventDefault();
  selectItem(item);
}

function onKeyDown(e) {
  if (!open.value && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
    if (input.value.trim() && suggestions.value.length === 0) {
      runFetch(input.value.trim()).then(() => {
        open.value = true;
        highlightedIndex.value = e.key === "ArrowDown" ? 0 : suggestions.value.length - 1;
      });
      e.preventDefault();
    } else if (suggestions.value.length > 0) {
      open.value = true;
      highlightedIndex.value = e.key === "ArrowDown" ? 0 : suggestions.value.length - 1;
      e.preventDefault();
    }
    return;
  }

  if (!open.value) return;

  if (e.key === "ArrowDown") {
    e.preventDefault();
    highlightedIndex.value = (highlightedIndex.value + 1) % suggestions.value.length;
  } else if (e.key === "ArrowUp") {
    e.preventDefault();
    highlightedIndex.value =
      highlightedIndex.value <= 0 ? suggestions.value.length - 1 : highlightedIndex.value - 1;
  } else if (e.key === "Enter") {
    if (highlightedIndex.value >= 0 && highlightedIndex.value < suggestions.value.length) {
      e.preventDefault();
      selectItem(suggestions.value[highlightedIndex.value]);
    }
  } else if (e.key === "Escape") {
    e.preventDefault();
    open.value = false;
    highlightedIndex.value = -1;
  }
}

function onClickOutside(e) {
  if (container.value && !container.value.contains(e.target)) {
    open.value = false;
    highlightedIndex.value = -1;
  }
}

onMounted(() => {
  document.addEventListener("mousedown", onClickOutside);
});

onBeforeUnmount(() => {
  document.removeEventListener("mousedown", onClickOutside);
  if (debounceTimer) clearTimeout(debounceTimer);
});
</script>

<template>
  <div ref="container" class="autocomplete-wrap">
    <input
      class="autocomplete-input"
      :value="input"
      :placeholder="placeholder"
      type="text"
      autocomplete="off"
      role="combobox"
      :aria-expanded="open && hasItems"
      :aria-controls="listboxId"
      :aria-activedescendant="highlightedIndex >= 0 ? `${listboxId}-opt-${highlightedIndex}` : undefined"
      @input="onInputChange"
      @focus="onFocus"
      @keydown="onKeyDown"
    />
    <div v-if="open && (loading || hasItems || (!loading && input.trim()))" class="autocomplete-panel">
      <div v-if="loading" class="autocomplete-status">搜索中…</div>
      <ul v-else-if="hasItems" :id="listboxId" role="listbox" class="autocomplete-list">
        <li
          v-for="(item, idx) in suggestions"
          :key="item.id"
          :id="`${listboxId}-opt-${idx}`"
          role="option"
          :aria-selected="idx === highlightedIndex"
          class="autocomplete-item"
          :class="{ 'is-highlighted': idx === highlightedIndex }"
          @mouseenter="highlightedIndex = idx"
          @mousedown="onMouseDownItem(item, $event)"
        >
          <div class="autocomplete-item-title" v-html="renderHighlight(item.title, input)"></div>
          <div class="autocomplete-item-meta">
            <span v-if="item.company" class="autocomplete-company">{{ item.company }}</span>
            <span v-if="item.domain" class="autocomplete-domain">{{ item.domain }}</span>
          </div>
        </li>
      </ul>
      <div v-else-if="input.trim()" class="autocomplete-status">无匹配岗位{{ allowCustom ? "，可手动输入" : "" }}</div>
    </div>
  </div>
</template>

<style scoped>
.autocomplete-wrap {
  position: relative;
  width: 100%;
}
.autocomplete-input {
  width: 100%;
  box-sizing: border-box;
  padding: 10px 12px;
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  font-size: 14px;
  transition: border-color 0.15s, box-shadow 0.15s;
  background: var(--surface);
  color: var(--text);
  font-family: inherit;
}
.autocomplete-input:focus-visible {
  border-color: var(--line-strong);
  outline: 2px solid var(--signal);
  outline-offset: 1px;
}
.autocomplete-panel {
  position: absolute;
  top: calc(100% + 4px);
  left: 0;
  right: 0;
  z-index: 1000;
  background: var(--surface);
  border: 1px solid var(--line);
  border-radius: var(--r-sm);
  box-shadow: var(--shadow-card);
  max-height: 320px;
  overflow-y: auto;
}
.autocomplete-status {
  padding: 12px 14px;
  color: var(--text-muted);
  font-size: 13px;
  text-align: center;
}
.autocomplete-list {
  list-style: none;
  margin: 0;
  padding: 0;
}
.autocomplete-item {
  padding: 10px 14px;
  cursor: pointer;
  border-bottom: 1px solid var(--line);
  transition: background 0.1s;
}
.autocomplete-item:last-child {
  border-bottom: none;
}
.autocomplete-item:hover,
.autocomplete-item.is-highlighted {
  background: var(--surface-soft);
}
.autocomplete-item-title {
  font-size: 14px;
  color: var(--text);
  font-weight: 500;
}
.autocomplete-item-title mark {
  background: color-mix(in srgb, var(--signal) 24%, transparent);
  color: inherit;
  padding: 0;
}
.autocomplete-item-meta {
  margin-top: 4px;
  display: flex;
  gap: 8px;
  font-size: 12px;
  color: var(--text-muted);
}
.autocomplete-company {
  color: var(--text-soft);
}
.autocomplete-domain {
  color: var(--signal-deep);
}
</style>
