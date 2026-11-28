<script setup>
import { computed, ref } from "vue";
import { useRouter } from "vue-router";
import { useAuthStore } from "@/stores/auth.js";
import { useUiStore } from "@/stores/ui.js";

const router = useRouter();
const auth = useAuthStore();
const ui = useUiStore();

const checked = ref(false);
const busy = ref(false);
const message = ref("");

const version = computed(() => (auth.legal && auth.legal.terms_version) || "");

async function accept() {
  if (!checked.value || busy.value) {
    return;
  }
  busy.value = true;
  message.value = "";
  try {
    await auth.acceptLegal(version.value);
  } catch (error) {
    message.value = (error && error.message) || "提交失败，请稍后重试";
    busy.value = false;
  }
}

async function signOut() {
  await auth.logout();
  router.push("/login");
}
</script>

<template>
  <section class="page legal-gate">
    <div class="card legal-gate-card">
      <span class="badge badge-ongoing">使用前确认</span>
      <h1 class="legal-gate-title">请阅读并同意相关协议</h1>
      <p class="muted">依据《个人信息保护法》等法律法规要求，使用本产品前需取得你的明确同意。</p>
      <ul class="legal-gate-points">
        <li>仅收集完成模拟面试所必需的账号、简历、作答与评分数据；</li>
        <li>
          视频录制默认关闭；开启后作答录像保存在本服务器与浏览器本地，保留
          {{ ui.videoRetentionLabel }}后自动清理；
        </li>
        <li>AI 评分与评语仅用于练习参考，不构成真实录用结论；</li>
        <li>你可随时导出、删除数据或申请注销账号。</li>
      </ul>
      <div class="legal-gate-docs">
        <RouterLink to="/legal/terms" target="_blank" rel="noopener">《用户协议》</RouterLink>
        <RouterLink to="/legal/privacy" target="_blank" rel="noopener">《隐私政策》</RouterLink>
        <RouterLink to="/legal/compliance" target="_blank" rel="noopener">《合规与合法性声明》</RouterLink>
      </div>
      <label class="legal-gate-check">
        <input v-model="checked" type="checkbox" />
        <span>我已阅读并同意上述协议{{ version ? `（${version}）` : "" }}</span>
      </label>
      <div v-if="message" class="alert alert-error" role="alert">{{ message }}</div>
      <div class="actions">
        <button class="btn btn-primary" type="button" :disabled="!checked || busy" @click="accept">
          {{ busy ? "提交中…" : "同意并继续" }}
        </button>
        <button class="btn btn-secondary" type="button" @click="signOut">退出登录</button>
      </div>
    </div>
  </section>
</template>
