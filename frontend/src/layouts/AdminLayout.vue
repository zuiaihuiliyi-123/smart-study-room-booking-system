<script setup lang="ts">
import { computed } from 'vue'

import AppShell from '@/layouts/components/AppShell.vue'
import { adminMenus, systemAdminMenus } from '@/layouts/menu'
import { useAuthStore } from '@/stores/auth'
import { useAdminComplaintBadge } from '@/utils/useAdminComplaintBadge'

const auth = useAuthStore()
// 系统管理员（R-04）仅拥有全局规则参数配置权限（BR-018）：展示「系统设置 + 个人资料」菜单；
// 自习室管理员（R-02）展示全部业务管理菜单。
const menus = computed(() => (auth.isSystemAdmin ? systemAdminMenus : adminMenus))

// A3 轻量方案：侧栏「投诉处理」显示待处理数量（不做管理员消息中心）
const { badges } = useAdminComplaintBadge()
</script>

<template>
  <!-- 管理端已有个人资料页；仍无站内消息页，故关闭消息入口 -->
  <AppShell
    :menus="menus"
    :badges="badges"
    role-label="管理端"
    profile-path="/admin/profile"
    :show-messages="false"
  />
</template>
