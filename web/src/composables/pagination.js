/**
 * 列表分页与视图状态恢复。
 *
 * 分页信息统一算：total / page_size 决定页数，越界页码一次收敛，
 * 避免出现「筛选后停在第 5 页却只有 2 页」的空列表。
 */
import { reactive, watch } from "vue";
import { readJson, writeJson } from "@/utils/storage.js";

export function useViewStorage(key, defaults) {
  const state = reactive({ ...defaults, ...readJson(sessionStorage, key, {}) });

  function persist() {
    writeJson(sessionStorage, key, state);
  }

  watch(state, persist, { deep: true });

  return { state, persist };
}

export function usePagination(pageSize = 20) {
  const pager = reactive({ page: 1, pageSize, total: 0, totalPages: 1 });

  function sync(total) {
    pager.total = Number(total) || 0;
    const size = Number(pager.pageSize) || Number(pageSize) || 20;
    pager.totalPages = Math.max(1, Math.ceil(pager.total / size));
    if (pager.page > pager.totalPages) {
      pager.page = pager.totalPages;
    }
    return pager;
  }

  function reset() {
    pager.page = 1;
  }

  return { pager, sync, reset };
}
