<script setup>
import { computed, onMounted, ref } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { webhookGet, webhookRevokeLegacyToken, webhookRevealToken, webhookRotateToken, webhookSave } from "@/api/webhook";
import { buildWebhookRequestExample, formatWebhookAuditTime, formatWebhookOutcome, unwrapWebhookResponse } from "@/api/webhookFormat";

const loading = ref(false);
const saving = ref(false);
const rotating = ref(false);
const revealing = ref(false);
const copyingToken = ref(false);
const revokingLegacy = ref(false);
const config = ref({ enabled: false, allowedJobIds: [], hasToken: false, hasLegacyToken: false, hasReusableToken: false });
const jobs = ref([]);
const audit = ref([]);
const reusableToken = ref("");
const tokenVisible = ref(false);
const selectedJobIds = ref([]);

const requestExample = computed(() => buildWebhookRequestExample(selectedJobIds.value[0]));
const missingJobIds = computed(() => selectedJobIds.value.filter((id) => !jobs.value.some((job) => job.id === id)));
const invalidJobIds = computed(() => selectedJobIds.value.filter((id) => !jobs.value.some((job) => job.id === id && job.enable === 1)));
const hasEnabledJobs = computed(() => jobs.value.some((job) => job.enable === 1));
const hasLegacyToken = computed(() => Boolean(config.value.hasLegacyToken ?? config.value.hasToken));
const hasReusableToken = computed(() => Boolean(config.value.hasReusableToken));
const tokenStatusText = computed(() => {
  if (hasReusableToken.value) return "可重复显示和复制";
  if (hasLegacyToken.value) return "旧版 Token 有效，不能恢复";
  return "尚未生成";
});

function applyConfig(nextConfig) {
  config.value = {
    ...config.value,
    ...nextConfig,
    hasLegacyToken: Boolean(nextConfig.hasLegacyToken ?? nextConfig.hasToken ?? config.value.hasLegacyToken ?? config.value.hasToken),
    hasReusableToken: Boolean(nextConfig.hasReusableToken ?? config.value.hasReusableToken),
  };
}

async function load() {
  loading.value = true;
  try {
    const response = await webhookGet();
    const data = unwrapWebhookResponse(response);
    applyConfig(data.config);
    jobs.value = data.jobs || [];
    audit.value = data.audit || [];
    selectedJobIds.value = [...(data.config.allowedJobIds || [])];
  } finally {
    loading.value = false;
  }
}

async function save() {
  if (config.value.enabled && !selectedJobIds.value.length) {
    ElMessage.warning("至少选择一个允许被自动触发的作业");
    return;
  }
  if (config.value.enabled && invalidJobIds.value.length) {
    ElMessage.warning(`请取消已停用或不存在的作业：${invalidJobIds.value.map((id) => `#${id}`).join("、")}`);
    return;
  }
  saving.value = true;
  try {
    const response = await webhookSave({ enabled: config.value.enabled, allowedJobIds: selectedJobIds.value });
    const data = unwrapWebhookResponse(response);
    config.value = { ...config.value, ...data };
    ElMessage.success("自动触发配置已保存");
  } finally {
    saving.value = false;
  }
}

async function rotate() {
  const message = hasReusableToken.value
    ? "当前可重复查看的 Token 将失效；仍保留的旧版 Token 会继续有效。请将新 Token 更新到 CloudSaver / n8n。"
    : "将生成一个可重复查看的新 Token。现有旧版 Token 会继续有效，直到你主动撤销它。";
  await ElMessageBox.confirm(message, "生成可重复查看的 Token", { type: "warning" });
  rotating.value = true;
  try {
    const response = await webhookRotateToken();
    const data = unwrapWebhookResponse(response);
    reusableToken.value = data.token || "";
    tokenVisible.value = Boolean(reusableToken.value);
    applyConfig({ ...data.config, hasReusableToken: true });
    ElMessage.success("可重复查看的 Token 已生成，旧 Token 仍保持有效");
  } finally {
    rotating.value = false;
  }
}

async function revealToken(showMessage = true) {
  revealing.value = true;
  try {
    const response = await webhookRevealToken();
    const data = unwrapWebhookResponse(response);
    reusableToken.value = data.token || "";
    tokenVisible.value = Boolean(reusableToken.value);
    applyConfig({ hasReusableToken: true, ...(data.config || {}) });
    if (showMessage) ElMessage.success("Token 已显示，可重复复制");
    return reusableToken.value;
  } finally {
    revealing.value = false;
  }
}

function hideToken() {
  tokenVisible.value = false;
  reusableToken.value = "";
}

async function copyToken() {
  copyingToken.value = true;
  try {
    const response = await webhookRevealToken();
    const data = unwrapWebhookResponse(response);
    const token = data.token || "";
    if (!token) throw new Error("empty token");
    await navigator.clipboard.writeText(token);
    ElMessage.success("Token 已复制");
  } catch {
    ElMessage.error("Token 复制失败，请确认浏览器允许剪贴板访问");
  } finally {
    copyingToken.value = false;
  }
}

async function revokeLegacyToken() {
  await ElMessageBox.confirm("撤销后，使用旧 Token 的 CloudSaver/n8n 调用会立即失效。确定继续吗？", "撤销旧 Token", { type: "warning" });
  revokingLegacy.value = true;
  try {
    const response = await webhookRevokeLegacyToken();
    const data = unwrapWebhookResponse(response);
    applyConfig(data.config || { hasLegacyToken: false });
    ElMessage.success("旧 Token 已撤销");
  } finally {
    revokingLegacy.value = false;
  }
}

function copyExample() {
  navigator.clipboard.writeText(requestExample.value);
  ElMessage.success("请求示例已复制");
}

onMounted(load);
</script>

<template>
  <div class="webhook-page" v-loading="loading">
    <div class="top-box"><div class="top-box-title">自动触发</div></div>
    <el-alert type="info" :closable="false" show-icon>
      仅接受 n8n / CloudSaver 使用 Bearer Token 调用；只能触发下方明确允许的既有作业。Token 默认隐藏，仅在管理员主动点击后显示，不会记录在审计日志中。
    </el-alert>

    <el-card class="panel" shadow="never">
      <template #header>Webhook 配置</template>
      <el-form label-width="130px">
        <el-form-item label="启用自动触发"><el-switch v-model="config.enabled" /></el-form-item>
        <el-form-item label="允许的作业">
          <div class="job-options">
          <p v-if="!jobs.length" class="job-hint">暂无作业，请先到 <router-link to="/home">作业管理</router-link> 创建并启用作业。关闭自动触发时可直接保存。</p>
          <p v-else-if="!hasEnabledJobs" class="job-hint">暂无启用的作业，请先到 <router-link to="/home">作业管理</router-link> 启用需要触发的作业。</p>
          <p v-if="invalidJobIds.length" class="job-hint">已停用或不存在的已选作业仍保留在下方，请取消勾选后再启用自动触发。</p>
          <el-checkbox-group v-model="selectedJobIds">
            <el-checkbox v-for="job in jobs" :key="job.id" :value="job.id" :disabled="job.enable !== 1 && !selectedJobIds.includes(job.id)">
              #{{ job.id }} · {{ job.remark || job.srcPath }} <span v-if="job.enable !== 1">（已停用）</span>
            </el-checkbox>
            <el-checkbox v-for="id in missingJobIds" :key="`missing-${id}`" :value="id">#{{ id }} · 作业已不存在（取消勾选以移除）</el-checkbox>
          </el-checkbox-group>
          </div>
        </el-form-item>
        <el-form-item label="Token 状态">
          <el-tag :type="hasReusableToken ? 'success' : hasLegacyToken ? 'warning' : 'info'">{{ tokenStatusText }}</el-tag>
          <el-button class="rotate" type="warning" plain :loading="rotating" @click="rotate">{{ hasReusableToken ? "重新生成 Token" : "生成可重复查看的 Token" }}</el-button>
          <el-button v-if="hasReusableToken" type="primary" plain :loading="revealing" @click="tokenVisible ? hideToken() : revealToken()">{{ tokenVisible ? "隐藏 Token" : "显示 Token" }}</el-button>
          <el-button v-if="hasReusableToken" type="success" plain :loading="copyingToken" @click="copyToken">复制 Token</el-button>
          <el-button v-if="hasLegacyToken && hasReusableToken" type="danger" plain :loading="revokingLegacy" @click="revokeLegacyToken">撤销旧 Token</el-button>
        </el-form-item>
        <el-form-item v-if="hasLegacyToken && !hasReusableToken" label="Token 提示">
          <p class="token-hint">当前 Token 是旧版本生成的不可恢复哈希，无法再次显示。请点击“生成可见 Token”创建一个可重复查看和复制的新 Token；旧 Token 在撤销前仍可继续使用。</p>
        </el-form-item>
        <el-form-item v-if="tokenVisible && reusableToken" label="可复制 Token">
          <el-input :model-value="reusableToken" readonly />
        </el-form-item>
        <el-form-item><el-button type="primary" :loading="saving" @click="save">保存配置</el-button></el-form-item>
      </el-form>
    </el-card>

    <el-card class="panel" shadow="never">
      <template #header>n8n 调用示例</template>
      <pre>{{ requestExample }}</pre>
      <el-button size="small" @click="copyExample">复制示例</el-button>
    </el-card>

    <el-card class="panel" shadow="never">
      <template #header>最近 50 条审计记录</template>
      <el-table :data="audit" max-height="360">
        <el-table-column prop="createdAt" label="时间（本地）" min-width="170"><template #default="{ row }">{{ formatWebhookAuditTime(row.createdAt) }}</template></el-table-column>
        <el-table-column prop="requestId" label="请求 ID" min-width="160" />
        <el-table-column prop="jobId" label="作业" width="70" />
        <el-table-column prop="outcome" label="结果" min-width="160"><template #default="{ row }">{{ formatWebhookOutcome(row.outcome) }}</template></el-table-column>
        <el-table-column prop="sourceHint" label="来源" min-width="110" />
      </el-table>
    </el-card>
  </div>
</template>

<style scoped lang="scss">
.webhook-page { padding: 32px; overflow: auto; }
.panel { margin-top: 20px; max-width: 900px; }
.rotate { margin-left: 12px; }
.token-hint { margin: 0; color: var(--el-text-color-secondary); line-height: 1.6; }
.job-options { width: 100%; }
.job-hint { margin: 0 0 8px; color: var(--el-text-color-secondary); line-height: 1.6; }
.el-checkbox-group { display: flex; flex-direction: column; gap: 10px; }
pre { padding: 14px; white-space: pre-wrap; background: var(--app-left-background-color); border-radius: 4px; }
@media (max-width: 768px) { .webhook-page { padding: 20px 12px; } }
</style>
