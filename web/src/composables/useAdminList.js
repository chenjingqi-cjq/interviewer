/**
 * 运营后台通用列表：加载 + 分页 + 筛选 + 加载/错误态。
 *
 * 对齐原生 frontend/js/pages/admin.js 的列表行为：
 *  - 筛选变更回到第 1 页；
 *  - 空列表给占位文案（由各组件模板渲染）；
 *  - 失败时显示后端错误文案，并通过 useNotice 顶栏提示；
 *  - 旧回包不覆盖新列表（useLatestOnly 同款 token 守卫）。
 *
 * loadFn(params) 需返回 { items, total }。
 */
import { computed, reactive, ref } from "vue";
import { useNotice } from "@/composables/ui.js";

export function useAdminList(loadFn, { pageSize = 20 } = {}) {
  const items = ref([]);
  const total = ref(0);
  const page = ref(1);
  const loading = ref(false);
  const errorText = ref("");
  const filters = reactive({});
  const { showError } = useNotice();

  let token = 0;

  async function reload() {
    const current = ++token;
    loading.value = true;
    errorText.value = "";
    try {
      const data = await loadFn({ ...filters, page: page.value, page_size: pageSize });
      if (current !== token) return;
      items.value = Array.isArray(data?.items) ? data.items : [];
      total.value = Number(data?.total) || 0;
    } catch (error) {
      if (current !== token) return;
      errorText.value = (error && error.message) || "加载失败";
      showError(error);
    } finally {
      if (current === token) loading.value = false;
    }
  }

  function setPage(target) {
    page.value = target;
    reload();
  }

  function resetAndReload() {
    page.value = 1;
    reload();
  }

  const totalPages = computed(() => Math.max(1, Math.ceil(total.value / pageSize)));

  return {
    items,
    total,
    page,
    loading,
    errorText,
    filters,
    pageSize,
    totalPages,
    reload,
    setPage,
    resetAndReload,
  };
}
