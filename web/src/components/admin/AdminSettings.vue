<script setup>
import { reactive, ref } from "vue";
import { getAdminSettings, saveAdminSettings } from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";

const { show, showError } = useNotice();

const items = ref([]);
const values = reactive({});
const loading = ref(false);
const saving = ref(false);
const errorText = ref("");

function isBool(item) {
  return item.type === "bool";
}
function isChecked(item) {
  return values[item.key] === "1" || values[item.key] === "true";
}

async function load() {
  loading.value = true;
  errorText.value = "";
  try {
    const data = await getAdminSettings();
    items.value = Array.isArray(data.items) ? data.items : [];
    for (const item of items.value) {
      values[item.key] = item.value;
    }
  } catch (error) {
    errorText.value = (error && error.message) || "加载失败";
    showError(error);
  } finally {
    loading.value = false;
  }
}

async function save() {
  saving.value = true;
  try {
    await saveAdminSettings({ ...values });
    show("参数已保存", "success");
    await load();
  } catch (error) {
    showError(error);
  } finally {
    saving.value = false;
  }
}

load();
</script>

<template>
  <div class="card">
    <div class="card-head">
      <div>
        <h2 class="card-title">系统参数</h2>
        <p class="muted">保存后立即生效：注册与游客开关、每人每日面试上限（0 表示不限制）</p>
      </div>
      <button type="button" class="btn btn-primary btn-small" :disabled="saving" @click="save">保存参数</button>
    </div>

    <div class="admin-settings-form">
      <div v-if="loading" class="loading">加载中…</div>
      <div v-else-if="errorText" class="alert-box error">加载失败：{{ errorText }}</div>
      <div v-else-if="!items.length" class="empty-state"><p class="empty-text">暂无可配置参数</p></div>
      <template v-else>
        <label v-for="item in items.filter(isBool)" :key="item.key" class="admin-switch-row">
          <input type="checkbox" :checked="isChecked(item)" @change="values[item.key] = $event.target.checked ? '1' : '0'" />
          <span class="admin-switch-text">
            <strong>{{ item.label }}</strong>
            <span class="muted">{{ item.description || "" }}</span>
          </span>
        </label>
        <div v-for="item in items.filter(i => !isBool(i))" :key="item.key" class="field">
          <label class="label">{{ item.label }}</label>
          <input type="number" min="0" max="1000" step="1" v-model="values[item.key]" />
          <div class="field-hint muted">{{ item.description || "" }}</div>
        </div>
      </template>
    </div>
  </div>
</template>
