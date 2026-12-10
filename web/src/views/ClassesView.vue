<script setup>
import { computed, onMounted, reactive, ref } from "vue";
import {
  createClass,
  getClass,
  getClassReport,
  joinClass,
  listClasses,
  removeClassMember,
} from "@/api/index.js";
import { useNotice } from "@/composables/ui.js";

const { notice, show, clear } = useNotice();
const classes = ref([]);
const loading = ref(true);
const selectedId = ref(0);
const detail = ref(null);
const report = ref(null);
const newName = ref("");
const joinCode = ref("");
const busy = ref(false);

const selected = computed(() => classes.value.find((item) => item.id === selectedId.value) || null);

async function loadClasses() {
  loading.value = true;
  try {
    const data = await listClasses();
    classes.value = (data && data.items) || [];
    if (!selectedId.value && classes.value.length) {
      await selectClass(classes.value[0].id);
    }
  } catch (error) {
    show(error.message || "班级列表加载失败");
  } finally {
    loading.value = false;
  }
}

let selectSeq = 0;

async function selectClass(id) {
  const seq = ++selectSeq;
  selectedId.value = id;
  detail.value = null;
  report.value = null;
  try {
    const nextDetail = await getClass(id);
    if (seq !== selectSeq) return;
    const nextReport = await getClassReport(id);
    if (seq !== selectSeq) return;
    detail.value = nextDetail;
    report.value = nextReport;
  } catch (error) {
    if (seq === selectSeq) show(error.message || "班级详情加载失败");
  }
}

async function onCreate() {
  const name = newName.value.trim();
  if (!name || busy.value) return;
  busy.value = true;
  try {
    const created = await createClass({ name });
    newName.value = "";
    await loadClasses();
    await selectClass(created.id);
    show("班级已创建", "success");
  } catch (error) {
    show(error.message || "创建失败");
  } finally {
    busy.value = false;
  }
}

async function onJoin() {
  const code = joinCode.value.trim();
  if (!code || busy.value) return;
  busy.value = true;
  try {
    const joined = await joinClass(code);
    joinCode.value = "";
    await loadClasses();
    if (joined && joined.id) await selectClass(joined.id);
    show(joined && joined.already_member ? "你已在该班级中" : "已加入班级", "success");
  } catch (error) {
    show(error.message || "加入失败");
  } finally {
    busy.value = false;
  }
}

async function onRemove(member) {
  const classId = selectedId.value;
  if (!classId || busy.value) return;
  if (!window.confirm(`把「${member.nickname || member.username}」移出班级？`)) return;
  busy.value = true;
  try {
    // 固定当前班级 id：切换班级时仍移除成员原来所属的班级。
    await removeClassMember(classId, member.id);
    await selectClass(classId);
    await loadClasses();
  } catch (error) {
    show(error.message || "移除失败");
  } finally {
    busy.value = false;
  }
}

onMounted(loadClasses);
</script>

<template>
  <section class="page">
    <div class="page-head">
      <div>
        <h1>班级 / 训练营</h1>
        <p class="page-sub">创建班级后把邀请码发给同学，对方主动加入；只有班级创建者能看报告。</p>
      </div>
      <router-link class="btn btn-secondary" to="/home">返回首页</router-link>
    </div>

    <p v-if="notice.message" class="notice" :class="`is-${notice.tone}`" role="status" @click="clear">{{ notice.message }}</p>

    <div class="class-layout">
      <aside class="card class-side">
        <h2 class="card-title">我的班级</h2>
        <p v-if="loading" class="muted">加载中…</p>
        <p v-else-if="!classes.length" class="muted">还没有班级，先建一个。</p>
        <ul v-else class="class-list">
          <li v-for="item in classes" :key="item.id">
            <button type="button" class="class-item" :class="{ active: item.id === selectedId }" @click="selectClass(item.id)">
              <span>{{ item.name }}</span>
              <span class="muted">{{ item.member_count }} 人</span>
            </button>
          </li>
        </ul>
        <div class="class-create">
          <input v-model="newName" maxlength="128" placeholder="新班级名称" @keyup.enter="onCreate" />
          <button class="btn btn-primary btn-small" type="button" :disabled="busy || !newName.trim()" @click="onCreate">新建</button>
        </div>
        <div class="class-create">
          <input v-model="joinCode" maxlength="32" placeholder="输入班级邀请码加入" @keyup.enter="onJoin" />
          <button class="btn btn-secondary btn-small" type="button" :disabled="busy || !joinCode.trim()" @click="onJoin">加入</button>
        </div>
      </aside>

      <div class="class-main">
        <p v-if="!selected" class="muted">选择或创建一个班级。</p>
        <template v-else>
          <div class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">{{ selected.name }}</h2>
                <p class="muted">{{ detail ? detail.members.length : 0 }} 位成员</p>
              </div>
            </div>
            <div v-if="detail" class="member-add">
              <span class="muted">班级邀请码：</span>
              <code class="mono">{{ detail.join_code }}</code>
              <span class="muted">把它发给同学，对方输入后即可加入。</span>
            </div>
            <div v-if="detail && detail.members.length" class="member-list">
              <div v-for="member in detail.members" :key="member.id" class="member-row">
                <span>{{ member.nickname || member.username }}</span>
                <span class="muted mono">@{{ member.username }}</span>
                <button class="btn btn-ghost btn-small" type="button" @click="onRemove(member)">移出</button>
              </div>
            </div>
            <p v-else class="muted">还没有成员。把上面的邀请码发给同学，对方在“输入班级邀请码加入”里输入即可。</p>
          </div>

          <div v-if="report" class="card">
            <div class="card-head">
              <div>
                <h2 class="card-title">班级报告</h2>
                <p class="muted">只读汇总，不含成员简历与作答全文。</p>
              </div>
            </div>
            <div class="class-stats">
              <div class="stat"><span>成员</span><strong>{{ report.summary.members }}</strong></div>
              <div class="stat"><span>已完成面试</span><strong>{{ report.summary.completed_members }}</strong></div>
              <div class="stat"><span>完成率</span><strong>{{ report.summary.completion_rate }}%</strong></div>
              <div class="stat"><span>平均分</span><strong>{{ report.summary.avg_score ?? "—" }}</strong></div>
            </div>
            <div v-if="report.summary.weak_skills.length" class="weak-skills">
              <p class="section-title">薄弱技能 Top5</p>
              <div class="chip-row">
                <span v-for="item in report.summary.weak_skills" :key="item.name" class="chip">{{ item.name }} · {{ item.count }}</span>
              </div>
            </div>
            <table class="member-table">
              <thead>
                <tr><th>成员</th><th>完成面试</th><th>平均分</th><th>最近一次</th></tr>
              </thead>
              <tbody>
                <tr v-for="member in report.members" :key="member.id">
                  <td>{{ member.nickname || member.username }}</td>
                  <td>{{ member.interviews }}</td>
                  <td>{{ member.avg_score ?? "—" }}</td>
                  <td class="mono">{{ member.last_at ? member.last_at.slice(0, 10) : "—" }}</td>
                </tr>
              </tbody>
            </table>
          </div>
        </template>
      </div>
    </div>
  </section>
</template>

<style scoped>
.class-layout {
  display: grid;
  grid-template-columns: 280px minmax(0, 1fr);
  gap: 16px;
  align-items: start;
}

.class-side {
  position: sticky;
  top: 16px;
}

.class-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin: 12px 0;
  padding: 0;
  list-style: none;
}

.class-item {
  display: flex;
  justify-content: space-between;
  width: 100%;
  padding: 8px 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  color: var(--ink);
  font-size: 13px;
  cursor: pointer;
}

.class-item.active {
  border-color: var(--accent);
}

.class-create,
.member-add {
  display: flex;
  gap: 8px;
}

.class-create input,
.member-add input {
  flex: 1;
  min-width: 0;
  height: 34px;
  padding: 0 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
  background: var(--surface);
  color: var(--ink);
}

.class-main {
  display: flex;
  flex-direction: column;
  gap: 16px;
}

.member-list {
  display: flex;
  flex-direction: column;
  gap: 6px;
  margin-top: 12px;
}

.member-row {
  display: flex;
  align-items: center;
  gap: 10px;
  padding: 6px 8px;
  border-bottom: 1px solid var(--line);
}

.member-row span:first-child {
  flex: 1;
}

.class-stats {
  display: grid;
  grid-template-columns: repeat(4, minmax(0, 1fr));
  gap: 10px;
  margin: 12px 0;
}

.class-stats .stat {
  display: flex;
  flex-direction: column;
  gap: 2px;
  padding: 10px;
  border: 1px solid var(--line);
  border-radius: 6px;
}

.class-stats span {
  color: var(--muted);
  font-size: 11px;
}

.class-stats strong {
  font-size: 18px;
}

.chip-row {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-bottom: 12px;
}

.chip {
  padding: 4px 8px;
  border: 1px solid var(--line);
  border-radius: 999px;
  font-size: 11px;
  color: var(--muted);
}

.member-table {
  width: 100%;
  border-collapse: collapse;
  font-size: 12.5px;
}

.member-table th,
.member-table td {
  padding: 8px;
  border-bottom: 1px solid var(--line);
  text-align: left;
}

@media (max-width: 860px) {
  .class-layout {
    grid-template-columns: 1fr;
  }
  .class-side {
    position: static;
  }
  .class-stats {
    grid-template-columns: repeat(2, minmax(0, 1fr));
  }
}
</style>
