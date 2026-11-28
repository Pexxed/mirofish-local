<template>
  <div v-if="summary" class="verdict-strip" role="status">
    <span class="verdict-title">{{ $t('embed.verdictTitle') }}</span>
    <span class="verdict-item">{{ $t('embed.verdictAnswered', { answered: summary.answered, asked: summary.asked }) }}</span>
    <span v-if="summary.intent !== null" class="verdict-item">{{ $t('embed.verdictIntent', { value: summary.intent }) }}</span>
    <span v-if="summary.feeling !== null" class="verdict-item">{{ $t('embed.verdictFeeling', { value: summary.feeling }) }}</span>
    <span v-if="summary.topics.length" class="verdict-item">
      {{ $t('embed.verdictTopics') }}:
      <span v-for="topic in summary.topics" :key="topic" class="verdict-topic">{{ topic }}</span>
    </span>
  </div>
</template>

<script setup>
// Read-only strip: the stored verdict of the run (GET /consumer/verdict/<simulation>).
// Shown only when the service has one; a 404 (not stored yet) shows nothing.
import { ref, computed, onMounted, onUnmounted, watch } from 'vue'
import { getVerdict } from '../api/consumer'

const props = defineProps({ simulationId: String })

const verdict = ref(null)
let timer = null
let tries = 0

const clamp = (value, lo, hi) => {
  const n = Number(value)
  if (!Number.isFinite(n)) return null
  return Math.min(hi, Math.max(lo, n))
}

const mean = (values) => (values.length ? values.reduce((a, b) => a + b, 0) / values.length : null)

const summary = computed(() => {
  const v = verdict.value
  if (!v || !Array.isArray(v.answers)) return null
  const intents = v.answers.map((a) => clamp(a?.intent, 0, 10)).filter((n) => n !== null)
  const feelings = v.answers.map((a) => clamp(a?.feeling, -2, 2)).filter((n) => n !== null)
  const counts = new Map()
  v.answers.forEach((a) => {
    ;(Array.isArray(a?.topics) ? a.topics : []).slice(0, 3).forEach((topic) => {
      const key = String(topic).slice(0, 40)
      if (key) counts.set(key, (counts.get(key) || 0) + 1)
    })
  })
  const topics = [...counts.entries()].sort((a, b) => b[1] - a[1]).slice(0, 3).map(([k]) => k)
  const mi = mean(intents)
  const mf = mean(feelings)
  return {
    answered: clamp(v.answered, 0, 10000) ?? v.answers.length,
    asked: clamp(v.asked, 0, 10000) ?? v.answers.length,
    intent: mi === null ? null : mi.toFixed(1),
    feeling: mf === null ? null : (mf > 0 ? '+' : '') + mf.toFixed(1),
    topics
  }
})

const stop = () => {
  if (timer) {
    clearInterval(timer)
    timer = null
  }
}

const load = async () => {
  if (!props.simulationId) return
  tries += 1
  try {
    const res = await getVerdict(props.simulationId)
    if (res.success && res.data) {
      verdict.value = res.data.verdict || res.data
      stop()
    }
  } catch {
    // 404: no verdict stored yet; show nothing and look again later
  }
  if (tries >= 60) stop()
}

onMounted(() => {
  load()
  timer = setInterval(load, 10000)
})
onUnmounted(stop)
watch(() => props.simulationId, () => {
  verdict.value = null
  tries = 0
  stop()
  load()
  timer = setInterval(load, 10000)
})
</script>

<style scoped>
.verdict-strip {
  display: flex;
  flex-wrap: wrap;
  align-items: baseline;
  gap: 6px 18px;
  padding: 8px 16px;
  border-bottom: 1px solid #D9D6CE;
  background: #F7F5F0;
  color: #2B2D31;
  font-size: 13px;
}
.verdict-title {
  font-weight: 600;
}
.verdict-topic {
  display: inline-block;
  margin-left: 6px;
  padding: 0 6px;
  border: 1px solid #D9D6CE;
  background: #FFFFFF;
}
</style>
