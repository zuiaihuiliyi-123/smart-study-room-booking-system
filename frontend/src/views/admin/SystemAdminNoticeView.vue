<script setup lang="ts">
import { useRouter } from 'vue-router'
import { useAuthStore } from '@/stores/auth'

const router = useRouter()
const auth = useAuthStore()

function logout() {
  // 本地凭据在 logout() 内同步清除，可立即跳转；服务端撤销在后台完成
  void auth.logout()
  void router.replace({ name: 'login' })
}

function goSystemConfig() {
  void router.replace({ name: 'admin-system-config' })
}
</script>

<template>
  <div class="sysadmin-notice">
    <el-result icon="info" title="系统管理员" sub-title="业务管理功能请使用自习室管理员账号">
      <template #extra>
        <p class="sysadmin-notice__hint">
          依据权限矩阵（BR-018），系统管理员的职责是全局规则参数配置，
          请前往「系统设置」页面调整业务规则参数。如需管理自习室业务，请使用「自习室管理员」账号登录。
        </p>
        <el-button type="primary" @click="goSystemConfig">前往系统设置</el-button>
        <el-button @click="logout">切换账号</el-button>
      </template>
    </el-result>
  </div>
</template>

<style scoped>
.sysadmin-notice {
  height: 100%;
  display: flex;
  align-items: center;
  justify-content: center;
}

.sysadmin-notice__hint {
  max-width: 480px;
  margin: 12px 0 0;
  color: var(--ssr-muted-ink);
  font-size: var(--ssr-font-note);
  line-height: 1.7;
  text-align: left;
}
</style>
