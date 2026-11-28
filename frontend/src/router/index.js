import { createRouter, createWebHistory } from 'vue-router'
import EmbedRun from '../views/EmbedRun.vue'
import { isEmbed } from '../embed'

const routes = [
  {
    path: '/run',
    name: 'EmbedRun',
    component: EmbedRun
  },
  {
    path: '/',
    name: 'Home',
    component: () => import('../views/Home.vue')
  },
  {
    path: '/process/:projectId',
    name: 'Process',
    component: () => import('../views/MainView.vue'),
    props: true
  },
  {
    path: '/simulation/:simulationId',
    name: 'Simulation',
    component: () => import('../views/SimulationView.vue'),
    props: true
  },
  {
    path: '/simulation/:simulationId/start',
    name: 'SimulationRun',
    component: () => import('../views/SimulationRunView.vue'),
    props: true
  },
  {
    path: '/report/:reportId',
    name: 'Report',
    component: () => import('../views/ReportView.vue'),
    props: true
  },
  {
    path: '/interaction/:reportId',
    name: 'Interaction',
    component: () => import('../views/InteractionView.vue'),
    props: true
  }
]

const router = createRouter({
  history: createWebHistory(import.meta.env.BASE_URL),
  routes
})

// Embed mode shows one page only: no home page, no history, no creation flow.
if (isEmbed) {
  router.beforeEach((to) => {
    if (to.name !== 'EmbedRun') {
      return { name: 'EmbedRun', query: to.query }
    }
  })
}

export default router
