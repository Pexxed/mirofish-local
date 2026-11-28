// Embed mode: the page is shown in an iframe of a host page.
// Everything here is decided once, at start, from the page URL.

const params = new URLSearchParams(window.location.search)
const base = import.meta.env.BASE_URL

export const isEmbed =
  params.get('embed') === '1' ||
  window.location.pathname.replace(/\/+$/, '') === `${base}run`.replace(/\/+$/, '')

// The token stays in memory only (never localStorage / cookies written by the page).
const token = (params.get('token') || '').slice(0, 512)

export const getToken = () => token

export const getEmbedParams = () => ({
  project: params.get('project') || '',
  sim: params.get('sim') || '',
  report: params.get('report') || '',
  tab: params.get('tab') || ''
})

if (isEmbed) {
  document.documentElement.classList.add('embed')
  document.documentElement.lang = 'en'
}

// ---------------------------------------------------------------------------
// Allow-list of API calls in embed mode (mirrors the host proxy's list).
// The embed page can only read the ids it was given (project, simulation, report) and the
// graph / report ids found through them; it never creates, starts, stops, deletes or lists.
// Paths are relative to the api base (no /api prefix).
// ---------------------------------------------------------------------------
export const MAX_CHAT_CHARS = 500
export const MAX_CHAT_HISTORY = 10

const knownIds = new Set([params.get('project'), params.get('sim'), params.get('report')].filter(Boolean))

export const allowId = (id) => {
  if (id) knownIds.add(String(id))
}

const GET_RULES = [
  /^\/graph\/project\/([^/]+)$/,
  /^\/graph\/data\/([^/]+)$/,
  /^\/simulation\/([^/]+)(?:\/(?:profiles|profiles\/realtime|config|run-status|run-status\/detail|actions|timeline|agent-stats|posts|comments))?$/,
  /^\/report\/([^/]+)(?:\/(?:sections|progress))?$/,
  /^\/report\/([^/]+)\/section\/\d+$/,
  /^\/report\/by-simulation\/([^/]+)$/,
  /^\/consumer\/verdict\/([^/]+)$/
]
const POST_RULES = [/^\/simulation\/interview$/, /^\/report\/chat$/]

// Returns null when the call is allowed, otherwise a short reason.
export const checkEmbedRequest = (method, url, data) => {
  const path = String(url || '').split('?')[0]
  const m = String(method || 'get').toLowerCase()
  if (m === 'get') {
    for (const rule of GET_RULES) {
      const hit = rule.exec(path)
      if (hit) return knownIds.has(decodeURIComponent(hit[1])) ? null : 'unknown id'
    }
    return 'path not allowed'
  }
  if (m === 'post' && POST_RULES.some((r) => r.test(path))) {
    const body = data && typeof data === 'object' ? data : {}
    if (!knownIds.has(String(body.simulation_id))) return 'unknown simulation'
    const text = path === '/report/chat' ? body.message : body.prompt
    if (typeof text !== 'string' || text.length > MAX_CHAT_CHARS) return 'text too long'
    if (path === '/report/chat' && Array.isArray(body.chat_history) && body.chat_history.length > MAX_CHAT_HISTORY) {
      return 'history too long'
    }
    return null
  }
  return 'method not allowed'
}
