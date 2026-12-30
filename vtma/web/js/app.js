// visually teach me anything: router, shared helpers, "new lesson" and "library" pages.
import { renderPlayer, leavePlayer } from './player.js'
import { renderSettings } from './settings.js'
import { action, ask, problem, toast, watchActivity } from './feedback.js'
import { icon } from './icons.js'
export { toast }

// ---------------------------------------------------------------- helpers
export async function api(path, opts = {}) {
  const o = { ...opts, headers: { 'X-VTMA': '1', ...(opts.headers || {}) } }
  if (o.json !== undefined) { o.body = JSON.stringify(o.json); o.headers['Content-Type'] = 'application/json'; delete o.json }
  let r
  try { r = await fetch(path, o) } catch (e) { missed(); throw new Error('The app is not answering') }
  answered()
  if (!r.ok) {
    let msg = ''
    try { const d = await r.json(); msg = typeof d.detail === 'string' ? d.detail : JSON.stringify(d.detail) } catch (e) { /* not JSON */ }
    throw Object.assign(new Error(msg || `HTTP ${r.status} ${r.statusText}`), { status: r.status })
  }
  const ct = r.headers.get('content-type') || ''
  return ct.includes('application/json') ? r.json() : r
}

// Two requests in a row without an answer: the app itself has stopped, which one bar at the top says for every page.
let misses = 0
const offline = () => document.getElementById('offline')
function missed() { if (++misses >= 2) offline().hidden = false }
function answered() {
  misses = 0
  if (offline().hidden) return
  offline().hidden = true
  if (view().querySelector('.page-error')) route()  // this page could not load while the app was away
}

// h('div.card#id', {onclick}, child, ...)
export function h(sel, props, ...kids) {
  const m = sel.match(/^([a-z0-9]+)?((?:[.#][\w-]+)*)\.?$/i)
  const el = document.createElement((m && m[1]) || 'div')
  if (m && m[2]) for (const p of m[2].match(/[.#][\w-]+/g)) p[0] === '.' ? el.classList.add(p.slice(1)) : (el.id = p.slice(1))
  if (props && (typeof props !== 'object' || props instanceof Node || Array.isArray(props))) { kids.unshift(props); props = null }
  for (const [k, v] of Object.entries(props || {})) {
    if (v === undefined || v === null || v === false) continue
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v)
    else if (k === 'style' && typeof v === 'object') Object.assign(el.style, v)
    else if (k === 'html') el.innerHTML = v
    else if (k in el && typeof v !== 'string') el[k] = v
    else el.setAttribute(k, v === true ? '' : v)
  }
  for (const k of kids.flat(Infinity)) if (k !== null && k !== undefined && k !== false) el.append(k instanceof Node ? k : document.createTextNode(String(k)))
  return el
}

export const fmtTime = s => { s = Math.max(0, s || 0); const m = Math.floor(s / 60); return `${m}:${String(Math.floor(s % 60)).padStart(2, '0')}` }
export const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c])

export const STATUS = {
  queued: 'Waiting', reading: 'Reading', planning: 'Planning', making: 'Being made', ready: 'Ready',
  partial: 'Ready, some parts missing', failed: 'Failed', stopped: 'Stopped'
}
export const statusClass = s => ({ ready: 'ok', failed: 'bad', partial: 'bad', stopped: '' })[s] ?? 'busy'

export const LANGUAGES = ['English', 'Spanish', 'French', 'German', 'Italian', 'Portuguese', 'Arabic', 'Hindi', 'Chinese',
  'Japanese', 'Korean', 'Russian', 'Turkish', 'Dutch', 'Polish', 'Indonesian', 'Vietnamese', 'Ukrainian', 'Swedish',
  'Greek', 'Hebrew', 'Persian', 'Bengali', 'Urdu']

export let STATUS_INFO = null
export async function refreshStatus() {
  try {
    STATUS_INFO = await api('/api/status')
    const c = document.getElementById('conn')
    const p = STATUS_INFO.provider
    c.textContent = STATUS_INFO.configured ? `${p.label || p.preset}${p.model ? ' · ' + p.model : ''}` : 'No AI connection'
    c.classList.toggle('warn', !STATUS_INFO.configured)
  } catch (e) { /* the page that needs it says so */ }
  return STATUS_INFO
}

// ---------------------------------------------------------------- light and dark
const system = matchMedia('(prefers-color-scheme: light)')
const systemTheme = () => system.matches ? 'light' : 'dark'
function savedTheme() { try { return localStorage.getItem('theme') } catch (e) { return null } }
function showTheme() {
  const now = savedTheme() || document.documentElement.dataset.theme
  document.documentElement.dataset.theme = now
  const label = now === 'dark' ? 'Switch to light' : 'Switch to dark'
  const btn = document.getElementById('theme')
  btn.title = label; btn.setAttribute('aria-label', label)
  btn.replaceChildren(icon(now === 'dark' ? 'sun' : 'moon', 17))
}
document.getElementById('theme').addEventListener('click', () => {
  const next = document.documentElement.dataset.theme === 'dark' ? 'light' : 'dark'
  // choosing what the system uses anyway means following it again
  try { next === systemTheme() ? localStorage.removeItem('theme') : localStorage.setItem('theme', next) } catch (e) { /* lasts until the page is reloaded */ }
  document.documentElement.dataset.theme = next
  showTheme()
})
system.addEventListener('change', () => { if (!savedTheme()) { document.documentElement.dataset.theme = systemTheme(); showTheme() } })
showTheme()

// ---------------------------------------------------------------- router
const view = () => document.getElementById('view')
let visit = 0
async function route() {
  const mine = ++visit
  leavePlayer()
  document.querySelectorAll('dialog').forEach(d => d.close())
  const [, page, arg] = (location.hash || '#/').match(/^#\/?([^/]*)\/?(.*)$/) || []
  document.querySelectorAll('[data-nav]').forEach(a => {
    const on = a.dataset.nav === (page || 'new') || (page === 'lesson' && a.dataset.nav === 'library')
    on ? a.setAttribute('aria-current', 'page') : a.removeAttribute('aria-current')
  })
  // Every visit draws into its own element: a slow page that was left cannot write into the next one.
  const v = h('div')
  const wait = h('div.loading', h('span.spinner'))
  view().replaceChildren(wait, v)
  window.scrollTo(0, 0)
  try {
    if (!page) await renderNew(v)
    else if (page === 'library') await renderLibrary(v)
    else if (page === 'lesson') await renderPlayer(v, decodeURIComponent(arg))
    else if (page === 'settings') await renderSettings(v, arg)
    else v.append(h('div.empty', h('h1', 'Page not found'), h('a.btn', { href: '#/' }, 'Make a lesson')))
  } catch (e) {
    if (mine !== visit) return
    console.error(e)
    v.replaceChildren(h('div.notice.page-error', problem(e.message, h('button.btn.sm', { onclick: route }, 'Try again'))))
  } finally { wait.remove() }
}
window.addEventListener('hashchange', () => route().then(watchActivity))
// The last net: whatever nothing else caught is still told, once.
window.addEventListener('unhandledrejection', e => {
  if (e.reason && e.reason.name === 'AbortError') return
  toast((e.reason && e.reason.message) || String(e.reason), 'error')
})

// ---------------------------------------------------------------- new lesson
const EXAMPLES = [
  'Why is the sky blue but sunsets orange?', 'How does a neural network learn?', 'What is a Fourier transform, really?',
  'How do vaccines train the immune system?', 'Why does e^(iπ) = -1?', 'How does public-key cryptography work?',
  'What causes the seasons?', 'How does a transformer (the AI kind) pay attention?'
]

async function renderNew(v) {
  const st = await refreshStatus()
  if (!st) throw new Error('The app is not answering')
  const d = (st && st.defaults) || {}
  const files = []
  let engine = d.engine || 'auto', minutes = d.minutes || 5
  const [voiceList] = await Promise.all([api('/api/voices').catch(() => ({ voices: [] }))])

  const topic = h('textarea', { placeholder: 'What do you want to understand? Ask anything, paste notes, or attach a lecture…', rows: 3 })
  const fileInput = h('input', { type: 'file', multiple: true, class: 'hidden',
    accept: '.pdf,.pptx,.docx,.txt,.md,.tex,.html,.htm,.ipynb,.csv,.json,.py,.png,.jpg,.jpeg,.webp,.mp3,.wav,.m4a,.mp4,.mov,.webm,.srt,.vtt' })
  const tags = h('div.tags')
  const urlInput = h('input', { type: 'url', placeholder: 'or paste a link', 'aria-label': 'Link to an article, arXiv paper or PDF' })
  const go = h('button.btn.primary', { onclick: submit, title: 'Ctrl + Enter' }, 'Teach me')
  const box = h('div.ask-box', topic, tags, h('div.attach-row',
    h('button.btn.ghost', { onclick: () => fileInput.click(), title: 'Lecture, slides, paper, notes or a recording' }, icon('attach'), 'Attach files'),
    urlInput, go), fileInput)

  const showFiles = () => {
    tags.innerHTML = ''
    files.forEach((f, i) => tags.append(h('span.file-tag', f.name, h('button', { title: 'Remove', 'aria-label': `Remove ${f.name}`, onclick: () => { files.splice(i, 1); showFiles(); lenSeg() } }, icon('close', 13)))))
  }
  const addFiles = list => { for (const f of list) files.push(f); showFiles(); lenSeg() }
  fileInput.onchange = () => { addFiles(fileInput.files); fileInput.value = '' }
  box.addEventListener('dragover', e => { e.preventDefault(); box.classList.add('drag') })
  box.addEventListener('dragleave', () => box.classList.remove('drag'))
  box.addEventListener('drop', e => { e.preventDefault(); box.classList.remove('drag'); addFiles(e.dataTransfer.files) })

  const engines = (st && st.engines) || []
  const engSeg = h('div.seg', { role: 'group', 'aria-label': 'Style' })
  const engOpts = [['auto', 'Auto'], ['manim', 'Chalkboard'], ['canvas', 'Storybook']]
  const drawEng = () => { engSeg.innerHTML = ''; engOpts.forEach(([k, label]) => engSeg.append(h('button', {
    'aria-pressed': String(engine === k), disabled: k !== 'auto' && !engines.includes(k),
    title: k === 'manim' ? 'Precise maths-style animation (Manim)' : k === 'canvas' ? 'Illustrated 2.5D story animation' : 'Let the AI pick',
    onclick: () => { engine = k; drawEng() } }, label))) }
  drawEng()
  const lenBox = h('div.seg', { role: 'group', 'aria-label': 'Length' })
  const lenSeg = () => {
    lenBox.innerHTML = ''
    const opts = [[2, '2 min'], [5, '5 min'], [10, '10 min'], [20, '20 min']]
    if (minutes !== 'full' && !opts.some(o => o[0] === minutes)) opts.push([minutes, `${minutes} min`])  // set in Settings > Defaults
    opts.sort((a, b) => a[0] - b[0])
    if (files.length || urlInput.value.trim()) opts.push(['full', 'Cover everything'])
    if (minutes === 'full' && !opts.some(o => o[0] === 'full')) minutes = 5
    opts.forEach(([k, label]) => lenBox.append(h('button', { 'aria-pressed': String(minutes === k), onclick: () => { minutes = k; lenSeg() } }, label)))
    lookDefault()  // attaching something changes whether the topic is looked up (by default)
  }
  // Look it up on the web first: by default (Settings) only for a topic with nothing attached
  const mode = (st && st.research) || 'auto'
  let lookTouched = false
  const look = h('input', { type: 'checkbox', onchange: () => { lookTouched = true } })
  const lookDefault = () => { if (!lookTouched) look.checked = mode === 'on' || (mode === 'auto' && !files.length && !urlInput.value.trim()) }
  urlInput.oninput = lenSeg
  lenSeg()
  const level = h('input', { type: 'text', value: d.level || '', list: 'levels' })
  const levels = h('datalist#levels', ['a curious 10-year-old', 'curious high-school student', 'first-year university student',
    'final-year undergraduate preparing for an exam', 'graduate student', 'working professional, no maths background'].map(x => h('option', { value: x })))
  const lang = h('select', LANGUAGES.map(l => h('option', { value: l, selected: l === (d.language || 'English') }, l)))
  const voiceSel = h('select', h('option', { value: '' }, 'Default voice (Settings)'),
    (voiceList.voices || []).map(vc => h('option', { value: vc.id }, vc.name)))

  async function submit() {
    if (!topic.value.trim() && !files.length && !urlInput.value.trim()) { topic.focus(); return toast('Type a topic or attach something first.') }
    go.disabled = true; go.replaceChildren(h('span.spinner'), 'Starting…')
    const fd = new FormData()
    fd.append('topic', topic.value)
    const options = { engine, minutes, level: level.value, language: lang.value }
    if (lookTouched) options.research = look.checked
    if (voiceSel.value) options.voice = { reference: voiceSel.value }
    fd.append('options', JSON.stringify(options))
    fd.append('urls', urlInput.value)
    files.forEach(f => fd.append('files', f, f.name))
    try {
      const lesson = await api('/api/lessons', { method: 'POST', body: fd })
      if (go.isConnected) location.hash = '#/lesson/' + lesson.id  // else they went elsewhere: it is in the library
    } catch (e) { toast(e.message, 'error'); go.disabled = false; go.textContent = 'Teach me' }
  }
  topic.addEventListener('keydown', e => { if (e.key === 'Enter' && (e.metaKey || e.ctrlKey)) submit() })

  const warn = !st.configured ? h('div.next', h('div', h('b', 'First, connect an AI. '), h('span.muted', 'A ChatGPT, Claude or Copilot subscription you already have works.')),
    h('a.btn.primary', { href: '#/settings/ai/new' }, 'Connect an AI')) :
    (!engines.length ? h('div.notice', problem('No animation engine is installed.')) : null)
  const opt = (label, control, tag = 'label') => h(tag + '.opt', h('span', label), control)

  v.append(h('div.hero', warn,
    h('h1', 'What should we picture today?'),
    h('p.lead', 'Get an animated, narrated explanation. Pause any time and ask: the board changes to answer you, then the lesson carries on.'),
    box,
    h('div.opts',
      opt('Style', engSeg, 'div'), opt('Length', lenBox, 'div'), opt('Explain it for', h('div.editable', level, levels, icon('edit', 14))), opt('Language', lang),
      opt('Narrator voice', voiceSel),
      opt(h('span', { title: 'The AI searches the web and reads good explanations before planning (Settings > Web research)' }, 'Look it up on the web first'), look)),
    h('div.examples', h('h3', 'Or try one of these'),
      EXAMPLES.map(x => h('button', { onclick: () => { topic.value = x; topic.focus(); window.scrollTo({ top: 0, behavior: 'smooth' }) } }, x)))))
  topic.focus()
}

// ---------------------------------------------------------------- library
async function renderLibrary(v) {
  const list = await api('/api/lessons')
  const empty = () => h('div.empty', h('p.muted', 'Nothing here yet.'), h('a.btn.primary', { href: '#/' }, 'Make your first lesson'))
  v.append(h('div.page-head', h('h1', 'Your lessons'), list.length ? h('a.btn', { href: '#/' }, icon('plus'), 'New lesson') : null))
  if (!list.length) return v.append(empty())
  const grid = h('div.lib')
  for (const l of list) {
    const title = l.title || l.topic || 'Untitled'
    const thumb = h('div.thumb', h('span', STATUS[l.status] || l.status))
    // a picture that is missing leaves the words behind it
    if (l.poster) thumb.append(h('img', { src: `/files/${l.id}/${l.poster}`, alt: '', loading: 'lazy', onerror: e => e.target.remove() }))
    const del = h('button.btn.sm.ghost.icon.danger', { title: 'Delete', 'aria-label': `Delete ${title}`, onclick: action(async () => {
      if (!await ask('Delete this lesson?', `"${title}" and its video are removed for good.`, 'Delete')) return
      await api(`/api/lessons/${l.id}`, { method: 'DELETE' })
      card.remove()
      if (!grid.children.length) grid.replaceWith(empty())
    }) }, icon('trash'))
    const card = h('article.lcard', thumb,
      h('div.body', h('a.title', { href: '#/lesson/' + l.id }, title), del,
        h('div.meta', [h('span.pill.' + statusClass(l.status), STATUS[l.status] || l.status), h('span', `${l.ready} of ${l.segments || '?'} parts`),
          l.duration ? h('span', fmtTime(l.duration)) : null, l.questions ? h('span', `${l.questions} question${l.questions > 1 ? 's' : ''}`) : null])))
    grid.append(card)
  }
  v.append(grid)
}

refreshStatus().then(route).then(watchActivity)
