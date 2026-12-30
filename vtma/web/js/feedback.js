// What the user sees when something goes wrong or takes a while: errors in plain words with a next step,
// a progress bar for every install, download and voice that is getting ready, and the dialogs.
import { api, h } from './app.js'
import { icon } from './icons.js'

// ---------------------------------------------------------------- errors
const settings = (label, section) => ({ label, href: '#/settings/' + section })
const AI = settings('Open AI settings', 'ai')
const VOICE = settings('Open voice settings', 'voice')

// The first rule that matches wins: [pattern in the raw message, title, what to do, next step]
const RULES = [
  [/^the app is not answering/i, 'The app is not running', 'Start it again with "vtma serve", then try again.'],
  [/^lesson not found/i, 'This lesson is not here any more', 'It may have been deleted.', { label: 'Open the library', href: '#/library' }],
  [/GOOGLE_CLOUD_PROJECT|cloud project/i, 'Google does not accept this account in Gemini CLI',
    'Google asks work, school and some personal accounts for a Google Cloud project. A free Gemini API key works without one.',
    settings('Use a Gemini key instead', 'ai/new/gemini')],
  [/voice.*(not set up|not installed)/i, 'This voice is not set up yet', 'It needs a one-time download. After that it works offline.', settings('Set up the voice', 'voice')],
  [/reference voice/i, 'This voice engine needs a recording to imitate', 'Record or upload a few seconds of speech, or pick another voice engine.', VOICE],
  [/no voice backend worked/i, 'The narration could not be recorded', 'The chosen voice did not work. Try another one, then try again.', VOICE],
  [/download was interrupted|download was damaged/i, 'The download was interrupted', 'Check your internet connection and try again. It continues from where it stopped.'],
  [/not enough disk space|no space left/i, 'Not enough disk space', 'Free some space on this computer, then try again.'],
  [/out of memory|cuda.*memory|stopped unexpectedly/i, 'This computer ran out of memory', 'Close other heavy programs and try again, or choose a lighter voice such as Edge or Kokoro.', VOICE],
  [/node\.js is needed/i, 'Node.js is needed first', 'It is a free program that this tool runs on. Install it, then restart this app.', { label: 'Get Node.js', href: 'https://nodejs.org' }],
  [/invalid values:|(unknown|unrecognized|unexpected) (argument|option)/i, 'This program is out of date', 'Update it in Settings, then try again.', settings('Update it', 'ai')],
  [/no ai connection|not configured|unknown provider/i, 'No AI is connected yet', 'Connect one to start making lessons.', settings('Connect an AI', 'ai/new')],
  [/not installed or not on path|no command configured/i, 'The program for this AI is not installed', 'Settings can install it for you.', settings('Set it up', 'ai')],
  [/sign in|log ?in\b|not logged|unauthenticated|authentication|oauth|credentials/i, 'You need to sign in', 'Your sign-in is missing or has expired.', settings('Sign in', 'ai')],
  [/no api key|api key|\b40[13]\b|unauthori[sz]ed|forbidden/i, 'The API key was not accepted', 'It may be missing, mistyped or expired. Paste it again in Settings.', AI],
  [/usage limit/i, 'Your plan\'s limit is used up', 'It is renewed after a while; the technical details may say when. Then try again, or switch to another connection now.', AI],
  [/insufficient|billing|credit|\b402\b|quota/i, 'This account has no credit or quota left', 'Add credit with the provider, or use another connection.', AI],
  [/rate.?limit|\b429\b|too many requests|overloaded|\b529\b/i, 'The AI is busy, or your plan\'s limit is used up', 'Wait a little and try again, or switch to another connection.', AI],
  [/no model chosen/i, 'No model is chosen', 'Pick a model for this connection.', AI],
  [/model.*(not found|not exist|not supported|unsupported|not available|no access|invalid)|(unknown|invalid|unsupported) model/i,
    'That model is not available to you', 'Your plan may not include it, or it has been retired. Pick another one.', AI],
  [/hidden reasoning|budget on reasoning/i, 'The model spent its whole answer on thinking', 'Set Thinking to a lower level, or pick another model.', AI],
  [/could not reach http:\/\/(localhost|127)|local server/i, 'The AI on this computer is not running', 'Start it (for example Ollama or LM Studio), then try again.', AI],
  [/did not answer within|timed? ?out|without answering|stopped responding/i, 'It took too long to answer', 'Try again. If it keeps happening, pick a faster model or a lower Thinking level.', AI],
  [/network|failed to fetch|connect|getaddrinfo|dns|ssl/i, 'The connection failed', 'Check your internet connection and try again.'],
  [/no animation engine/i, 'The drawing engine is not installed', 'The system check shows what is missing.', settings('Open system check', 'system')],
  [/speech.to.text/i, 'Asking by voice is not set up', 'Type the question instead.'],
  [/already running/i, 'That is already in progress', 'You can follow it at the bottom of the page.'],
  [/empty (answer|reply)|unexpected response/i, 'The AI sent an empty answer', 'This is usually temporary. Try again.', AI]
]

export function explain(raw) {
  raw = String(raw || '').trim()
  for (const [test, title, help, action] of RULES) if (test.test(raw)) return { title, help, action, raw }
  // Messages written for people ("Give a topic, attach something…") are shown as they are.
  if (raw && raw.length < 160 && !/[{}\\<>_=|]|\b\w+(Error|Exception)\b|https?:|code \d|\b[45]\d\d\b/.test(raw)) return { title: raw, raw: '' }
  return { title: 'Something went wrong', help: 'Try again. If it keeps happening, the technical details say what failed.', raw }
}

// An error with its next step; what the program really said stays one click away. `actions`: extra buttons, first.
export function problem(raw, ...actions) {
  const e = explain(raw)
  return h('div.problem', { role: 'alert' }, h('div.problem-title', e.title), e.help ? h('div.muted', e.help) : null,
    actions.length || e.action ? h('div.row', actions, e.action ? link(e.action) : null) : null,
    e.raw && e.raw !== e.title ? h('details.tech', h('summary', 'Technical details'), h('pre', e.raw)) : null)
}
const link = a => h('a.btn.sm', { href: a.href, target: a.href.startsWith('http') ? '_blank' : null, rel: 'noopener' }, a.label)

const closeBtn = onclick => h('button.x', { title: 'Close', 'aria-label': 'Close', onclick }, icon('close', 14))

export function toast(msg, kind = 'info', ms = 5000) {
  const box = document.getElementById('toasts')
  const key = kind + msg
  for (const old of [...box.children]) if (old.dataset.key === key) old.remove()  // the same news twice is shown once
  const el = h('div.toast' + (kind === 'error' ? '.error' : ''), { 'data-key': key }, kind === 'error' ? problem(msg) : msg)
  if (kind === 'error') { ms = Math.max(ms, 12000); el.append(closeBtn(() => el.remove())) }
  box.append(el)
  setTimeout(() => el.querySelector('details[open]') || el.remove(), ms)
}

// For a button (or radio) that asks the server for something: off while it works, and a failure is always shown.
export const action = fn => async e => {
  const el = e.currentTarget
  el.disabled = true
  try { await fn(e) } catch (err) { toast(err.message, 'error') } finally { el.disabled = false }
}

// ---------------------------------------------------------------- dialogs and sound
export function dialog(title, ...kids) {
  const el = h('dialog.modal', { 'aria-label': title }, h('h2', title), kids)
  el.addEventListener('close', () => el.remove())
  el.addEventListener('mousedown', e => { if (e.target === el) el.close() })  // a click beside it
  document.body.append(el)
  el.showModal()
  return el
}

export function ask(title, text, yes) {
  return new Promise(res => {
    let ok = false
    const el = dialog(title, h('p.muted', text), h('div.row.end', h('button.btn', { onclick: () => el.close() }, 'Cancel'),
      h('button.btn.primary', { onclick: () => { ok = true; el.close() } }, yes)))
    el.addEventListener('close', () => res(ok))
  })
}

// Plays a recording: an address, or a Blob.
export async function playSound(src) {
  const url = src instanceof Blob ? URL.createObjectURL(src) : src
  const done = () => { if (url !== src) URL.revokeObjectURL(url) }
  const a = new Audio(url)
  a.onended = done
  try { await a.play() } catch (e) { done(); toast('This recording could not be played.', 'error') }
}

// ---------------------------------------------------------------- progress
const size = n => n >= 1e9 ? (n / 1e9).toFixed(1) + ' GB' : Math.round(n / 1e6) + ' MB'
export const span = s => s < 50 ? 'less than a minute' : s < 90 ? 'about a minute' : s < 3600 ? `about ${Math.round(s / 60)} minutes`
  : `about ${(s / 3600).toFixed(1)} hours`

export function bar(fraction) {
  const known = fraction !== null && fraction !== undefined
  return h('div.progress' + (known ? '' : '.unknown'), { role: 'progressbar', 'aria-valuemin': 0, 'aria-valuemax': 100,
    'aria-valuenow': known ? Math.round(100 * fraction) : null }, h('div', { style: known ? { width: `${100 * fraction}%` } : {} }))
}

export function taskView(t) {
  if (t.state === 'done') return h('div.task', h('div', h('b', t.title), h('span.muted', ' · done')))
  if (t.state === 'failed') return h('div.task', h('b', t.title), problem(t.error))
  const facts = t.total ? [`${Math.floor(100 * t.fraction)}%`, `${size(t.done)} of ${size(t.total)}`,
    t.stalled ? 'waiting for the internet connection…' : t.eta === null ? 'working out the time left…' : span(t.eta) + ' left'] : [`running for ${clock(t.elapsed)}`]
  return h('div.task', h('div', h('b', t.title)), h('div.small', t.stage || 'Starting…'), bar(t.total ? t.fraction : null), h('div.small.muted', facts.join(' · ')))
}
const clock = s => `${Math.floor(s / 60)}:${String(Math.floor(s % 60)).padStart(2, '0')}`

let tasks = []
let timer = null
const watchers = new Set()
const closed = new Set()
const keyOf = t => t.id + t.started

// Calls fn(tasks) with every change, until the element it belongs to leaves the page.
export function onActivity(el, fn) { watchers.add({ el, fn, seen: false }); fn(tasks) }

// Look now, e.g. right after starting something, rather than at the next quiet check.
export async function watchActivity() {
  clearTimeout(timer)
  try { tasks = (await api('/api/activity')).tasks || [] } catch (e) { /* the bar at the top says that the app is away */ }
  for (const w of [...watchers]) {
    if (w.el.isConnected) w.seen = true
    else if (w.seen) { watchers.delete(w); continue }
    try { w.fn(tasks) } catch (e) { console.error(e) }  // one broken card must not stop the others
  }
  drawDock()
  clearTimeout(timer)  // two looks at once must not leave two clocks running
  timer = setTimeout(watchActivity, tasks.some(t => t.state === 'running') ? 1000 : 5000)
}

function drawDock() {
  const dock = document.getElementById('activity')
  if (dock.querySelector('details[open]')) return  // someone is reading it
  const inline = new Set([...document.querySelectorAll('[data-task]')].map(el => el.dataset.task))  // shown on the page itself
  dock.replaceChildren(...tasks.filter(t => !closed.has(keyOf(t)) && !inline.has(t.id)).map(t => {
    const v = taskView(t)
    if (t.state !== 'running') v.append(closeBtn(() => { closed.add(keyOf(t)); drawDock() }))
    return v
  }))
}
