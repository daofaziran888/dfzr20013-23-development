import { createRouter, createWebHistory } from 'vue-router'

import CapacityReviewView from '@/views/CapacityReviewView.vue'
import Overview from '@/views/Overview.vue'
import WorkbenchView from '@/views/WorkbenchView.vue'

const router = createRouter({
  history: createWebHistory(),
  routes: [
    { path: '/', name: 'overview', component: Overview },
    { path: '/capacity_review', name: 'capacity_review', component: CapacityReviewView },
    { path: '/:moduleKey', name: 'module', component: WorkbenchView, props: true },
  ],
})

export default router
