// The lesson player: plays segments in order, lets the learner pause and ask,
// plays the visual answer (an "aside"), then returns to the exact sentence it interrupted.
import { api, h, fmtTime, STATUS, statusClass } from './app.js'
import { action, bar, dialog, explain, problem, span, toast } from './feedback.js'
import { icon } from './icons.js'

let P = null
export function leavePlayer() { if (P) { P.destroy(); P = null } }
export async function renderPlayer(v, id) { P = new Player(v, id); await P.init() }

const SPEECH_LANG = { English: 'en-US', Spanish: 'es-ES', French: 'fr-FR', German: 'de-DE', Italian: 'it-IT', Portuguese: 'pt-BR',
  Arabic: 'ar-EG', Hindi: 'hi-IN', Chinese: 'zh-CN', Japanese: 'ja-JP', Korean: 'ko-KR', Russian: 'ru-RU', Turkish: 'tr-TR',
  Dutch: 'nl-NL', Polish: 'pl-PL', Indonesian: 'id-ID', Vietnamese: 'vi-VN', Ukrainian: 'uk-UA', Swedish: 'sv-SE',
  Greek: 'el-GR', Hebrew: 'he-IL', Persian: 'fa-IR', Bengali: 'bn-IN', Urdu: 'ur-PK' }
const QUICK = ["I'm lost, explain this part again", 'Show me a concrete example', 'Why is that true?',
  'Can you draw it differently?', 'Slow down: what does this symbol mean?', 'How is this used in real life?']
const BUSY = new Set(['queued', 'reading', 'planning', 'making'])
const PART = { planned: 'waiting', writing: 'writing', voicing: 'recording', rendering: 'drawing', thinking: 'starting', failed: 'not made' }

// Roughly how much of a part is done. Drawing takes most of the time and says which line it is at.
function partDone(s) {
  if (s.state === 'ready' || s.state === 'failed') return 1
  const line = /line (\d+) of (\d+)/.exec(s.stage || '')
  if (s.state === 'rendering') return line ? 0.35 + 0.55 * (line[1] - 1) / line[2] : /finished part|Keeping/.test(s.stage || '') ? 0.92 : 0.35
  return { writing: 0.1, voicing: 0.3 }[s.state] || 0
}
const bigPlay = onclick => h('button.bigplay', { onclick, title: 'Play', 'aria-label': 'Play' }, icon('play', 26))
const iconBtn = (name, title, onclick) => h('button.btn.ghost.icon', { title, 'aria-label': title, onclick }, icon(name))
const within = (promise, seconds, msg) => Promise.race([promise, new Promise((_, no) => setTimeout(() => no(new Error(msg)), seconds * 1000))])

// Talks to the sandboxed canvas iframe (no network, opaque origin) with postMessage.
class FrameBridge {
  constructor(iframe) {
    this.iframe = iframe; this.n = 0; this.wait = {}; this.onError = null
    this.ready = new Promise(res => { this._ready = res })
    this.onmsg = e => {
      if (e.source !== iframe.contentWindow) return
      const m = e.data || {}
      if (m.type === 'ready') this._ready()
      else if ((m.type === 'loaded' || m.type === 'snapshot') && this.wait[m.id]) { this.wait[m.id](m); delete this.wait[m.id] }
      else if (m.type === 'error' && this.onError) this.onError(m.message)
    }
    window.addEventListener('message', this.onmsg)
  }
  // the iframe is gone once the learner leaves the page; late calls from pending work then do nothing
  post(m) { const w = this.iframe.contentWindow; if (w) w.postMessage(m, '*'); return !!w }
  request(m) { const id = ++this.n; return new Promise(res => { this.wait[id] = res; if (!this.post({ ...m, id })) { delete this.wait[id]; res({}) } }) }
  async load(code, spec, frame, t) {
    await within(this.ready, 20, 'The drawing area did not start. Reload the page.')
    return this.request({ type: 'load', code, spec, frame, t })
  }
  draw(t) { this.post({ type: 'draw', t }) }
  async snapshot(t) { const r = await this.request({ type: 'snapshot', t }); return r.data }
  destroy() { window.removeEventListener('message', this.onmsg) }
}

const dataURL = blob => new Promise(res => { const r = new FileReader(); r.onload = () => res(r.result); r.readAsDataURL(blob) })
const dataURLtoBlob = async url => (await fetch(url)).blob()

class Player {
  constructor(root, id) {
    this.root = root; this.id = id; this.lesson = null; this.cur = null; this.stack = []
    this.pending = null; this.waitingFor = null; this.captions = true; this.rate = 1; this.timer = null; this.dead = false
    this.codeCache = {}; this.sideKey = ''; this.tab = 'outline'; this.started = false; this.errShown = {}; this.loads = 0
  }

  // ------------------------------------------------------------ setup
  async init() {
    this.lesson = await api(`/api/lessons/${this.id}`)
    if (this.dead) return  // left while it was loading
    this.build()
    this.update()
    this.poll()
    this.keys = e => this.onKey(e)
    document.addEventListener('keydown', this.keys)
  }

  destroy() {
    this.dead = true; clearTimeout(this.timer); clearTimeout(this.badgeTimer); cancelAnimationFrame(this.raf)
    document.removeEventListener('keydown', this.keys)
    this.video?.pause(); this.audio?.pause(); this.bridge?.destroy()
    this.stopMic?.()
  }

  build() {
    const L = this.lesson
    this.video = h('video', { playsinline: true, preload: 'auto' })
    this.iframe = h('iframe', { src: '/canvas-frame.html', sandbox: 'allow-scripts', title: 'lesson animation', class: 'hidden' })
    this.audio = h('audio', { preload: 'auto' })
    this.bridge = new FrameBridge(this.iframe)
    this.bridge.onError = msg => {
      const key = this.cur && this.cur.clip.id
      if (key && !this.errShown[key]) { this.errShown[key] = 1; console.warn('scene error', msg); toast('Part of this picture could not be drawn. "Redo" in the outline makes it again.', 'info', 8000) }
    }
    this.caption = h('div.caption.hidden')
    this.badge = h('div.badge-aside.hidden')
    this.overlay = h('div.overlay.hidden')
    this.stage = h('div.stage', this.video, this.iframe, this.caption, this.badge, this.overlay)
    this.stage.addEventListener('click', e => { if (e.target === this.stage || e.target === this.video || e.target === this.caption) this.toggle() })
    for (const m of [this.video, this.audio]) {
      m.addEventListener('timeupdate', () => this.onTime())
      m.addEventListener('ended', () => this.onEnded())
      m.addEventListener('play', () => this.syncButtons())
      m.addEventListener('pause', () => this.syncButtons())
      m.addEventListener('error', () => { if (this.cur && m === this.media && !this.loading) this.showBroken('The recording stopped loading.') })
    }
    this.playBtn = iconBtn('play', 'Play', () => this.toggle())
    this.timeline = h('div.timeline')
    this.timeLabel = h('span.time', '0:00')
    const rate = h('select', { title: 'Speed', 'aria-label': 'Speed',
      onchange: e => { this.rate = +e.target.value; this.media && (this.media.playbackRate = this.rate) } },
    [0.75, 1, 1.25, 1.5, 1.75].map(r => h('option', { value: r, selected: r === 1 }, r + '×')))
    this.ccBtn = iconBtn('captions', 'Captions (c)', () => this.toggleCaptions())
    this.ccBtn.setAttribute('aria-pressed', 'true')
    this.controls = h('div.controls', iconBtn('prev', 'Previous part', () => this.skip(-1)), this.playBtn, iconBtn('next', 'Next part (n)', () => this.skip(1)),
      this.timeline, this.timeLabel, rate, this.ccBtn, iconBtn('fullscreen', 'Full screen (f)', () => this.fullscreen()))

    // Ask bar
    this.askInput = h('input', { type: 'text', placeholder: 'Ask anything about what you see', title: 'Press / to ask', 'aria-label': 'Your question', maxlength: 2000 })
    this.askInput.addEventListener('focus', () => this.pause())
    this.askInput.addEventListener('keydown', e => { if (e.key === 'Enter') this.ask() })
    this.askBtn = h('button.btn.primary', { onclick: () => this.ask() }, 'Ask')
    this.micBtn = iconBtn('mic', 'Ask by voice', () => this.mic())
    this.micBtn.classList.add('mic')
    const askbar = h('div.askbar', h('div.askline', this.askInput, this.micBtn, this.askBtn),
      h('div.chips', QUICK.map(q => h('button.chip', { onclick: () => { this.askInput.value = q; this.ask() } }, q))))

    this.head = h('div.player-head')
    this.makebar = h('div.makebar')
    this.sideBody = h('div.tabbody')
    this.tabs = h('div.tabs', { role: 'tablist' }, [['outline', 'Outline'], ['transcript', 'Transcript'], ['questions', 'Questions']]
      .map(([k, label]) => h('button', { role: 'tab', 'data-tab': k, onclick: () => { this.tab = k; this.sideKey = ''; this.renderSide() } }, label)))
    this.root.append(h('div.player',
      h('div', this.head, this.makebar, this.stage, this.controls, askbar),
      h('aside.side', this.tabs, this.sideBody)))
    this.drawLoop()
  }

  // ------------------------------------------------------------ data
  async poll() {
    if (this.dead) return
    try {
      const L = await api(`/api/lessons/${this.id}`)
      this.lesson = L
      this.update()
    } catch (e) {
      if (this.dead) return
      if (e.status === 404) { this.pause(); return this.showOverlay(problem(e.message)) }
      if (e.status || !/not answering/.test(e.message)) console.error(e)  // else the app is away: the bar at the top says so
    }
    if (this.dead) return
    const L = this.lesson
    const busy = BUSY.has(L.status) || (L.asides || []).some(a => !['ready', 'failed'].includes(a.state)) ||
      (L.export && L.export.state === 'running') || this.waitingFor || this.pending
    this.timer = setTimeout(() => this.poll(), busy ? 1500 : 8000)
  }

  segs() { return this.lesson.segments || [] }
  asides() { return this.lesson.asides || [] }
  find(id) {
    const s = this.segs().find(x => x.id === id); if (s) return [s, 'segments']
    const a = this.asides().find(x => x.id === id); if (a) return [a, 'asides']
    return [null, null]
  }
  url(kind, clip, name) { return `/files/${this.id}/${kind}/${clip.id}/${name}?v=${clip.version || 0}` }

  update() {
    const L = this.lesson
    this.renderHead()
    this.renderMaking()
    this.renderTimeline()
    this.renderSide()
    const ready = this.segs().filter(s => s.state === 'ready')
    if (!this.started) {
      // a lesson starts at its first part: parts can finish out of order
      const first = this.firstPart()
      if ((first && first.state === 'ready') || (ready.length && !BUSY.has(L.status))) this.showStart()
      else if (BUSY.has(L.status)) this.showProgress()
    }
    if (this.waitingFor && !(this.pending && !this.pending.background)) {  // a question being answered comes first
      const s = this.segs().find(x => x.id === this.waitingFor)
      if (!s) { this.waitingFor = null; this.onEnded() }
      else if (s.state === 'ready') { this.waitingFor = null; this.hideOverlay(); this.load(s, 'segments', 0, true) }
      else if (s.state === 'failed') this.showFailed(s)
      else this.showWaiting(s)
    }
    if (this.pending) this.checkPending()
    if (!ready.length && !BUSY.has(L.status)) {
      const failed = this.segs().find(s => s.state === 'failed')
      const error = L.error || (failed && failed.error)
      this.showOverlay(h('h2', error ? 'This lesson could not be made' : 'This lesson was stopped before a part was ready'), error ? problem(error) : null,
        h('div.row', h('button.btn.primary', { onclick: action(() => this.resume()) }, error ? 'Try again' : 'Continue making')))
    }
  }

  // ------------------------------------------------------------ header / timeline / side
  renderHead() {
    const L = this.lesson
    const plan = L.plan || {}
    const exportBtn = h('button.btn', { onclick: () => this.exportDialog(), disabled: !this.segs().some(s => s.state === 'ready') }, icon('download'), 'Export MP4')
    const busy = BUSY.has(L.status)
    const stopBtn = busy ? h('button.btn.ghost', { onclick: action(async () => { await api(`/api/lessons/${this.id}/stop`, { method: 'POST' }); await this.refresh() }) }, icon('stop', 13), 'Stop making')
      : (['stopped', 'partial', 'failed'].includes(L.status) ? h('button.btn.ghost', { onclick: action(() => this.resume()) }, icon('redo'), 'Continue making') : null)
    const key = JSON.stringify([L.title, L.status, L.stage, plan.subtitle, L.engine, !!stopBtn, exportBtn.disabled])
    if (key === this.headKey) return
    this.headKey = key
    this.head.replaceChildren(
      h('div', h('h1', L.title || L.topic || 'New lesson'), h('div.facts', h('span.pill.' + statusClass(L.status), STATUS[L.status] || L.status),
        busy && L.stage ? h('span', L.stage) : null, L.engine ? h('span', L.engine === 'manim' ? 'Chalkboard' : 'Storybook') : null,
        plan.subtitle ? h('span', plan.subtitle) : null)),
      h('div.row', stopBtn, exportBtn))
  }

  // How far the whole lesson is, once there is something to watch (before that, the picture area says it).
  renderMaking() {
    const segs = this.segs()
    const show = this.started && BUSY.has(this.lesson.status) && segs.length
    this.makebar.replaceChildren(...(show ? [bar(this.fraction()), h('div.small.muted', this.progressText())] : []))
  }

  fraction() { const segs = this.segs(); return segs.length ? segs.reduce((n, s) => n + partDone(s), 0) / segs.length : null }

  progressText() {
    const segs = this.segs()
    const ready = segs.filter(s => s.state === 'ready')
    const timed = ready.filter(s => s.seconds_taken)
    const left = segs.reduce((n, s) => n + 1 - partDone(s), 0)
    const atOnce = Math.max(1, segs.filter(s => !['ready', 'failed', 'planned'].includes(s.state)).length)
    const each = timed.length ? timed.reduce((n, s) => n + s.seconds_taken, 0) / timed.length : 0
    return `${ready.length} of ${segs.length} parts ready · ` + (each ? `${span(each * left / atOnce)} left` : 'the time left shows once the first part is done')
  }

  renderTimeline() {
    const tl = this.timeline
    const key = JSON.stringify([this.segs().map(s => [s.id, s.title, s.state, s.version, s.duration]), this.asides().map(a => [a.id, a.state, a.version])])
    if (key === this.timeKey) return this.onTime()
    this.timeKey = key
    tl.innerHTML = ''
    for (const s of this.segs()) {
      const d = s.duration || s.seconds || 40
      const cls = s.state === 'ready' ? 'ready' : s.state === 'failed' ? 'failed' : s.state === 'planned' ? '' : 'busy'
      const blk = h('div.blk' + (cls ? '.' + cls : ''), { style: { flexGrow: d }, title: `${s.title} (${PART[s.state] || s.state})` })
      blk.append(h('div.bar', h('div.fill', { style: { width: '0%' } })))
      for (const a of this.asides().filter(a => a.segment === s.id && !a.parent)) {
        blk.append(h('div.qm', { style: { left: `${Math.min(98, 100 * a.t / d)}%` }, title: a.question,
          onclick: e => { e.stopPropagation(); if (a.state === 'ready') this.playAside(a, this.here()) } }))
      }
      blk.addEventListener('click', e => {
        if (s.state !== 'ready') return toast(`"${s.title}" is not ready yet.`)
        const r = blk.getBoundingClientRect()
        this.started = true
        this.load(s, 'segments', d * (e.clientX - r.left) / r.width, true)
      })
      blk.dataset.id = s.id
      tl.append(blk)
    }
    this.onTime()
  }

  renderSide() {
    const L = this.lesson
    const key = this.tab + JSON.stringify(this.tab === 'transcript' ? this.segs().map(s => [s.id, s.version]) :
        this.tab === 'questions' ? [this.asides().map(a => [a.id, a.state, a.stage]), (L.adaptations || []).length] :
          this.segs().map(s => [s.id, s.state, s.stage, s.version, s.error, !!s.polishing]).concat(BUSY.has(L.status) ? [] : [(L.log || []).length]))
    this.tabs.querySelectorAll('button').forEach(b => b.setAttribute('aria-selected', String(b.dataset.tab === this.tab)))
    if (key === this.sideKey) return
    this.sideKey = key
    const body = this.sideBody
    body.innerHTML = ''
    if (this.tab === 'outline') {
      if (!this.segs().length) body.append(h('p.muted.small', L.stage || 'Planning…'))
      this.segs().forEach((s, i) => {
        const busy = !['ready', 'failed', 'planned'].includes(s.state)
        const pill = h('span.pill.' + (s.state === 'ready' ? 'ok' : s.state === 'failed' ? 'bad' : busy ? 'busy' : ''),
          s.state === 'ready' ? fmtTime(s.duration) : PART[s.state] || s.state)
        const acts = h('div.acts')
        if (s.state === 'ready' || s.state === 'failed') {
          acts.append(h('button.btn.sm', { onclick: e => { e.stopPropagation(); this.redo(s) } }, s.state === 'failed' ? 'Try again' : 'Redo…'))
        }
        const item = h('div.item' + (s.state === 'ready' ? '.can' : ''), { 'data-id': s.id, onclick: () => { if (s.state === 'ready') { this.started = true; this.load(s, 'segments', 0, true) } } },
          h('div.t', h('span', `${i + 1}. ${s.title}`), pill),
          h('div.d' + (busy || s.error ? '' : '.goal'), busy ? s.stage || s.state : (s.error ? explain(s.error).title : s.goal)),
          s.fallback ? h('div.d', 'Shown with a simpler picture. "Redo" tries the full one again.') : null,
          s.polishing ? h('div.d', 'Tidying the layout (you can watch it already)') : null,
          acts)
        body.append(item)
      })
      const srcs = ((L.research && L.research.sources) || []).filter(x => /^https?:\/\//.test(x.url || ''))
      if (srcs.length) body.append(h('details',
        h('summary.muted.small', `Looked up before planning: ${srcs.length} source${srcs.length > 1 ? 's' : ''}`),
        srcs.map(x => h('p.small.mt-1', h('a', { href: x.url, target: '_blank', rel: 'noopener noreferrer' }, x.title || x.url)))))
      if ((L.log || []).length) body.append(h('details.tech', { open: !!this.logOpen, ontoggle: e => { this.logOpen = e.target.open } }, h('summary', 'Technical details'),
        h('div.loglines', L.log.slice().reverse().map(e => h('div.' + e.level, `${new Date(e.t * 1000).toLocaleTimeString()}  ${e.msg}`)))))
    } else if (this.tab === 'transcript') {
      for (const s of this.segs()) {
        if (!s.lines) continue
        body.append(h('div.tline.head', s.title))
        s.lines.forEach((ln, i) => body.append(h('div.tline', { 'data-k': `${s.id}:${i}`, onclick: () => { this.started = true; this.load(s, 'segments', ln.start, true) } }, ln.text)))
      }
      if (!body.children.length) body.append(h('p.muted.small', 'The narration appears here as parts are made.'))
    } else if (this.tab === 'questions') {
      const list = this.asides()
      if (!list.length) body.append(h('p.muted.small', 'Pause at any moment and ask. The answer is drawn on the board, then the lesson picks up where it stopped.'))
      for (const a of list.slice().reverse()) {
        const seg = this.segs().find(s => s.id === a.segment)
        body.append(h('div.item' + (a.state === 'ready' ? '.can' : ''), { onclick: () => a.state === 'ready' && this.playAside(a, this.here()) },
          h('div.t', h('span', a.question.slice(0, 120)), h('span.pill.' + (a.state === 'ready' ? 'ok' : a.state === 'failed' ? 'bad' : 'busy'), a.state === 'ready' ? fmtTime(a.duration) : PART[a.state] || a.state)),
          h('div.d', `${seg ? seg.title : a.segment} at ${fmtTime(a.t)}` + (a.summary ? ' · ' + a.summary : '')),
          a.state === 'failed' ? h('div.d', explain(a.error).title) : null,
          a.state === 'failed' ? h('div.acts', h('button.btn.sm', { onclick: e => { e.stopPropagation(); this.retry(a.id) } }, 'Try again')) : null))
      }
      for (const ad of (L.adaptations || []).slice().reverse()) body.append(h('div.adapt', ad.note))
    }
    this.highlight()
  }

  highlight() {
    if (!this.cur) return
    const { clip, kind } = this.cur
    this.sideBody.querySelectorAll('.item.on, .tline.on').forEach(x => x.classList.remove('on'))
    if (kind !== 'segments') return
    const it = this.sideBody.querySelector(`.item[data-id="${clip.id}"]`)
    it && it.classList.add('on')
    if (this.tab === 'transcript' && clip.lines) {
      const k = this.lineIdx(clip, this.media.currentTime)
      const el = this.sideBody.querySelector(`.tline[data-k="${clip.id}:${k}"]`)
      if (el) { el.classList.add('on'); if (el !== this.lastLineEl) { this.lastLineEl = el; el.scrollIntoView({ block: 'nearest', behavior: 'smooth' }) } }
    }
  }

  // ------------------------------------------------------------ overlays
  // Checked again every second or so: the same words are left alone, so that details someone opened stay open.
  showOverlay(...kids) {
    kids = kids.filter(Boolean)
    const key = kids.map(k => k.outerHTML).join('')
    if (key === this.overlayKey) return
    this.overlayKey = key
    this.overlay.className = 'overlay'; this.overlay.dataset.kind = ''
    this.overlay.replaceChildren(...kids)
  }
  showGlass(...kids) { this.showOverlay(...kids); this.overlay.classList.add('glass') }
  hideOverlay() { this.overlayKey = ''; this.overlay.className = 'overlay hidden'; this.overlay.innerHTML = '' }

  // The next part could not be made. Several in a row are told, tried again and skipped as one.
  showFailed(s) {
    const segs = this.segs()
    const from = segs.indexOf(s)
    let to = from
    while (segs[to + 1] && segs[to + 1].state === 'failed') to++
    const next = segs[to + 1]
    this.showOverlay(h('h2', to > from ? `Parts ${from + 1} to ${to + 1} could not be made` : `"${s.title}" could not be made`), problem(s.error),
      h('div.row', h('button.btn.primary', { onclick: action(() => to > from ? this.resume() : this.retry(s.id)) }, 'Try again'),
        next ? h('button.btn', { onclick: () => { this.waitingFor = null; this.skipTo(segs[to], 1) } }, to > from ? `Skip to part ${to + 2}` : 'Skip it') : null))
  }

  // A part that is made but does not play: a file that is missing or damaged, or the app went away.
  showBroken(msg) {
    if (!this.cur || this.dead) return
    const { clip, kind } = this.cur
    const t = this.media.currentTime || 0
    this.showOverlay(h('h2', 'This part does not play'), problem(msg), h('div.row',
      h('button.btn.primary', { onclick: () => this.load(clip, kind, t, true) }, 'Try again'),
      kind === 'asides' ? h('button.btn', { onclick: () => this.onEnded() }, 'Back to the lesson') : h('button.btn', { onclick: () => this.skipTo(clip, 1) }, 'Next part')))
  }

  showProgress() {
    const L = this.lesson
    const first = this.firstPart()
    const at = L.status === 'making' && first ? { writing: 2, voicing: 3, rendering: 4 }[first.state] ?? 2
      : L.status === 'planning' ? 1 : 0
    const steps = [/look/i.test(L.stage || '') ? 'Looking the topic up' : 'Reading your topic', 'Planning the lesson',
      'Writing the first part', 'Recording the voice', 'Drawing the animation']
    const doing = at >= 2 && first ? first.stage : L.stage
    this.showOverlay(h('h2', 'Making your lesson'),
      h('div.making', steps.map((s, i) => h('div.stepline' + (i === at ? '.now' : ''), h('span.mark', i < at ? icon('check', 14) : i === at ? h('span.spinner') : null),
        h('span', s, i === at && doing && doing !== s ? h('span.muted.small', ' · ' + doing) : null))),
      bar(at >= 2 && first ? 0.25 + 0.75 * partDone(first) : [0.05, 0.12][at]),
      h('div.small.muted', this.segs().length ? this.progressText() : 'The first part usually takes a few minutes. It can be watched while the rest is being made.')),
      this.readyNote())
  }

  readyNote() {
    const segs = this.segs()
    const first = this.firstPart()
    const ready = segs.filter(s => s.state === 'ready')
    if (!ready.length || !first || first.state === 'ready') return null
    const nums = ready.map(s => segs.indexOf(s) + 1).join(', ')
    return h('p.small.muted', `${ready.length > 1 ? 'Parts' : 'Part'} ${nums} ${ready.length > 1 ? 'are' : 'is'} ready; the lesson starts as soon as part ${segs.indexOf(first) + 1} is. `,
      h('button.btn.sm', { onclick: () => { this.started = true; this.load(ready[0], 'segments', 0, true) } }, `Watch part ${segs.indexOf(ready[0]) + 1} now`))
  }

  firstPart() { return this.segs().find(s => s.state !== 'failed') }

  showStart() {
    if (this.overlay.dataset.kind === 'start' && !this.overlay.classList.contains('hidden')) return
    this.showOverlay(bigPlay(() => this.startLesson()),
      h('h2', this.lesson.title || ''), h('p.muted', (this.lesson.plan || {}).hook || ''))
    this.overlay.dataset.kind = 'start'
  }

  showWaiting(s) {
    this.showOverlay(h('span.spinner.big'),
      h('h2', `Making the next part: ${s.title}`), h('div.making', bar(partDone(s)), h('div.small.muted', s.stage || 'Waiting in line…'), h('div.small.muted', this.progressText())),
      h('p.muted.small', 'It plays automatically when ready. Meanwhile you can ask about what you just saw.'))
  }

  // ------------------------------------------------------------ playback
  get media() { return this.cur && this.cur.engine === 'canvas' ? this.audio : this.video }

  startLesson() {
    this.started = true
    this.overlay.dataset.kind = ''
    const first = this.firstPart()
    const s = first && first.state === 'ready' ? first : this.segs().find(x => x.state === 'ready')
    if (s) this.load(s, 'segments', 0, true)
  }

  async load(clip, kind, t = 0, play = false) {
    const mine = ++this.loads  // another part was picked while this one was loading: the later one wins
    const old = () => this.dead || mine !== this.loads
    this.hideOverlay()
    this.waitingFor = null
    this.video.pause(); this.audio.pause()
    const engine = this.lesson.engine
    this.cur = { clip, kind, engine }
    this.loading = true
    // the question shows in full for a moment, then shrinks so it does not cover the drawing
    clearTimeout(this.badgeTimer)
    this.badge.classList.toggle('hidden', kind !== 'asides')
    this.badge.classList.remove('mini')
    this.badge.title = kind === 'asides' ? clip.question : ''
    this.badge.textContent = kind === 'asides' ? 'Your question: ' + clip.question.slice(0, 70) : ''
    if (kind === 'asides') this.badgeTimer = setTimeout(() => { this.badge.classList.add('mini'); this.badge.textContent = '?' }, 4000)
    try {
      if (engine === 'manim') {
        this.iframe.classList.add('hidden'); this.video.classList.remove('hidden')
        await this.setSource(this.video, this.url(kind, clip, 'clip.mp4'))
        if (old()) return
        this.video.currentTime = t
      } else {
        this.video.classList.add('hidden'); this.iframe.classList.remove('hidden')
        const key = `${kind}/${clip.id}@${clip.version}`
        if (!this.codeCache[key]) this.codeCache[key] = await (await this.file(kind, clip, 'code.js')).text()
        let frame = null
        if (kind === 'asides' && clip.has_frame) frame = await this.file(kind, clip, 'frame.png').then(r => r.blob()).then(dataURL).catch(() => null)  // drawn without it
        if (old()) return
        const spec = { lines: clip.lines, duration: clip.duration, style: (this.lesson.plan || {}).style || {} }
        const r = await this.bridge.load(this.codeCache[key], spec, frame, t)
        if (old()) return
        if (!r.ok) toast('Part of this picture could not be drawn. "Redo" in the outline makes it again.')
        await this.setSource(this.audio, this.url(kind, clip, 'audio.m4a'))
        if (old()) return
        this.audio.currentTime = t
        this.bridge.draw(t)
      }
    } catch (e) {
      if (!old()) { this.loading = false; this.showBroken(e.message) }
      return
    }
    this.loading = false
    this.media.playbackRate = this.rate
    if (play) this.play()
    this.onTime(); this.highlight(); this.syncButtons()
  }

  async file(kind, clip, name) {
    const r = await fetch(this.url(kind, clip, name)).catch(() => { throw new Error('The app is not answering') })
    if (!r.ok) throw new Error(`A file of this part is missing (${name}). "Redo" in the outline makes it again.`)
    return r
  }

  async setSource(media, src) {
    if (media.src.endsWith(src) && media.readyState && !media.error) return
    await new Promise((res, no) => {
      media.onloadedmetadata = res
      media.onerror = () => no(new Error('The recording of this part is missing or damaged. "Redo" in the outline makes it again.'))
      media.src = src
    })
    media.onerror = null
  }

  play() {
    if (!this.cur) return this.startLesson()
    if (this.pending && !this.pending.background) return
    this.waitingFor = null  // watching something now; at its end the lesson waits again if it has to
    this.hideOverlay()
    this.media.play().catch(e => {
      if (e.name === 'NotAllowedError') this.showOverlay(bigPlay(() => this.play()))  // the browser wants a click first
      else if (e.name !== 'AbortError' && !this.loading) this.showBroken(e.message)  // AbortError: paused or changed before it began
    })
  }
  pause() { this.media && this.media.pause() }
  toggle() { if (!this.cur) return this.startLesson(); this.media.paused ? this.play() : this.pause() }
  syncButtons() {
    const on = this.media && !this.media.paused
    this.playBtn.replaceChildren(icon(on ? 'pause' : 'play'))
    this.playBtn.title = on ? 'Pause (space)' : 'Play (space)'
    this.playBtn.setAttribute('aria-label', on ? 'Pause' : 'Play')
  }
  toggleCaptions() { this.captions = !this.captions; this.ccBtn.setAttribute('aria-pressed', String(this.captions)); this.onTime() }

  drawLoop() {
    const tick = () => {
      if (this.dead) return
      if (this.cur && this.cur.engine === 'canvas' && !this.audio.paused) this.bridge.draw(this.audio.currentTime)
      this.raf = requestAnimationFrame(tick)
    }
    this.raf = requestAnimationFrame(tick)
  }

  lineIdx(clip, t) { let k = 0; (clip.lines || []).forEach((ln, i) => { if (t >= ln.start - 0.05) k = i }); return k }

  onTime() {
    if (!this.cur) return
    const { clip, kind } = this.cur
    const t = this.media.currentTime || 0
    if (this.cur.engine === 'canvas' && this.audio.paused) this.bridge.draw(t)
    const lines = clip.lines || []
    const k = this.lineIdx(clip, t)
    const ln = lines[k]
    const show = this.captions && ln && t >= ln.start - 0.1 && t <= ln.end + 0.25
    this.caption.classList.toggle('hidden', !show)
    if (show) this.caption.textContent = ln.text
    if (kind === 'segments') {
      let before = 0, total = 0
      for (const s of this.segs()) {
        if (s.id === clip.id) before = total
        total += s.state === 'ready' ? s.duration : 0
        const blk = this.timeline.querySelector(`.blk[data-id="${s.id}"] .fill`)
        if (!blk) continue
        const idx = this.segs().indexOf(s), ci = this.segs().findIndex(x => x.id === clip.id)
        blk.style.width = idx < ci ? '100%' : idx > ci ? '0%' : `${Math.min(100, 100 * t / (s.duration || 1))}%`
      }
      this.timeLabel.textContent = `${fmtTime(before + t)} / ${fmtTime(total)}`
    } else {
      this.timeLabel.textContent = `answer ${fmtTime(t)} / ${fmtTime(clip.duration)}`
    }
    this.highlight()
  }

  here() {
    if (!this.cur) return null
    return { id: this.cur.clip.id, kind: this.cur.kind, t: this.media.currentTime || 0 }
  }

  onEnded() {
    if (!this.cur) return
    const { clip, kind } = this.cur
    if (kind === 'asides') {
      const back = this.stack.pop()
      if (back) {
        const [c, k] = this.find(back.id)
        if (c) {
          this.showGlass(h('h2', 'Back to the lesson'))
          const n = this.loads
          setTimeout(() => { if (!this.dead && n === this.loads) this.load(c, k, back.t, true) }, 700)
          return
        }
      }
      return
    }
    this.skipTo(clip, 1)
  }

  skipTo(clip, dir) {
    const segs = this.segs()
    const i = segs.findIndex(s => s.id === clip.id)
    const next = segs[i + dir]
    if (!next) {
      if (dir > 0) this.showOverlay(h('h2', 'That was the whole lesson'),
        h('p.muted', 'Ask about anything that is still fuzzy, replay a part from the outline, or export the video.'),
        h('div.row', h('button.btn', { onclick: () => { this.hideOverlay(); this.askInput.focus() } }, 'Ask a question'),
          h('button.btn.primary', { onclick: () => this.exportDialog() }, 'Export MP4')))
      return
    }
    if (next.state === 'ready') return this.load(next, 'segments', 0, true)
    this.pause()
    this.waitingFor = next.id
    this.update()
  }

  skip(dir) {
    if (!this.cur) return this.startLesson()
    if (this.cur.kind === 'asides') return this.onEnded()
    this.skipTo(this.cur.clip, dir)
  }

  seek(dt) { if (this.media && this.cur) this.media.currentTime = Math.max(0, Math.min(this.cur.clip.duration - 0.05, this.media.currentTime + dt)) }

  fullscreen() { document.fullscreenElement ? document.exitFullscreen() : this.stage.requestFullscreen?.().catch(() => toast('Full screen is not available here.')) }

  onKey(e) {
    if (e.ctrlKey || e.metaKey || e.altKey || e.target.closest?.('dialog')) return  // the browser's own shortcuts, or a dialog in front
    if (e.key === ' ' && e.target.matches('button:focus-visible, a:focus-visible, summary')) return  // reached with Tab: space presses it
    if (e.target.matches('input, textarea, select')) { if (e.key === 'Escape') e.target.blur(); return }
    if (e.key === ' ' || e.key === 'k') { e.preventDefault(); this.toggle() }
    else if (e.key === '/' || e.key === '?') { e.preventDefault(); this.askInput.focus() }
    else if (e.key === 'ArrowLeft') this.seek(-5)
    else if (e.key === 'ArrowRight') this.seek(5)
    else if (e.key === 'c') this.toggleCaptions()
    else if (e.key === 'f') this.fullscreen()
    else if (e.key === 'n') this.skip(1)
  }

  // ------------------------------------------------------------ asking
  async frameBlob(t) {
    try {
      if (this.cur.engine === 'manim') {
        const c = document.createElement('canvas'); c.width = 1920; c.height = 1080
        c.getContext('2d').drawImage(this.video, 0, 0, 1920, 1080)
        return await new Promise(res => c.toBlob(res, 'image/jpeg', 0.92))
      }
      return await dataURLtoBlob(await this.bridge.snapshot(t))
    } catch (e) { return null }
  }

  async ask() {
    const q = this.askInput.value.trim()
    if (!q) { this.askInput.focus(); return }
    if (!this.cur) return toast('Start the lesson first, then pause where you have a question.')
    this.pause()
    const { clip, kind } = this.cur
    const t = this.media.currentTime || 0
    this.askBtn.disabled = true
    try {
      const fd = new FormData()
      fd.append('clip', clip.id); fd.append('t', t); fd.append('question', q)
      const blob = await this.frameBlob(t)
      if (blob) fd.append('frame', blob, 'frame.jpg')
      const aside = await api(`/api/lessons/${this.id}/ask`, { method: 'POST', body: fd })
      this.askInput.value = ''
      this.pending = { id: aside.id, back: { id: clip.id, kind, t: aside.resume_t }, background: false }
      this.lesson.asides = [...this.asides(), aside]
      this.showThinking(aside)
      clearTimeout(this.timer); this.poll()
    } catch (e) { toast(e.message, 'error') } finally { this.askBtn.disabled = false }
  }

  showThinking(a) {
    this.showGlass(h('span.spinner.big'),
      h('h2', '“' + a.question.slice(0, 160) + '”'),
      h('p.muted', a.stage || 'Thinking…'),
      h('p.muted.small', 'Your teacher is drawing an answer on this exact picture. Usually 30 to 90 seconds.'),
      h('div.row', h('button.btn', { onclick: () => { this.pending.background = true; this.waitingFor ? this.update() : this.play() } }, 'Keep watching meanwhile')))
  }

  checkPending() {
    const p = this.pending
    const a = this.asides().find(x => x.id === p.id)
    if (!a) return
    if (a.state === 'ready') {
      this.pending = null
      if (p.background && this.media && !this.media.paused) {
        const note = h('div.toast', 'Your answer is ready.', h('button.btn.sm.primary', { onclick: () => { note.remove(); this.playAside(a, this.here()) } }, 'Play it'))
        document.getElementById('toasts').append(note); setTimeout(() => note.remove(), 20000)
      } else this.playAside(a, p.back)
    } else if (a.state === 'failed') {
      this.pending = null
      this.showOverlay(h('h2', 'Could not answer that one'), problem(a.error),
        h('div.row', h('button.btn.primary', { onclick: () => { this.retry(a.id); this.pending = { id: a.id, back: p.back, background: false }; this.showThinking(a) } }, 'Try again'),
          h('button.btn', { onclick: () => this.play() }, 'Continue the lesson')))
    } else if (!p.background) this.showThinking(a)
  }

  playAside(a, back) {
    if (back) this.stack.push(back)
    this.started = true
    this.load(a, 'asides', 0, true)
  }

  // ------------------------------------------------------------ voice input
  mic() {
    if (this.stopMic) return this.stopMic()
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition
    this.pause()
    if (SR) {
      const rec = new SR()
      rec.lang = SPEECH_LANG[(this.lesson.options || {}).language] || 'en-US'
      rec.interimResults = true
      let final = ''
      rec.onresult = e => {
        let txt = ''
        for (const r of e.results) { txt += r[0].transcript; if (r.isFinal) final = txt }
        this.askInput.value = txt
      }
      rec.onend = () => { this.micBtn.classList.remove('rec'); this.stopMic = null; if (final.trim() && !this.dead) this.ask() }
      rec.onerror = e => e.error !== 'aborted' && toast(e.error === 'not-allowed' ? 'Allow the microphone in your browser to ask by voice.' : 'The microphone did not hear anything. Try again or type the question.')
      try { rec.start() } catch (e) { return toast('The microphone could not start. Type the question instead.', 'error') }
      this.micBtn.classList.add('rec')
      this.stopMic = () => rec.stop()
      return
    }
    // Fallback: record and transcribe on the server (needs speech-to-text set up).
    if (!navigator.mediaDevices) return toast('This browser does not give access to the microphone. Type the question instead.', 'error')
    navigator.mediaDevices.getUserMedia({ audio: true }).then(stream => {
      if (this.dead) return stream.getTracks().forEach(t => t.stop())
      const mr = new MediaRecorder(stream); const chunks = []
      mr.ondataavailable = e => chunks.push(e.data)
      mr.onstop = async () => {
        stream.getTracks().forEach(t => t.stop()); this.micBtn.classList.remove('rec'); this.stopMic = null
        if (this.dead) return
        const fd = new FormData(); fd.append('file', new Blob(chunks, { type: mr.mimeType }), 'question.webm')
        try { const r = await api('/api/stt', { method: 'POST', body: fd }); this.askInput.value = r.text; if (r.text.trim()) this.ask() }
        catch (e) { toast(e.message, 'error') }
      }
      mr.start(); this.micBtn.classList.add('rec'); this.stopMic = () => mr.stop()
    }).catch(() => toast('Microphone not available.', 'error'))
  }

  // ------------------------------------------------------------ actions
  async refresh() { const L = await api(`/api/lessons/${this.id}`); if (this.dead) return; this.lesson = L; this.update() }
  async resume() { try { await api(`/api/lessons/${this.id}/resume`, { method: 'POST' }); await this.refresh(); clearTimeout(this.timer); this.poll() } catch (e) { toast(e.message, 'error') } }
  async retry(id, feedback = '', keepNarration = false) {
    try { await api(`/api/lessons/${this.id}/retry`, { method: 'POST', json: { clip: id, feedback, keep_narration: keepNarration } }); await this.refresh(); clearTimeout(this.timer); this.poll() }
    catch (e) { toast(e.message, 'error') }
  }
  redo(s) {
    if (s.state === 'failed') return this.retry(s.id)
    const fb = h('textarea', { rows: 3, placeholder: 'Optional: what should change? e.g. "slower, with a real-world example" or "the labels overlap"' })
    const keep = h('input', { type: 'checkbox' })
    const keepRow = this.lesson.engine === 'manim' ? h('label.check.mt-3', keep, h('span', 'Keep the narration and redo only the animation')) : null
    const box = dialog(`Redo “${s.title}”`, fb, keepRow, h('div.row.end',
      h('button.btn', { onclick: () => box.close() }, 'Cancel'),
      h('button.btn.primary', { onclick: () => { box.close(); this.retry(s.id, fb.value, keep.checked) } }, 'Redo this part')))
    fb.focus()
  }

  exportDialog() {
    const asides = h('input', { type: 'checkbox', checked: true })
    const high = h('input', { type: 'checkbox', checked: true })
    const res = h('select', h('option', { value: '1080p' }, '1080p'), h('option', { value: '720p' }, '720p'))
    const status = h('div', { role: 'status' })
    const start = h('button.btn.primary', 'Export')
    const box = dialog('Export the lesson as a video',
      h('label.check', asides, h('span', 'Include my questions and their answers, at the moments I asked them')),
      h('label.check', high, h('span', 'Re-render in high quality (slower)')),
      h('label.field.mt-4', h('span', 'Resolution'), res), status,
      h('div.row.end', h('button.btn', { onclick: () => box.close() }, 'Close'), start))
    let shown = ''
    const show = ex => {
      if (!ex || JSON.stringify(ex) === shown) return
      shown = JSON.stringify(ex)
      status.innerHTML = ''
      if (ex.state === 'running') status.append(h('p.small.muted.mb-2', ex.stage || 'Working…'), bar(ex.progress || 0))
      if (ex.state === 'ready') status.append(h('p', 'Done. ', h('a', { href: `/files/${this.id}/${ex.file}`, download: '' }, 'Download MP4'), ' or ',
        h('a', { href: `/files/${this.id}/${ex.captions}`, download: '' }, 'the captions (.srt)')))
      if (ex.state === 'failed') status.append(problem(ex.error))
      start.disabled = ex.state === 'running'
    }
    show(this.lesson.export)
    const iv = setInterval(async () => {
      if (!box.isConnected || this.dead) return clearInterval(iv)
      try { await this.refresh(); show(this.lesson.export) } catch (e) { /* asked again in a moment; the bar at the top says if the app is away */ }
    }, 1500)
    start.onclick = async () => {
      start.disabled = true
      try { show(await api(`/api/lessons/${this.id}/export`, { method: 'POST', json: { include_asides: asides.checked, high: high.checked, resolution: res.value } })) }
      catch (e) { start.disabled = false; shown = ''; status.replaceChildren(problem(e.message)) }
    }
  }
}
