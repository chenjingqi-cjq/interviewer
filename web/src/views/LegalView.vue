<script setup>
import { computed, onMounted, ref, watch } from "vue";
import { useRoute } from "vue-router";
import { getLegalMeta } from "@/api/index.js";
import { localeState } from "@/i18n/index.js";
import { LEGAL_DOCS_EN } from "@/fixtures/legalDocsEn.js";

const FALLBACK_VERSION = "v1.3";
const FALLBACK_UPDATED_AT = "2026-11-22";

const DOCS = [
  {
    key: "terms",
    title: "用户协议",
    summary: "使用本产品前请完整阅读。继续使用即表示你已理解并同意本协议。",
    body: `
      <h2>一、协议范围与接受</h2>
      <p>本协议是你与「AI 求职面试官」（以下简称“本产品”）之间关于使用本产品服务的约定。你在注册、登录或使用本产品前，需阅读并勾选同意本协议与《隐私政策》；勾选同意后，协议即对你生效。</p>
      <p>若你不同意本协议任何内容，请停止注册或使用本产品。</p>

      <h2>二、服务内容</h2>
      <ul>
        <li>基于你提供的简历、目标岗位与职位描述（JD）生成模拟面试题目；</li>
        <li>记录你的作答并生成六维评分报告、薄弱知识点与训练计划；</li>
        <li>提供简历诊断、专项练习、历史复盘等辅助功能。</li>
      </ul>
      <p class="legal-strong">本产品是求职练习工具。评分、评语与“录用建议”均由算法或 AI 生成，仅用于练习参考，不构成任何真实招聘、录用、薪酬或法律结论，也不替代用人单位的人工判断。</p>

      <h2>三、账号注册与安全</h2>
      <ul>
        <li>你应提供真实、合法的注册信息，并妥善保管账号与密码；</li>
        <li>账号仅限本人使用，不得出租、出借、转让或出售；</li>
        <li>发现账号被盗用或存在安全漏洞，请立即修改密码并通过反馈入口告知我们；</li>
        <li>为保障账号安全，连续多次密码错误会触发临时锁定。</li>
      </ul>

      <h2>四、用户行为规范</h2>
      <p>你在使用本产品时不得实施下列行为：</p>
      <ul>
        <li>上传、发布违反法律法规或公序良俗的内容，包括但不限于涉政敏感、暴力、色情、歧视、诈骗信息；</li>
        <li>上传他人简历、身份信息或未经授权的商业秘密；</li>
        <li>使用自动化脚本、爬虫等方式批量注册、批量请求或干扰服务正常运行；</li>
        <li>反向工程、破解、绕过产品的内容审核与权限控制；</li>
        <li>将本产品用于代写简历欺诈、代考、商业转售等不当用途。</li>
      </ul>
      <p>出现上述行为时，我们有权限制功能、暂停或终止服务，并依法保留相关记录。</p>

      <h2>五、AI 生成内容说明</h2>
      <ul>
        <li>题目、评语、报告与建议可能不准确、不完整或带有偏差，你需要结合自身情况独立判断；</li>
        <li>AI 生成内容不构成职业规划、法律、医疗或心理方面的专业意见；</li>
        <li>请勿在作答中填写身份证号、银行卡号、账号密码等与面试无关的敏感信息。</li>
      </ul>

      <h2>六、知识产权</h2>
      <p>本产品的软件、界面、题库模板与文档的知识产权归产品方所有。你上传的简历、作答内容归你所有；你授予我们为提供服务所必需的存储、处理与展示权限。你导出或删除数据后，该授权随之终止（法律法规要求留存的除外）。</p>

      <h2>七、服务变更、中断与终止</h2>
      <ul>
        <li>我们可能因升级、维护或不可抗力暂停服务，并将尽力提前告知；</li>
        <li>你可以随时在「个人中心」申请注销账号，注销设有 7 天冷静期，期满后永久删除账号与数据；</li>
        <li>你严重违反本协议时，我们可终止向你提供服务。</li>
      </ul>

      <h2>八、责任限制</h2>
      <p>因你自身操作不当、设备或网络故障、第三方服务异常导致的服务中断或数据损失，我们在法律允许范围内不承担责任。我们建议你定期使用「导出我的数据」备份重要内容。</p>

      <h2>九、协议更新</h2>
      <p>协议内容更新时，我们会更新版本号与更新时间，并在你下次登录时要求重新阅读并同意。若你不同意更新后的协议，可以停止使用并申请注销账号。</p>

      <h2>十、法律适用与争议解决</h2>
      <p>本协议适用中华人民共和国法律。因本协议产生的争议，双方应友好协商；协商不成的，可依法向产品运营方所在地有管辖权的人民法院提起诉讼。</p>

      <h2>十一、联系方式</h2>
      <p>如对本协议有疑问，可通过产品内「反馈」入口提交，或联系产品运营方。</p>
    `,
  },
  {
    key: "privacy",
    title: "隐私政策",
    summary: "说明我们收集哪些信息、如何使用与保存、你享有哪些权利。",
    body: `
      <p>我们重视你的个人信息保护。本政策依据《中华人民共和国个人信息保护法》《数据安全法》《网络安全法》等法律法规，说明本产品如何处理你的个人信息。</p>

      <h2>一、我们收集的信息</h2>
      <div class="legal-table-wrap">
        <table class="legal-table">
          <thead>
            <tr><th>类别</th><th>具体内容</th><th>使用目的</th><th>是否必需</th></tr>
          </thead>
          <tbody>
            <tr><td>账号信息</td><td>用户名、密码（仅保存单向哈希）、昵称、手机号（可选绑定，展示时脱敏）、微信 OpenID（如使用微信登录）</td><td>注册登录、账号安全、找回与通知</td><td>必需</td></tr>
            <tr><td>简历与岗位材料</td><td>你上传的简历文件及其解析文本、目标岗位、职位描述（JD）</td><td>生成诊断结果与面试题目</td><td>使用相关功能时必需</td></tr>
            <tr><td>面试记录</td><td>题目、作答文本或语音转写文本、作答耗时、评分明细、报告与训练计划</td><td>生成报告、复盘与训练建议</td><td>使用相关功能时必需</td></tr>
            <tr><td>音视频</td><td>音视频采集授权通过后，用于设备检测、试录回放与语音作答的摄像头/麦克风实时画面；以及你在单场面试中开启「视频录制」后采集的作答录像</td><td>实时画面仅在本机处理与回放，不上传、不进入报告；作答录像保存在服务器，供你在任意设备回放与复盘</td><td>否（音视频采集为单独授权项，可跳过或随时撤回；未授权时全程纯文本作答，不请求摄像头与麦克风）</td></tr>
            <tr><td>反馈信息</td><td>你提交的反馈内容与可选联系方式</td><td>问题处理与服务改进</td><td>否</td></tr>
            <tr><td>授权与审计</td><td>协议同意的版本与时间、敏感操作日志（如数据导出、注销、权限变更）</td><td>合规留痕与安全审计</td><td>必需</td></tr>
            <tr><td>设备与访问信息</td><td>访问时间、请求路径、错误标识等运行日志</td><td>故障排查与安全防护</td><td>必需</td></tr>
            <tr><td>匿名访问统计</td><td>未登录时在浏览器本地随机生成的匿名标识，以及页面访问、入口点击等浅层行为</td><td>统计首页曝光与入口转化，不用于识别个人</td><td>否</td></tr>
          </tbody>
        </table>
      </div>
      <p>我们不会收集与面试练习无关的通讯录、短信、精确位置、相册等信息。</p>

      <h2>二、信息如何使用</h2>
      <ul>
        <li>提供面试出题、评分、报告与训练计划等核心功能；</li>
        <li>保障账号与系统安全，识别异常登录与滥用行为；</li>
        <li>在你反馈问题时定位与修复缺陷；</li>
        <li>生成去标识化的汇总统计（如功能使用量），不用于识别个人。</li>
      </ul>
      <p>我们不会将你的个人信息用于广告推送，也不会出售你的个人信息。</p>

      <h2>三、存储地点与保存期限</h2>
      <ul>
        <li>当前版本的数据保存在部署本产品的服务器本地数据库中；若后续迁移至云服务，我们将同步更新本政策；</li>
        <li>面试报告默认保存 730 天，统计与审计日志默认保存 180 天，到期自动清理；</li>
        <li>登录会话与短信验证码在过期或撤销后由系统自动删除，不再保留凭证；后台任务运行记录保留 30 天；</li>
        <li>作答录像保存在部署本产品的服务器上，同时在浏览器本地留存一份用于离线回放；默认 30 天后自动清理，删除单场面试、清空面试数据或账号注销到期时同步删除；未开启视频录制的面试不采集、不上传；</li>
        <li>数据库备份默认保留最近 7 份，用于故障恢复；</li>
        <li>你申请注销账号后，账号与全部关联数据在 7 天冷静期结束后永久删除。</li>
      </ul>

      <h2>四、委托处理与第三方共享</h2>
      <ul>
        <li>若部署方配置了第三方大模型服务，你的作答文本与题目上下文会发送给该服务用于生成评分与评语；该配置由部署方决定，未配置时使用本地规则引擎；</li>
        <li>使用微信登录时，我们会从微信获取 OpenID 用于识别账号；</li>
        <li>除法律法规要求或你另行同意外，我们不会向其他第三方提供你的个人信息。</li>
      </ul>

      <h2>五、Cookie 与本地存储</h2>
      <ul>
        <li>登录令牌与基础用户信息保存在浏览器 localStorage，用于维持登录状态；退出登录或注销后清除；</li>
        <li>未登录访问时，localStorage 会保存一个随机匿名标识，仅用于访问统计去重，不清除浏览器数据时会持续保留；</li>
        <li>作答录像在浏览器 IndexedDB 留存一份本机副本，用于离线回放与加速；服务器另存一份，回放时优先本机、本机缺失再取服务器；</li>
        <li>未提交的作答与追问内容以草稿形式临时保存在浏览器 sessionStorage，仅用于刷新或误关页面后恢复本题输入，不会上传；提交成功、跳过本题、重置作答或结束面试时立即删除，关闭标签页后浏览器也会自动清除；</li>
        <li>我们不使用第三方广告或统计 Cookie。</li>
      </ul>

      <h2>六、你的权利</h2>
      <ul>
        <li><strong>查阅与导出</strong>：在「个人中心 → 数据与隐私」使用「导出我的数据」，可下载包含账号、简历、面试、报告、训练计划、反馈与授权记录的 JSON 文件；</li>
        <li><strong>更正</strong>：在个人中心修改昵称、绑定手机号；</li>
        <li><strong>删除</strong>：可删除单场面试或清空全部面试数据；</li>
        <li><strong>撤回同意</strong>：可在个人中心撤回音视频采集、AI 评估等单项授权，撤回后将无法使用对应功能；音视频采集在面试前即可选择不勾选，跳过后面试全程为纯文本作答；撤回音视频采集授权会同时删除服务器上与你本机的作答录像；</li>
        <li><strong>注销</strong>：提交注销申请后有 7 天冷静期，期间登录即可撤销；</li>
        <li><strong>投诉与咨询</strong>：通过产品内「反馈」入口提交。</li>
      </ul>

      <h2>七、未成年人保护</h2>
      <p>本产品面向年满 18 周岁、有求职需求的用户。未满 18 周岁的，应在监护人同意与指导下使用。</p>

      <h2>八、安全措施</h2>
      <ul>
        <li>密码使用单向哈希存储，登录失败次数超限会临时锁定；</li>
        <li>后台功能按角色权限控制，越权访问会记录审计日志；</li>
        <li>数据备份采用一致性快照并做完整性校验；</li>
        <li>如发生个人信息泄露等安全事件，我们将依法及时告知并采取补救措施。</li>
      </ul>

      <h2>九、政策更新与联系我们</h2>
      <p>本政策更新时会提升版本号并更新日期，重大变更会在你下次登录时要求重新同意。对本政策有任何疑问，可通过「反馈」入口联系我们。</p>
    `,
  },
  {
    key: "compliance",
    title: "合规与合法性声明",
    summary: "关于 AI 生成内容标识、内容审核、数据安全与自动化评分的说明。",
    body: `
      <h2>一、编制依据</h2>
      <p>本产品在设计与运营中参照下列法律法规及标准的相关要求：</p>
      <ul>
        <li>《中华人民共和国个人信息保护法》</li>
        <li>《中华人民共和国数据安全法》</li>
        <li>《中华人民共和国网络安全法》</li>
        <li>《生成式人工智能服务管理暂行办法》</li>
        <li>《信息安全技术 个人信息安全规范》（GB/T 35273）</li>
      </ul>

      <h2>二、AI 生成内容合规</h2>
      <ul>
        <li>报告中的评语、建议与结论均由算法或大模型生成，页面明确标注为「AI 生成」，请勿将其视为真实评价；</li>
        <li>评分结论仅用于求职练习，不作为任何用人单位的录用、晋升或淘汰依据；</li>
        <li>我们对生成内容设置敏感词过滤与人工抽检机制，发现违法违规内容会及时处置。</li>
      </ul>

      <h2>三、内容安全</h2>
      <ul>
        <li>面试题目与报告生成后会经过敏感词库校验，命中内容进入人工审核队列；</li>
        <li>运营后台支持按待审队列查看命中原因，并执行「通过」或「下架」处置；</li>
        <li>用户可通过「反馈」入口举报不当内容，我们会记录并跟进处理。</li>
      </ul>

      <h2>四、数据安全</h2>
      <ul>
        <li><strong>最小必要</strong>：仅收集完成面试练习所必需的信息；视频录制默认关闭，只在你为某场面试主动开启后才采集并上传该场作答录像；</li>
        <li><strong>录像访问控制</strong>：作答录像仅本人可读取，回放接口逐次校验面试归属，非本人访问统一返回 404，且不对外暴露磁盘路径；</li>
        <li><strong>访问控制</strong>：运营后台按角色与模块授权，未授权访问返回 403 并写入审计日志；</li>
        <li><strong>审计留痕</strong>：数据导出、删除、注销、权限变更等敏感操作均记录操作人、对象与时间；</li>
        <li><strong>备份与恢复</strong>：数据库按日备份并校验完整性，保留最近 7 份；</li>
        <li><strong>传输安全</strong>：公网部署时应启用 HTTPS，避免账号口令与作答内容在传输中被窃听。</li>
      </ul>

      <h2>五、自动化评分说明</h2>
      <ul>
        <li>评分维度包括专业知识、逻辑表达、沟通表达、岗位匹配、问题解决与职业素养等，权重可在运营后台配置；</li>
        <li>评分基于你的作答文本与题目要求计算，可能受作答长度、语音转写质量等因素影响；</li>
        <li>如你认为评分明显有误，可通过「反馈」入口提交申诉，我们会人工核查并回复。</li>
      </ul>

      <h2>六、声明与限制</h2>
      <ul>
        <li>本产品为求职练习工具，不提供招聘中介、职业介绍或人事决策服务；</li>
        <li>本页面内容为产品合规说明，不构成法律意见；如你在具体场景中需要法律判断，请咨询专业人士；</li>
        <li>本产品当前未取得等级保护测评、ISO 认证等第三方资质，相关合规状态以运营方实际披露为准。</li>
      </ul>

      <h2>七、举报与申诉渠道</h2>
      <p>发现违法不良信息、个人信息被不当处理、评分或内容存在问题时，可通过产品内「反馈」入口提交，注明「举报」或「申诉」字样，我们会按流程核实处理。</p>
    `,
  },
];

const route = useRoute();
const version = ref(FALLBACK_VERSION);
const updatedAt = ref(FALLBACK_UPDATED_AT);
const english = computed(() => localeState.locale === "en");

/** 英文界面使用英文文档；中文为正式文本。 */
const docs = computed(() =>
  DOCS.map((doc) => {
    const en = LEGAL_DOCS_EN[doc.key];
    return english.value && en
      ? { ...doc, title: en.title || doc.title, summary: en.summary || doc.summary, body: en.body || doc.body }
      : doc;
  }),
);

const activeDoc = computed(
  () => docs.value.find((doc) => doc.key === route.params.kind) || docs.value[0],
);

onMounted(async () => {
  try {
    const meta = await getLegalMeta();
    if (meta && meta.terms_version) version.value = meta.terms_version;
    if (meta && meta.updated_at) updatedAt.value = meta.updated_at;
  } catch (_error) {
    // 保持回退版本
  }
});

// 路由参数变化时让文档切换（router-link 已处理导航，这里仅确保滚动到顶部）
watch(
  () => route.params.kind,
  () => {
    window.scrollTo({ top: 0 });
  },
);
</script>

<template>
  <section class="page legal-page">
    <div class="page-head">
      <div>
        <h1>法律与合规</h1>
        <p class="page-sub">协议版本 {{ version }} · 更新于 {{ updatedAt }} · 登录与使用本产品前请完整阅读</p>
      </div>
      <div class="actions">
        <router-link class="btn btn-secondary" to="/login">返回登录</router-link>
      </div>
    </div>

    <div class="legal-layout">
      <nav class="legal-nav" aria-label="法律文件目录">
        <router-link
          v-for="doc in docs"
          :key="doc.key"
          :to="`/legal/${doc.key}`"
          class="legal-nav-item"
          :class="{ active: doc.key === activeDoc.key }"
        >
          <strong>{{ doc.title }}</strong>
          <span>{{ doc.summary }}</span>
        </router-link>
      </nav>
      <article class="card legal-doc">
        <header class="legal-doc-head">
          <h2 class="card-title">{{ activeDoc.title }}</h2>
          <p class="muted">版本 {{ version }} · 更新于 {{ updatedAt }}</p>
        </header>
        <div class="legal-doc-body" v-html="activeDoc.body"></div>
      </article>
    </div>
  </section>
</template>

<style scoped>
/* 移动端：目录横向滚动、正文字号与留白收敛、表格容器内横向滚动 */
@media (max-width: 640px) {
  .legal-page > .page-head .actions .btn {
    width: 100%;
    min-height: 44px;
  }

  .legal-nav {
    gap: 8px;
  }

  .legal-nav-item {
    min-width: 160px;
    padding: 12px;
  }

  .legal-doc {
    padding: 16px;
  }

  .legal-doc-body {
    font-size: 13.5px;
    line-height: 1.8;
    overflow-wrap: anywhere;
  }

  .legal-doc-body :deep(h2) {
    margin: 20px 0 8px;
    font-size: 15px;
  }

  .legal-doc-body :deep(ul) {
    padding-left: 18px;
  }

  .legal-doc-body :deep(.legal-table-wrap) {
    max-width: 100%;
    overflow-x: auto;
    -webkit-overflow-scrolling: touch;
  }

  .legal-doc-body :deep(.legal-table) {
    min-width: 560px;
  }
}

@media (min-width: 641px) and (max-width: 1024px) {
  .legal-doc {
    padding: 22px;
  }
}
</style>
