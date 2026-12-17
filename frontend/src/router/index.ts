import { createRouter, createWebHistory, type RouteRecordRaw } from 'vue-router'

import { useAuthStore } from '@/stores/auth'
import type { Role } from '@/types'

const routes: RouteRecordRaw[] = [
  {
    path: '/login',
    name: 'login',
    component: () => import('@/views/auth/LoginView.vue'),
    meta: { public: true },
  },
  {
    path: '/register',
    name: 'register',
    component: () => import('@/views/auth/RegisterView.vue'),
    meta: { public: true },
  },
  {
    path: '/student',
    component: () => import('@/layouts/StudentLayout.vue'),
    meta: { roles: ['学生用户'] },
    children: [
      { path: '', redirect: '/student/home' },
      {
        path: 'home',
        name: 'student-home',
        component: () => import('@/views/student/HomeView.vue'),
        meta: { title: '首页' },
      },
      {
        path: 'booking',
        name: 'student-booking',
        component: () => import('@/views/student/SeatBookingView.vue'),
        meta: { title: '预约座位' },
      },
      {
        path: 'reservations',
        name: 'student-reservations',
        component: () => import('@/views/student/MyReservationsView.vue'),
        meta: { title: '我的预约' },
      },
      {
        path: 'learning',
        name: 'student-learning',
        component: () => import('@/views/student/LearningStatsView.vue'),
        meta: { title: '学习数据' },
      },
      {
        path: 'violations',
        name: 'student-violations',
        component: () => import('@/views/student/MyViolationsView.vue'),
        meta: { title: '我的违约' },
      },
      {
        path: 'complaints',
        name: 'student-complaints',
        component: () => import('@/views/student/StudentComplaintsView.vue'),
        meta: { title: '我的投诉' },
      },
      {
        path: 'messages',
        name: 'student-messages',
        component: () => import('@/views/student/MessagesView.vue'),
        meta: { title: '站内消息' },
      },
      {
        path: 'profile',
        name: 'student-profile',
        component: () => import('@/views/student/ProfileView.vue'),
        meta: { title: '个人资料' },
      },
    ],
  },
  {
    path: '/admin',
    component: () => import('@/layouts/AdminLayout.vue'),
    meta: { roles: ['自习室管理员', '系统管理员'] },
    children: [
      // 系统管理员（R-04）仅拥有全局规则参数配置权限（BR-018）：根路径导向「系统设置」；
      // 业务页 roles 只含业务管理员（R-02），系统管理员不会进入业务页。
      {
        path: '',
        redirect: () => {
          const auth = useAuthStore()
          return auth.isSystemAdmin ? '/admin/system-config' : '/admin/dashboard'
        },
      },
      {
        // 旧系统管理员提示页路由保留重定向兼容（书签/旧链接仍可用）
        path: 'notice',
        redirect: '/admin/system-config',
      },
      {
        path: 'system-config',
        name: 'admin-system-config',
        component: () => import('@/views/admin/SystemConfigView.vue'),
        meta: { title: '系统设置', roles: ['系统管理员'] },
      },
      {
        path: 'profile',
        name: 'admin-profile',
        component: () => import('@/views/admin/AdminProfileView.vue'),
        meta: { title: '个人资料', roles: ['自习室管理员', '系统管理员'] },
      },
      {
        path: 'dashboard',
        name: 'admin-dashboard',
        component: () => import('@/views/admin/DashboardView.vue'),
        meta: { title: '数据看板', roles: ['自习室管理员'] },
      },
      {
        path: 'rooms',
        name: 'admin-rooms',
        component: () => import('@/views/admin/RoomManageView.vue'),
        meta: { title: '自习室管理', roles: ['自习室管理员'] },
      },
      {
        path: 'seats',
        name: 'admin-seats',
        component: () => import('@/views/admin/SeatManageView.vue'),
        meta: { title: '座位管理', roles: ['自习室管理员'] },
      },
      {
        path: 'reservations',
        name: 'admin-reservations',
        component: () => import('@/views/admin/ReservationManageView.vue'),
        meta: { title: '预约管理', roles: ['自习室管理员'] },
      },
      {
        path: 'violations',
        name: 'admin-violations',
        component: () => import('@/views/admin/ViolationManageView.vue'),
        meta: { title: '违约管理', roles: ['自习室管理员'] },
      },
      {
        path: 'appeals',
        name: 'admin-appeals',
        component: () => import('@/views/admin/ViolationAppealManageView.vue'),
        meta: { title: '违约申诉', roles: ['自习室管理员'] },
      },
      {
        path: 'complaints',
        name: 'admin-complaints',
        component: () => import('@/views/admin/ComplaintManageView.vue'),
        meta: { title: '投诉处理', roles: ['自习室管理员'] },
      },
      {
        path: 'reviews',
        name: 'admin-reviews',
        component: () => import('@/views/admin/ReviewManageView.vue'),
        meta: { title: '评价管理', roles: ['自习室管理员'] },
      },
      {
        path: 'users',
        name: 'admin-users',
        component: () => import('@/views/admin/UserManageView.vue'),
        meta: { title: '用户管理', roles: ['自习室管理员'] },
      },
      {
        path: 'blacklist',
        name: 'admin-blacklist',
        component: () => import('@/views/admin/BlacklistManageView.vue'),
        meta: { title: '黑名单管理', roles: ['自习室管理员'] },
      },
      {
        path: 'audit',
        name: 'admin-audit',
        component: () => import('@/views/admin/AuditLogView.vue'),
        meta: { title: '审计日志', roles: ['自习室管理员'] },
      },
    ],
  },
  {
    path: '/',
    redirect: () =>
        useAuthStore().isAdmin ? '/admin/dashboard'
          : useAuthStore().isSystemAdmin ? '/admin/system-config'
          : '/student/home',
    },
    {
      path: '/:pathMatch(.*)*',
      name: 'not-found',
      component: () => import('@/views/NotFoundView.vue'),
      meta: { public: true },
    },
  ]

  const router = createRouter({
    history: createWebHistory(),
    routes,
  })

router.beforeEach((to) => {
  const auth = useAuthStore()

  if (to.meta.public) return true
  if (!auth.isLoggedIn) {
    return { name: 'login', query: { redirect: to.fullPath } }
  }

  const roles = to.meta.roles as Role[] | undefined
  if (roles && auth.user && !roles.includes(auth.user.role)) {
    // 角色不符：按身份回到各自的合法首页，避免越权进入或误导向学生端
    if (auth.isAdmin) return '/admin/dashboard'
    if (auth.isSystemAdmin) return '/admin/system-config'
    return '/student/home'
  }
  return true
})

export default router
