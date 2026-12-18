import { createRouter, createWebHistory } from 'vue-router'
import { can } from './auth'

const routes = [
  { path: '/', component: () => import('./views/ChatView.vue'), meta: { title: 'Trò chuyện' } },
  { path: '/c/:id', component: () => import('./views/ChatView.vue'), meta: { title: 'Trò chuyện' } },
  // Hỗ trợ kỹ thuật (1.6.0): cuộc trò chuyện mới ở chế độ hỗ trợ kỹ thuật (thay phiếu hỗ trợ)
  { path: '/ho-tro', component: () => import('./views/ChatView.vue'), meta: { title: 'Hỗ trợ kỹ thuật', support: true, perm: ['ho_tro'] } },
  { path: '/tien-ich', component: () => import('./views/LauncherView.vue'), meta: { title: 'Tiện ích' } },
  // Kho dữ liệu (1.6.0): gom nạp dữ liệu, danh mục tài liệu, kho văn bản tham mưu, văn bản chuẩn theo danh mục
  { path: '/du-lieu', component: () => import('./views/DataHubView.vue'), meta: { title: 'Kho dữ liệu', perm: ['du_lieu_xem'] } },
  { path: '/chinh-xac', component: () => import('./views/ExactView.vue'), meta: { title: 'Văn bản chuẩn' } },
  { path: '/tai-lieu', redirect: (to) => ({ path: '/du-lieu', query: { tab: 'tham-khao', ...to.query } }) },
  { path: '/kho-van-ban', redirect: (to) => ({ path: '/du-lieu', query: { tab: 'tham-muu', ...to.query } }) },
  { path: '/nap-du-lieu', redirect: (to) => ({ path: '/du-lieu', query: { tab: 'xu-ly', ...to.query } }) },
  { path: '/tong-hop', redirect: (to) => ({ path: '/tac-vu/moi/tong_hop', query: to.query }) },
  // Phân tích văn bản (≤ 1.5.0) lồng vào Tóm tắt: tóm tắt xong mới hỏi phân tích
  { path: '/tac-vu/moi/phan_tich', redirect: (to) => ({ path: '/tac-vu/moi/tom_tat', query: to.query }) },
  { path: '/tac-vu', component: () => import('./views/TasksView.vue'), meta: { title: 'Tác vụ của tôi' } },
  { path: '/tac-vu/moi/:kind', component: () => import('./views/TaskNewView.vue'), meta: { title: 'Tác vụ mới' } },
  { path: '/tac-vu/:id', component: () => import('./views/TaskView.vue'), meta: { title: 'Tác vụ' } },
  { path: '/giam-dinh', component: () => import('./views/QualityView.vue'), meta: { title: 'Giám định dữ liệu', perm: ['giam_dinh'] } },
  { path: '/giam-sat', component: () => import('./views/MonitorView.vue'), meta: { title: 'Giám sát hệ thống', perm: ['giam_sat'] } },
  { path: '/kiem-duyet/:id', component: () => import('./views/ReviewView.vue'), meta: { title: 'Kiểm duyệt', perm: ['du_lieu_duyet'] } },
  { path: '/quan-tri', component: () => import('./views/AdminView.vue'), meta: { title: 'Quản trị', perm: ['quan_tri', 'tai_khoan'] } },
  { path: '/:pathMatch(.*)*', redirect: '/' },
]

export const router = createRouter({ history: createWebHistory(), routes })
router.beforeEach((to) => {
  if (to.meta.perm && !can(...to.meta.perm)) return '/'
  document.title = `${to.meta.title || ''} – Trợ lý AI nội bộ`
})
