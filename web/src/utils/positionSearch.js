import { autocompletePositions, getPosition } from "@/api/index.js";

/** 岗位名称实时搜索：直接走后端 autocomplete 接口。 */
export function fetchPositionSuggestions(q, limit = 15) {
  return autocompletePositions(q, limit);
}

/** 在本地岗位模板中模糊匹配标题 / 行业 / JD 文本。 */
function matchTemplates(templates, keyword) {
  const q = String(keyword || "").trim().toLowerCase();
  if (!q) return [];
  return (Array.isArray(templates) ? templates : [])
    .filter((tpl) => [tpl.title, tpl.domain_label, tpl.jd_text].join(" ").toLowerCase().includes(q))
    .slice(0, 5)
    .map((tpl) => ({
      id: `tpl-${tpl.id}`,
      title: tpl.title,
      company: tpl.builtin ? "内置模板" : "我的模板",
      domain: tpl.domain_label || "",
      skills: tpl.skills || [],
      template: tpl,
    }));
}

/** JD 搜索候选：本地岗位模板 + 岗位库。 */
export async function fetchJdSuggestions(q, limit = 15, templates = []) {
  const tplItems = matchTemplates(templates, q);
  let positions = [];
  try {
    positions = await autocompletePositions(q, Math.max(1, limit - tplItems.length));
  } catch (_error) {
    positions = [];
  }
  return [...tplItems, ...positions].slice(0, limit);
}

/** 选中候选后解析出可回填的岗位名称与 JD 文本。 */
export async function resolveJdItem(item) {
  if (item && item.template) {
    return {
      jdText: item.template.jd_text || "",
      title: item.template.title || "",
      domain: item.template.domain || "",
    };
  }
  const detail = await getPosition(item.id);
  return { jdText: detail.jd_text || "", title: detail.title || "", domain: detail.domain || "" };
}
