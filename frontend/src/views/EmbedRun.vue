<template>
  <div class="embed-run">
    <header class="embed-head">
      <div class="embed-status" role="status">
        <span class="status-label">{{ $t('embed.status') }}</span>
        <span class="status-value">{{ statusText }}</span>
        <span v-if="roundText" class="status-round">{{ roundText }}</span>
      </div>
      <div class="embed-tabs" role="tablist" :aria-label="$t('embed.tabsLabel')">
        <button
          v-for="item in TABS"
          :key="item.id"
          :id="`tab-${item.id}`"
          type="button"
          role="tab"
          class="embed-tab"
          :class="{ active: tab === item.id }"
          :aria-selected="tab === item.id ? 'true' : 'false'"
          :aria-controls="`panel-${item.id}`"
          :tabindex="tab === item.id ? 0 : -1"
          @click="selectTab(item.id)"
          @keydown.right.prevent="moveTab(1)"
          @keydown.left.prevent="moveTab(-1)"
        >
          {{ $t(item.label) }}
        </button>
      </div>
    </header>

    <p v-if="!hasRun" class="embed-empty">{{ $t('embed.missingRun') }}</p>

    <main v-else class="embed-body">
      <section v-if="tab === 'graph'" id="panel-graph" class="embed-pane" role="tabpanel" aria-labelledby="tab-graph">
        <GraphPanel
          embed
          :graphData="graphData"
          :loading="graphLoading"
          :currentPhase="5"
          :isSimulating="isRunning"
        />
        <p v-if="!graphData && !graphLoading" class="embed-note">{{ $t('embed.graphEmpty') }}</p>
      </section>

      <section v-if="tab === 'people'" id="panel-people" class="embed-pane" role="tabpanel" aria-labelledby="tab-people">
        <Step2EnvSetup embed :simulationId="simId" />
      </section>

      <section v-if="tab === 'feed'" id="panel-feed" class="embed-pane pane-column" role="tabpanel" aria-labelledby="tab-feed">
        <EmbedVerdict :simulationId="simId" />
        <div class="pane-fill">
          <Step3Simulation embed :simulationId="simId" :minutesPerRound="minutesPerRound" />
        </div>
      </section>

      <section v-if="tab === 'report'" id="panel-report" class="embed-pane pane-column" role="tabpanel" aria-labelledby="tab-report">
        <EmbedVerdict :simulationId="simId" />
        <div class="pane-fill">
          <Step4Report v-if="reportId" embed :reportId="reportId" :simulationId="simId" />
          <p v-else class="embed-note">{{ $t('embed.waitingReport') }}</p>
        </div>
      </section>

      <section
        v-if="visited.talk"
        v-show="tab === 'talk'"
        id="panel-talk"
        class="embed-pane"
        role="tabpanel"
        aria-labelledby="tab-talk"
      >
        <Step5Interaction embed :reportId="reportId" :simulationId="simId" />
      </section>
    </main>
  </div>
</template>

<script setup>
// Embed page: one run (graph, people, feed, report, talk) in five tabs, read-only.
// Reads only; every request is also checked against the allow-list in src/embed.js.
import { ref, computed, reactive, onMounted, onUnmounted, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import GraphPanel from '../components/GraphPanel.vue'
import Step2EnvSetup from '../components/Step2EnvSetup.vue'
import Step3Simulation from '../components/Step3Simulation.vue'
import Step4Report from '../components/Step4Report.vue'
import Step5Interaction from '../components/Step5Interaction.vue'
import EmbedVerdict from '../components/EmbedVerdict.vue'
import { getProject, getGraphData } from '../api/graph'
import { getSimulation, getSimulationConfig, getRunStatus } from '../api/simulation'
import { getReportBySimulation } from '../api/report'
import { allowId } from '../embed'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const TABS = [
  { id: 'graph', label: 'embed.tabGraph' },
  { id: 'people', label: 'embed.tabPeople' },
  { id: 'feed', label: 'embed.tabFeed' },
  { id: 'report', label: 'embed.tabReport' },
  { id: 'talk', label: 'embed.tabTalk' }
]
const TAB_IDS = TABS.map((x) => x.id)

const one = (v) => (Array.isArray(v) ? v[0] : v) || ''
const projectId = ref(one(route.query.project))
const simId = ref(one(route.query.sim))
const reportId = ref(one(route.query.report))
const hasRun = computed(() => !!(projectId.value || simId.value))

const tab = computed(() => {
  const q = one(route.query.tab)
  return TAB_IDS.includes(q) ? q : 'graph'
})
const visited = reactive({ talk: false })
watch(tab, (value) => {
  if (value === 'talk') visited.talk = true
}, { immediate: true })

const selectTab = (id) => {
  router.replace({ query: { ...route.query, tab: id } })
}
const moveTab = (step) => {
  const next = TAB_IDS[(TAB_IDS.indexOf(tab.value) + step + TAB_IDS.length) % TAB_IDS.length]
  selectTab(next)
  document.getElementById(`tab-${next}`)?.focus()
}

// --- run status (read-only polling, like upstream's run-status poll) ---
const runStatus = ref({})
const runnerStatus = computed(() => runStatus.value.runner_status || 'idle')
const TERMINAL = ['completed', 'stopped', 'failed']
const isRunning = computed(() => ['starting', 'running', 'paused', 'stopping'].includes(runnerStatus.value))
const statusText = computed(() => {
  const key = {
    idle: 'statusIdle', starting: 'statusStarting', running: 'statusRunning', paused: 'statusPaused',
    stopping: 'statusStopping', completed: 'statusCompleted', stopped: 'statusStopped', failed: 'statusFailed'
  }[runnerStatus.value] || 'statusIdle'
  return t(`embed.${key}`)
})
const roundText = computed(() => {
  const total = runStatus.value.total_rounds
  if (!total) return ''
  return t('embed.round', { current: runStatus.value.current_round || 0, total })
})
const minutesPerRound = ref(30)

let statusTimer = null
const pollStatus = async () => {
  if (!simId.value) return
  try {
    const res = await getRunStatus(simId.value)
    if (res.success && res.data) {
      runStatus.value = res.data
      if (TERMINAL.includes(res.data.runner_status)) stopStatus()
    }
  } catch { /* the run may not exist yet */ }
}
const stopStatus = () => {
  if (statusTimer) {
    clearInterval(statusTimer)
    statusTimer = null
  }
}

// --- graph (project -> graph id -> graph data) ---
const graphData = ref(null)
const graphLoading = ref(false)
let graphId = ''
let graphTimer = null

const loadGraph = async () => {
  if (!graphId) return
  if (!graphData.value) graphLoading.value = true
  try {
    const res = await getGraphData(graphId)
    if (res.success) graphData.value = res.data
  } catch { /* shown as empty */ } finally {
    graphLoading.value = false
  }
}

const loadRun = async () => {
  try {
    if (simId.value) {
      const simRes = await getSimulation(simId.value)
      if (simRes.success && simRes.data) {
        if (!projectId.value && simRes.data.project_id) projectId.value = simRes.data.project_id
        allowId(simRes.data.project_id)
        allowId(simRes.data.graph_id)
        graphId = simRes.data.graph_id || graphId
      }
    }
  } catch { /* fall through to the project */ }
  allowId(projectId.value)
  try {
    if (projectId.value) {
      const projRes = await getProject(projectId.value)
      if (projRes.success && projRes.data?.graph_id) {
        graphId = projRes.data.graph_id
        allowId(graphId)
      }
    }
  } catch { /* shown as empty */ }
  loadGraph()
  try {
    if (simId.value) {
      const cfg = await getSimulationConfig(simId.value)
      const minutes = cfg.success && cfg.data?.time_config?.minutes_per_round
      if (minutes) minutesPerRound.value = minutes
    }
  } catch { /* default stays */ }
}

// --- report id (from the URL, else found through the simulation) ---
let reportTimer = null
let reportTries = 0
const findReport = async () => {
  if (reportId.value || !simId.value) return stopReport()
  reportTries += 1
  try {
    const res = await getReportBySimulation(simId.value)
    const id = res.success && res.data?.report_id
    if (id) {
      allowId(id)
      reportId.value = id
      stopReport()
    }
  } catch { /* none yet */ }
  if (reportTries >= 150) stopReport()
}
const stopReport = () => {
  if (reportTimer) {
    clearInterval(reportTimer)
    reportTimer = null
  }
}

onMounted(() => {
  if (!hasRun.value) return
  loadRun()
  pollStatus()
  statusTimer = setInterval(pollStatus, 3000)
  graphTimer = setInterval(() => {
    if (isRunning.value && tab.value === 'graph') loadGraph()
  }, 10000)
  findReport()
  reportTimer = setInterval(findReport, 8000)
})

onUnmounted(() => {
  stopStatus()
  stopReport()
  if (graphTimer) clearInterval(graphTimer)
})

// Coming back to the graph tab shows the latest graph.
watch(tab, (value) => {
  if (value === 'graph') loadGraph()
})
</script>

<style scoped>
.embed-run {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background: #F7F5F0;
  color: #2B2D31;
}
.embed-head {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  justify-content: space-between;
  gap: 8px 16px;
  padding: 0 16px;
  border-bottom: 1px solid #D9D6CE;
  background: #FFFFFF;
}
.embed-status {
  display: flex;
  align-items: baseline;
  gap: 8px;
  font-size: 13px;
}
.status-label {
  color: #6B6E74;
}
.status-value {
  font-weight: 600;
}
.status-round {
  color: #6B6E74;
}
.embed-tabs {
  display: flex;
  gap: 2px;
}
.embed-tab {
  padding: 12px 14px;
  border: 0;
  border-bottom: 2px solid transparent;
  background: transparent;
  color: #6B6E74;
  font: inherit;
  font-size: 14px;
  cursor: pointer;
}
.embed-tab:hover {
  color: #2B2D31;
}
.embed-tab.active {
  border-bottom-color: #2B2D31;
  color: #2B2D31;
  font-weight: 600;
}
.embed-tab:focus-visible {
  outline: 2px solid #3E6B73;
  outline-offset: -2px;
}
.embed-body {
  position: relative;
  flex: 1;
  min-height: 0;
}
.embed-pane {
  position: absolute;
  inset: 0;
  overflow: hidden;
}
.pane-column {
  display: flex;
  flex-direction: column;
}
.pane-fill {
  position: relative;
  flex: 1;
  min-height: 0;
  overflow: hidden;
}
.embed-empty,
.embed-note {
  padding: 24px 16px;
  color: #6B6E74;
  font-size: 14px;
}
</style>
