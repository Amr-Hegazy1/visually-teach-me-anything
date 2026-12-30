// Settings: AI connections, voice (incl. reference voices), rendering, defaults, system check.
import { api, h, refreshStatus, LANGUAGES } from './app.js'
import { action, ask, onActivity, playSound, problem, taskView, toast, watchActivity } from './feedback.js'
import { icon } from './icons.js'

const SECTIONS = [['ai', 'AI connection'], ['voice', 'Voice'], ['research', 'Web research'], ['render', 'Drawing'], ['defaults', 'Defaults'], ['system', 'System check']]
let cfg = null
let presets = []

// Takes over what the server saved without replacing the objects: the open form still writes into them.
const plain = x => x && typeof x === 'object' && !Array.isArray(x)
function absorb(into, from) {
  for (const k of Object.keys(into)) if (!(k in from)) delete into[k]
  for (const [k, v] of Object.entries(from)) plain(v) && plain(into[k]) ? absorb(into[k], v) : into[k] = v
}

async function save(msg = 'Saved') {
  absorb(cfg, await api('/api/config', { method: 'PUT', json: cfg }))
  await refreshStatus()
  toast(msg)
}

// A change to the connections that is saved at once. When that fails, everything is as it was before.
async function change(edit, msg) {
  const before = JSON.parse(JSON.stringify(cfg))
  try { edit(); await save(msg) } catch (e) { absorb(cfg, before); throw e }
}

const saveBtn = (msg, label = 'Save') => h('button.btn.primary', { onclick: action(() => save(msg)) }, label)

// Text that has to be JSON: says so under the box while it is not.
function jsonBox(attrs, value, onvalue) {
  const el = h('textarea.font-mono.text-sm', { spellcheck: false, ...attrs }, value)
  const note = h('div.small.text-bad', { role: 'status' })
  el.addEventListener('input', () => {
    let bad = ''
    try { onvalue(el.value) } catch (e) { bad = 'This is not valid JSON yet: ' + e.message }
    el.setAttribute('aria-invalid', String(!!bad)); note.textContent = bad
  })
  return [el, note]
}

const field = (label, input, hint) => h('label.field', h('span', label), input, hint ? h('div.muted.small', hint) : null)
const text = (obj, key, attrs = {}) => {
  const el = h('input', { type: 'text', value: obj[key] ?? '', ...attrs })
  el.addEventListener('input', () => { obj[key] = attrs.type === 'number' ? (el.value === '' ? '' : +el.value) : el.value })
  return el
}
const num = (obj, key, attrs = {}) => text(obj, key, { type: 'number', ...attrs })
// Space-separated words added to the end of a command, e.g. "--variant low" for a model that thinks too long.
const extraArgs = (entry) => {
  const el = h('input', { type: 'text', value: (entry.extra_args || []).join(' '), placeholder: 'e.g. --variant low' })
  el.addEventListener('input', () => { entry.extra_args = el.value.split(/\s+/).filter(Boolean) })
  return el
}
const select = (obj, key, options, onchange) => {
  const el = h('select', options.map(([v, l]) => h('option', { value: v, selected: String(obj[key]) === String(v) }, l)))
  el.addEventListener('change', () => { obj[key] = el.value; onchange && onchange(el.value) })
  return el
}
const checkbox = (obj, key, label) => {
  const el = h('input', { type: 'checkbox', checked: !!obj[key], 'data-key': key })
  el.addEventListener('change', () => { obj[key] = el.checked })
  return h('label.check', el, h('span', label))
}

const advanced = (...kids) => h('details.advanced', h('summary', 'Advanced'), h('div', kids))

// '#/settings/ai/new/gemini' opens the form for a new Gemini connection, '#/settings/ai/edit/<name>' an existing one
export async function renderSettings(v, path) {
  const [section, action, arg] = (path || 'ai').split('/').map(decodeURIComponent)
  ;[cfg, presets] = await Promise.all([api('/api/config'), api('/api/presets')])
  const nav = h('nav', { 'aria-label': 'Settings' }, SECTIONS.map(([k, l]) => h('a', { href: '#/settings/' + k, 'aria-current': k === section ? 'page' : null }, l)))
  const body = h('div')
  v.append(h('div.settings', nav, body))
  const fn = { ai: aiSection, voice: voiceSection, research: researchSection, render: renderSection, defaults: defaultsSection, system: systemSection }[section] || aiSection
  if (section === 'ai' && action === 'new') editConnection(body, null, arg)
  else if (section === 'ai' && action === 'edit' && cfg.providers[arg]) editConnection(body, arg)
  else await show(body, fn)
}

// Draws one section. When it cannot load, only its own space says so and the rest of Settings keeps working.
async function show(body, fn) {
  body.replaceChildren()
  try { await fn(body) } catch (e) { body.replaceChildren(h('div.notice.page-error', problem(e.message, h('button.btn.sm', { onclick: () => show(body, fn) }, 'Try again')))) }
}

// ------------------------------------------------------------------ AI connections
function presetById(id) { return presets.find(p => p.id === id) || {} }

async function aiSection(root, saved) {
  root.innerHTML = ''
  if (saved) root.append(h('div.next', h('div', h('b', 'Saved. '), h('span.muted', 'You are ready to make a lesson.')), h('a.btn.primary', { href: '#/' }, 'Make a lesson')))
  const list = h('div.conn-list')
  const names = Object.keys(cfg.providers || {})
  for (const name of names) {
    const e = cfg.providers[name]
    const p = presetById(e.preset)
    const on = cfg.active_provider === name
    list.append(h('div.conn-item',
      h('input', { type: 'radio', name: 'active', checked: on, title: 'Use this connection', 'aria-label': `Use ${name}`, onchange: action(async () => {
        try { await change(() => { cfg.active_provider = name }, `Now using ${name}`) } finally { aiSection(root) }
      }) }),
      h('div.grow', h('b', name), h('div.small.muted', `${p.label || e.preset}${e.model ? ' · ' + e.model : ''}`,
        p.type === 'cli' ? (p.found ? '' : ' · needs setting up') : '')),
      h('button.btn.sm', { onclick: () => editConnection(root, name) }, p.type === 'cli' && !p.found ? 'Set up' : 'Edit'),
      h('button.btn.sm.ghost.icon.danger', { title: 'Remove', 'aria-label': `Remove ${name}`, onclick: action(async () => {
        if (!await ask('Remove this connection?', `"${name}" and its settings are removed from this app.`, 'Remove')) return
        await change(() => {
          delete cfg.providers[name]
          if (cfg.active_provider === name) cfg.active_provider = Object.keys(cfg.providers)[0] || ''
          for (const r of Object.keys(cfg.roles || {})) if (cfg.roles[r] === name) cfg.roles[r] = ''
          cfg.fallbacks = (cfg.fallbacks || []).filter(n => n !== name)
        }, 'Removed')
        aiSection(root)
      }) }, icon('trash'))))
  }
  const roleSel = role => select(cfg.roles, role, [['', 'Same as the active connection'], ...names.map(n => [n, n])])
  const backupBox = n => {
    const box = h('input', { type: 'checkbox', checked: (cfg.fallbacks || []).includes(n) })
    box.onchange = () => {
      const on = new Set((cfg.fallbacks || []).filter(x => x !== n))
      if (box.checked) on.add(n)
      cfg.fallbacks = names.filter(x => on.has(x))
    }
    return h('label.check', box, h('span', n))
  }
  root.append(
    h('section', h('h2', 'AI connection'),
      h('p.muted', 'This is the AI that writes your lessons. Use a subscription you already pay for, an API key, or a model on your own computer.'),
      list, h('button.btn.primary', { onclick: () => editConnection(root, null) }, names.length ? 'Add another AI' : 'Connect an AI')),
    !names.length ? '' : advanced(h('h3', 'Use different models for different jobs'),
      h('p.muted.small', 'For example a strong model for writing animation code and a fast one for answering questions.'),
      h('div.grid2', field('Plan the lesson', roleSel('plan')), field('Write narration + animation', roleSel('write')),
        field('Answer questions', roleSel('ask')), field('Fix code that failed', roleSel('fix'))),
      names.length > 1 ? h('div.mb-5',
        h('div.small.muted', 'Backups: when a request fails on its connection (too slow, empty answer, rate limited), try these next, in this order'),
        h('div.row.mt-1', names.map(n => backupBox(n)))) : null,
      saveBtn()))
}

const modelLists = new Map()  // what each connection offered, so reopening it does not ask again
const OTHER = '\u0000other'
const LEVELS = { '': 'Automatic (the model decides)', off: 'Off (fastest)', on: 'On', minimal: 'Minimal', low: 'Low (faster)', medium: 'Medium',
  high: 'High (better, slower)', xhigh: 'Extra high', max: 'Maximum (slowest)' }

let mustPick = false  // a model still has to be picked

// Two dropdowns: the models a connection offers, with "Other" to type a name, and how long the chosen one thinks.
function modelPicker(entry, p, connName, onpick) {
  const typed = h('input', { type: 'text', placeholder: 'model name', 'aria-label': 'Model name', class: 'mt-2' })
  typed.addEventListener('input', () => { entry.model = typed.value.trim() })
  typed.addEventListener('change', () => { drawThinking(); onpick && onpick() })
  const thinking = h('div')
  let models = []

  function drawThinking() {
    const m = models.find(x => x.id === (entry.model || p.model))
    let levels = m && m.efforts
    if (!levels) {
      const listed = [...new Set(models.flatMap(x => x.efforts || []))]
      levels = models.length && models.every(x => x.efforts && !x.efforts.length) ? []
        : p.type === 'cli' ? ['low', 'medium', 'high'].filter(x => !listed.length || listed.includes(x)) : ['off', 'low', 'medium', 'high']
    }
    if (p.type === 'cli' && !JSON.stringify(entry.command || p.command || '').includes('{reasoning}')) levels = []
    const saved = entry.reasoning
    if (saved && !levels.includes(saved)) {
      if (m && m.efforts) entry.reasoning = ''  // the newly chosen model does not have that level
      else levels = [...levels, saved]
    }
    const sel = select(entry, 'reasoning', [['', LEVELS['']], ...levels.map(l => [l, LEVELS[l] || l[0].toUpperCase() + l.slice(1)])])
    sel.value = entry.reasoning || ''
    sel.setAttribute('aria-label', 'Thinking')
    sel.disabled = !levels.length
    thinking.replaceChildren(field('Thinking', sel, levels.length ? 'How long it reasons before it answers. Higher makes better lessons but takes longer and uses more of your plan.'
      : m || p.type === 'cli' ? 'This one decides by itself; it cannot be set.' : null))
  }

  // Azure is asked for a deployment, and a custom command is unknown to us: neither has a list.
  if (p.type === 'azure' || (p.type === 'cli' && !p.models_via)) {
    typed.value = entry.model || ''; typed.classList.remove('mt-2')
    typed.placeholder = p.type === 'azure' ? 'only needed when no deployment name is set' : 'fills {model} in the command'
    drawThinking()
    return { el: h('div.grid2', field('Model (optional)', typed), thinking), load() {} }
  }
  const sel = h('select', { 'aria-label': 'Model' })
  const status = h('div.muted.small', { role: 'status' })
  const refresh = h('button.btn.icon', { type: 'button', title: 'Look for new models', 'aria-label': 'Look for new models', onclick: () => load(true) }, icon('redo'))
  let other = false
  let asked = 0
  const option = m => h('option', { value: m.id, title: m.id }, m.label)

  const fill = () => {
    const known = models.find(m => m.id === p.model)
    // Models get retired: a built-in default that is no longer offered is not used without a word.
    mustPick = !entry.model && p.type !== 'cli' && models.length > 0 && !known
    const empty = p.type === 'cli' ? 'Automatic (the tool\'s own choice)' : p.model && !mustPick ? `${known ? known.label : p.model} (default)` : 'Choose a model…'
    const kids = [h('option', { value: '' }, empty)]
    if (entry.model && !models.some(m => m.id === entry.model)) kids.push(option({ id: entry.model, label: entry.model }))
    const makers = new Set(models.map(m => m.id.split('/')[0]))
    if (models.length > 30 && makers.size > 1 && models.every(m => m.id.includes('/'))) {  // OpenRouter: hundreds, by maker
      for (const k of [...makers].sort()) kids.push(h('optgroup', { label: k }, models.filter(m => m.id.split('/')[0] === k).map(option)))
    } else kids.push(...models.map(option))
    kids.push(h('option', { value: OTHER }, 'Other (type a name)…'))
    sel.replaceChildren(...kids)
    sel.disabled = false
    sel.value = other ? OTHER : entry.model || ''
    typed.style.display = other ? '' : 'none'
    drawThinking()
  }
  sel.addEventListener('change', () => {
    other = sel.value === OTHER
    typed.style.display = other ? '' : 'none'
    if (other) { typed.value = entry.model || ''; typed.focus(); typed.select(); return }
    entry.model = sel.value
    if (entry.model) mustPick = false
    drawThinking()
    onpick && onpick()
  })

  async function load(again = false) {
    const key = JSON.stringify([entry.preset, connName(), entry.base_url, entry.api_key, entry.api_key_env, entry.command])
    const mine = ++asked
    let r = again ? null : modelLists.get(key)
    if (!r) {
      sel.replaceChildren(h('option', 'Loading models…'))
      sel.disabled = refresh.disabled = true
      typed.style.display = 'none'
      thinking.replaceChildren()
      status.replaceChildren(h('span.spinner'), p.type === 'cli' ? ' Usually a few seconds' : ' Loading…')
      try { r = await api('/api/providers/models', { method: 'POST', json: { name: connName() || 'new', entry } }) } catch (e) { r = { models: [], error: e.message } }
      if (!r.error) modelLists.set(key, r)
      if (mine !== asked) return  // the server or key changed meanwhile
      refresh.disabled = false
    }
    models = r.models
    fill()
    const needsKey = r.error && p.api_key_env && !entry.api_key
    status.replaceChildren(needsKey ? (models.length ? 'Paste your API key to see exactly what your account can use.' : 'Paste your API key to see the models.')
      : r.error ? problem(r.error, h('button.btn.sm', { onclick: () => load(true) }, 'Try again'))
        : models.length ? `${models.length} models${r.note ? '. ' + r.note : p.catalog_first ? '. Your plan may not include all of them.' : ''}`
          : 'No models found. Choose Other to type a name.')
  }
  if (p.type === 'cli' && !p.found) { fill(); status.textContent = 'The models show once it is installed.' } else load()
  return { el: h('div.grid2', h('div.field', h('span', 'Model'), h('div.row', h('div.grow', sel), refresh), typed, status), thinking), load }
}

// Whether the program behind a subscription is here, up to date and signed in, with a button for each step.
function toolCard(p, onchange) {
  const id = 'tool:' + p.id
  const what = (p.label.match(/\(([^)]*?)( CLI)?\)/) || [0, p.label])[1].split(' (')[0]
  const name = p.id === 'opencode' ? 'OpenCode' : what
  const box = h('div.status-card', { 'data-task': id }, h('span.spinner'), ' Checking…')
  let shown = ''
  const install = label => {
    const b = h('button.btn.sm' + (label === 'Install' ? '.primary' : ''), { onclick: async () => {
      b.disabled = true
      try { await api(`/api/tools/${p.id}/install`, { method: 'POST' }) } catch (e) { toast(e.message, 'error'); b.disabled = false }
      watchActivity()
    } }, label)
    return b
  }
  const check = async () => {
    try {
      const s = await api('/api/tools/' + p.id)
      if (shown === 'running') return
      const note = h('div.small.muted')
      const signIn = h('button.btn.sm', { onclick: async () => {
        try {
          const r = await api(`/api/tools/${p.id}/login`, { method: 'POST' })
          note.textContent = r.opened ? 'A sign-in window opened. Follow the steps there, then come back and press "Check it works".' : `Open a terminal and type: ${r.command}`
        } catch (e) { toast(e.message, 'error') }
      } }, 'Sign in')
      box.replaceChildren(...(!s.found ? [h('div', h('b', `${name} is not on this computer yet`)), h('div.muted', 'It is the free official program that connects to your subscription.'),
        h('div.row', s.can_install ? install('Install') : problem('Node.js is needed first.'))]
        : [h('div', h('b', `${name} is installed`), s.update ? h('span.muted', ` · an update is available (${s.version} → ${s.latest})`) : null),
          h('div.row', s.update ? install('Update') : null, signIn), note]))
      if (s.found !== !!p.found) { p.found = s.found; onchange() }
    } catch (e) { box.replaceChildren(problem(e.message, h('button.btn.sm', { onclick: check }, 'Try again'))) }
  }
  check()
  onActivity(box, tasks => {
    const t = tasks.find(x => x.id === id)
    const now = t ? t.state : ''
    if (now === 'running') { shown = now; box.replaceChildren(taskView(t)) }
    else if (now !== shown) {
      const was = shown
      shown = now
      if (now === 'failed') box.replaceChildren(taskView(t), h('div.row', h('button.btn.sm', { onclick: check }, 'Back')))
      else if (was) { modelLists.clear(); check() }
    }
  })
  return box
}

const GROUPS = { 'Subscription (signed-in CLI)': 'A subscription you already have', 'API key': 'With an API key', Local: 'On your own computer', Testing: 'Just trying it out' }

function editConnection(root, name, wanted) {
  const isNew = !name
  const entry = isNew ? { preset: presets.some(p => p.id === wanted) ? wanted : 'codex', model: '' } : JSON.parse(JSON.stringify(cfg.providers[name]))
  const free = id => { let n = id, i = 2; while (cfg.providers[n]) n = `${id}-${i++}`; return n }
  let connName = name || free(entry.preset)
  let named = !isNew
  root.innerHTML = ''
  const nameInput = h('input', { type: 'text', value: connName })
  nameInput.oninput = () => { connName = nameInput.value.trim(); named = true }
  const groups = {}
  presets.forEach(p => { (groups[p.group || 'Other'] = groups[p.group || 'Other'] || []).push(p) })
  const presetSel = h('select', Object.entries(groups).map(([g, ps]) => h('optgroup', { label: GROUPS[g] || g },
    ps.map(p => h('option', { value: p.id, selected: p.id === entry.preset }, p.label)))))
  const dyn = h('div')
  const result = h('div')

  const draw = () => {
    const p = presetById(entry.preset)
    mustPick = false
    dyn.innerHTML = ''; result.innerHTML = ''
    if (p.notes) dyn.append(h('p.muted.small', p.notes))
    const extra = [field('Name of this connection', nameInput)]
    if (p.type === 'cli') {
      const slot = h('div')
      const drawPicker = () => slot.replaceChildren(modelPicker(entry, p, () => connName).el)
      if (entry.preset !== 'custom-cli') dyn.append(toolCard(p, drawPicker))
      drawPicker()
      dyn.append(slot)
      if (entry.preset === 'custom-cli' || entry.command) {
        const cmd = jsonBox({ rows: 3 }, JSON.stringify(entry.command || p.command || []), v => { entry.command = JSON.parse(v) })
        dyn.append(field('Command (JSON list; placeholders {model} {reasoning} {prompt_file} {output_file} {workdir} {image})', cmd),
          h('div.grid2', field('Prompt goes to', select(entry, 'stdin', [['true', 'stdin'], ['false', '{prompt_file} only']], v => { entry.stdin = v === 'true' })),
            field('Answer comes from', select(entry, 'output', [['stdout', 'stdout'], ['file', '{output_file}'], ['opencode-json', 'OpenCode JSON events']]))))
        if (entry.stdin === undefined) entry.stdin = p.stdin ?? true
        if (!entry.output) entry.output = p.output || 'stdout'
      }
    } else if (['openai', 'azure', 'anthropic'].includes(p.type)) {
      if (entry.base_url === undefined) entry.base_url = p.base_url || ''
      const picker = modelPicker(entry, p, () => connName, async () => {  // OpenRouter and Ollama say whether a model reads images
        const picked = entry.model
        if (!picked) return
        const r = await api('/api/providers/vision', { method: 'POST', json: { name: connName || 'new', entry } }).catch(() => ({}))
        if (entry.model !== picked) return  // another one was picked meanwhile
        if (r.vision === true || r.vision === false) {
          entry.vision = r.vision
          const box = dyn.querySelector('input[data-key=vision]')
          if (box) box.checked = r.vision
        }
      })
      const reloads = el => { el.addEventListener('change', () => picker.load()); return el }  // another server or key, other models
      const address = field('Server address', reloads(text(entry, 'base_url')))
      const key = field('API key', reloads(text(entry, 'api_key', { type: 'password', placeholder: p.api_key_env ? 'Paste your key' : 'Not needed for most local servers', autocomplete: 'off' })),
        p.api_key_env ? 'Stored only on this computer.' : null)
      if (p.group === 'API key' && p.type !== 'azure') extra.push(address); else dyn.append(address)
      if (p.api_key_env) dyn.append(key); else extra.push(key)
      if (p.type === 'azure') dyn.append(h('div.grid2', field('Deployment name', text(entry, 'deployment')), field('API version', text(entry, 'api_version', { placeholder: p.api_version }))))
      dyn.append(picker.el)
      extra.push(field('Read the key from this environment variable instead', reloads(text(entry, 'api_key_env', { placeholder: p.api_key_env || '' }))))
    }
    if (p.type !== 'mock') {
      if (entry.vision === undefined) entry.vision = !!p.vision
      extra.push(checkbox(entry, 'vision', 'The model can see images (used to look at the paused picture and at slides)'),
        h('div.grid3.mt-4', field('Requests at the same time', num(entry, 'concurrency', { placeholder: p.concurrency || 2 })),
          field('Give up after (seconds)', num(entry, 'timeout', { placeholder: p.timeout || 600 })),
          field('Longest answer (tokens)', num(entry, 'max_tokens', { placeholder: p.max_tokens || 'default' }))))
      if (p.type === 'cli') extra.push(field('Extra arguments for the command', extraArgs(entry)))
    }
    dyn.append(advanced(extra))
  }
  presetSel.onchange = () => {
    for (const k of Object.keys(entry)) delete entry[k]
    entry.preset = presetSel.value; entry.model = ''
    if (!named) { connName = free(entry.preset); nameInput.value = connName }
    draw()
  }
  draw()

  const clean = () => { const out = {}; for (const [k, v] of Object.entries(entry)) if (v !== '' && v !== undefined && v !== null) out[k] = v; out.preset = entry.preset; return out }
  const test = h('button.btn', { onclick: async () => {
    const t0 = Date.now()
    const clock = h('span')
    const iv = setInterval(() => { clock.textContent = ` ${Math.round((Date.now() - t0) / 1000)}s` }, 1000)
    result.replaceChildren(h('p.muted', h('span.spinner'), ' Asking it to say hello… this can take up to a minute.', clock))
    test.disabled = true
    try {
      const r = await api('/api/providers/test', { method: 'POST', json: { name: name || connName || 'new', entry: clean() } })
      result.replaceChildren(r.ok ? h('div.status-card', h('b', 'It works'), h('span.muted', ` · answered in ${Math.round(r.seconds)} seconds`))
        : h('div.notice', problem(r.error)))
    } catch (e) { result.replaceChildren(h('div.notice', problem(e.message))) } finally { clearInterval(iv); test.disabled = false }
  } }, 'Check it works')
  const keep = h('button.btn.primary', { onclick: action(async () => {
    if (!connName) return toast('Give the connection a name (under Advanced).', 'error')
    if (mustPick && !entry.model) return toast('Choose a model first.', 'error')
    if (dyn.querySelector('[aria-invalid=true]')) return toast('The command is not valid JSON.', 'error')
    if (connName !== name && cfg.providers[connName]) return toast('Another connection already has that name.', 'error')
    await change(() => {
      if (!isNew && connName !== name) {
        delete cfg.providers[name]
        if (cfg.active_provider === name) cfg.active_provider = connName
        for (const r of Object.keys(cfg.roles || {})) if (cfg.roles[r] === name) cfg.roles[r] = connName
        cfg.fallbacks = (cfg.fallbacks || []).map(n => n === name ? connName : n)
      }
      cfg.providers[connName] = clean()
      if (isNew || !cfg.providers[cfg.active_provider]) cfg.active_provider = connName
    }, 'Saved')
    aiSection(root, true)
  }) }, isNew ? 'Save and use' : 'Save')
  root.append(h('section', h('h2', isNew ? 'Connect an AI' : `Change "${name}"`),
    field('Which AI?', presetSel), dyn,
    h('div.row.mb-5', keep, test, h('button.btn.ghost', { onclick: () => aiSection(root) }, 'Cancel')), result))
}

// ------------------------------------------------------------------ voice
const BACKENDS = [
  ['Ready to use', [['edge', 'Edge: natural voices, free, needs internet (recommended)'], ['system', 'Your computer\'s own voice: basic, works offline']]],
  ['Runs on your computer (one-time download)', [['chatterbox', 'Chatterbox: can imitate a voice you record'], ['kokoro', 'Kokoro: small and fast'],
    ['f5', 'F5: can imitate a voice you record'], ['qwen3', 'Qwen3: can imitate a voice you record']]],
  ['Online, with an API key', [['elevenlabs', 'ElevenLabs: can imitate a voice you record'], ['openai', 'OpenAI, or a compatible service']]],
  ['For experts', [['command', 'Your own command'], ['silent', 'No voice (for testing)']]]]
const CLONES = new Set(['chatterbox', 'f5', 'qwen3', 'elevenlabs', 'command'])
const LOCAL = new Set(['chatterbox', 'f5', 'qwen3', 'kokoro'])

async function voiceSection(root) {
  root.innerHTML = ''
  const t = cfg.tts
  const { voices, read_aloud, max_seconds } = await api('/api/voices')
  const extra = h('div')
  const tuning = (...kids) => extra.append(advanced(...kids))
  const drawExtra = () => {
    extra.innerHTML = ''
    const b = t.backend
    if (b === 'edge') extra.append(h('div.grid2', field('Voice name (optional)', text(t, 'voice', { placeholder: 'e.g. en-GB-RyanNeural; empty = per language' })),
      field('Speed', text(t, 'rate', { placeholder: '+0%' }))))
    if (b === 'openai') { t.openai = t.openai || {}; extra.append(h('div.grid2', field('Server address', text(t.openai, 'base_url')),
      field('API key', text(t.openai, 'api_key', { type: 'password', placeholder: 'or OPENAI_API_KEY in .env' })),
      field('Model', text(t.openai, 'model')), field('Voice', text(t.openai, 'voice'))), field('Speaking style', text(t.openai, 'instructions'))) }
    if (b === 'elevenlabs') { t.elevenlabs = t.elevenlabs || {}; extra.append(h('div.grid2', field('API key', text(t.elevenlabs, 'api_key', { type: 'password', placeholder: 'or ELEVENLABS_API_KEY in .env' })),
      field('Model', text(t.elevenlabs, 'model')), field('Voice id (leave empty to clone the reference voice)', text(t.elevenlabs, 'voice_id')))) }
    if (LOCAL.has(b)) extra.append(engineCard(b))
    if (b === 'chatterbox') { t.chatterbox = t.chatterbox || {}; tuning(h('div.grid3', field('Runs on', select(t.chatterbox, 'device', [['auto', 'Automatic'], ['cuda', 'NVIDIA GPU'], ['mps', 'Apple GPU'], ['cpu', 'CPU']])),
      field('Expressiveness (0.25–1)', num(t.chatterbox, 'exaggeration', { step: 0.05 })), field('Pacing (0–1)', num(t.chatterbox, 'cfg_weight', { step: 0.05 }))),
      checkbox(t.chatterbox, 'multilingual', 'Use the voice for 23 languages (chosen automatically for lessons that are not in English; a separate download)')) }
    if (b === 'kokoro') { t.kokoro = t.kokoro || {}; tuning(h('div.grid3', field('Voice', text(t.kokoro, 'voice')), field('Language code', text(t.kokoro, 'lang_code')), field('Speed', num(t.kokoro, 'speed', { step: 0.05 })))) }
    if (b === 'qwen3') { t.qwen3 = t.qwen3 || {}; tuning(field('Model', text(t.qwen3, 'model'))) }
    if (b === 'command') { t.command = t.command || {}; extra.append(field('Command template', text(t.command, 'template', { placeholder: 'piper -m en_US-lessac-medium.onnx -f {out}' }),
      'Placeholders: {out} output wav, {text}, {ref} reference wav, {ref_text}. Text is also sent on stdin.')) }
    if (CLONES.has(b) && !t.reference) extra.append(h('div.hint', 'Pick or add a recording below, and lessons are narrated in that voice.'))
    if (!CLONES.has(b) && t.reference) extra.append(h('div.hint', 'This engine cannot imitate a recorded voice, so the one chosen below is not used. Chatterbox, F5, Qwen3 and ElevenLabs can.'))
  }
  const backendSel = h('select', BACKENDS.map(([g, os]) => h('optgroup', { label: g }, os.map(([id, l]) => h('option', { value: id, selected: t.backend === id }, l)))))
  backendSel.addEventListener('change', () => { t.backend = backendSel.value; drawExtra() })
  drawExtra()
  const previewText = h('input', { type: 'text', value: 'Hi! Let\'s figure this out together, one picture at a time.' })
  const preview = h('button.btn', { onclick: async () => {
    preview.disabled = true; preview.replaceChildren(h('span.spinner'), 'Speaking…')
    setTimeout(watchActivity, 800)  // a voice that has to load first shows how far it is
    try {
      const r = await api('/api/tts/preview', { method: 'POST', json: { text: previewText.value, tts: t } })
      await playSound(await r.blob())
    } catch (e) { toast(e.message, 'error', 12000) } finally { preview.disabled = false; preview.replaceChildren(icon('play', 13), 'Listen') }
  } }, icon('play', 13), 'Listen')

  // Reference voices
  const vlist = h('div')
  const drawVoices = () => {
    vlist.innerHTML = ''
    vlist.append(h('label.voice-item', h('input', { type: 'radio', name: 'ref', checked: !t.reference, onchange: () => { t.reference = ''; drawExtra() } }),
      h('div.grow', 'Do not imitate a voice')))
    for (const vc of voices) {
      vlist.append(h('div.voice-item',
        h('input', { type: 'radio', 'aria-label': `Imitate ${vc.name}`, name: 'ref', checked: t.reference === vc.id, onchange: () => { t.reference = vc.id; drawExtra() } }),
        h('div.grow', h('b', vc.name), h('div.small.muted', `${vc.duration}s` + (vc.transcript ? ` · “${vc.transcript.slice(0, 80)}…”` : ''))),
        h('button.btn.sm.ghost.icon', { title: 'Listen', 'aria-label': `Listen to ${vc.name}`, onclick: () => playSound(`/api/voices/${vc.id}/audio`) }, icon('play', 14)),
        h('button.btn.sm.ghost.icon.danger', { title: 'Delete', 'aria-label': `Delete ${vc.name}`, onclick: action(async () => {
          if (!await ask('Delete this voice?', `The recording "${vc.name}" is removed for good.`, 'Delete')) return
          await api(`/api/voices/${vc.id}`, { method: 'DELETE' })
          cfg = await api('/api/config')
          show(root, voiceSection)
        }) }, icon('trash'))))
    }
  }
  drawVoices()

  root.append(
    h('section', h('h2', 'Narrator voice'), field('Voice engine', backendSel), extra,
      h('div.row', h('div.grow.basis-60', previewText), preview, saveBtn('Voice settings saved'))),
    h('section', h('h2', 'Imitate a voice'),
      h('p.muted.small', `Record or upload 10 to ${max_seconds} seconds of clear speech. Lessons are then narrated in that voice (with Chatterbox, F5, Qwen3 or ElevenLabs).`),
      h('div.border-t.border-line.mb-5', vlist), saveBtn('Voice settings saved', 'Save selection')),
    addVoiceForm(read_aloud, () => show(root, voiceSection)))
}

// What a voice that runs on this computer still needs, one button for all of it, and how far that is.
function engineCard(backend) {
  const id = 'voice:' + backend
  const box = h('div.status-card', { 'data-task': id }, h('span.spinner'), ' Checking…')
  let shown = ''
  const check = async () => {
    try {
      const s = await api(`/api/voice-status/${backend}?language=${encodeURIComponent(cfg.defaults.language || 'English')}`)
      if (shown === 'running') return
      const ready = s.installed && s.downloaded
      const start = h('button.btn.primary', { onclick: async () => {
        start.disabled = true
        try { await save('Setting up the voice'); await api('/api/setup/' + backend, { method: 'POST' }) } catch (e) { toast(e.message, 'error'); start.disabled = false }
        watchActivity()
      } }, s.installed ? 'Finish the download' : 'Set up this voice')
      const need = s.installed ? 'The engine is installed. The voice itself still has to be downloaded, once' : 'It has to be downloaded once'
      box.replaceChildren(...(ready ? [h('b', 'Ready on this computer')]
        : [h('div', h('b', 'Not set up yet')), h('div.muted', `${need}${s.size ? ` (${(s.size / 1e9).toFixed(1)} GB${s.installed ? '' : ', plus the engine: a few GB'})` : ''}. You can keep using the app meanwhile.`),
          h('div.row', start)]))
    } catch (e) { box.replaceChildren(problem(e.message, h('button.btn.sm', { onclick: check }, 'Try again'))) }
  }
  check()
  onActivity(box, tasks => {
    const t = tasks.find(x => x.id === id)
    const now = t ? t.state : ''
    if (now === 'running') { shown = now; box.replaceChildren(taskView(t)) }
    else if (now !== shown) {
      const was = shown
      shown = now
      if (now === 'failed') box.replaceChildren(taskView(t), h('div.row', h('button.btn.sm', { onclick: check }, 'Try again')))
      else if (was) check()
    }
  })
  return box
}

function addVoiceForm(readAloud, done) {
  const name = h('input', { type: 'text', placeholder: 'e.g. My voice' })
  const transcript = h('textarea', { rows: 2, placeholder: 'Exactly what is said in the recording (optional; filled in automatically if speech-to-text is set up)' })
  const file = h('input', { type: 'file', accept: 'audio/*,video/*' })
  const consent = h('input', { type: 'checkbox' })
  let recorded = null
  const recBtn = h('button.btn', icon('mic'), 'Record')
  const recState = h('span.small.muted')
  let mr = null
  recBtn.onclick = async () => {
    if (mr) { mr.stop(); return }
    if (!navigator.mediaDevices) return toast('This browser does not give access to the microphone. Upload a recording instead.', 'error')
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: true, noiseSuppression: true } })
      const chunks = []; mr = new MediaRecorder(stream)
      const t0 = Date.now()
      const iv = setInterval(() => {
        if (!recBtn.isConnected) return mr && mr.stop()  // left the page: the microphone goes off
        recState.textContent = `Recording, ${Math.round((Date.now() - t0) / 1000)} s`
      }, 300)
      mr.ondataavailable = e => chunks.push(e.data)
      mr.onstop = () => {
        clearInterval(iv); stream.getTracks().forEach(x => x.stop())
        recorded = new Blob(chunks, { type: mr.mimeType }); mr = null; recBtn.replaceChildren(icon('mic'), 'Record again')
        recState.replaceChildren(`${Math.round((Date.now() - t0) / 1000)} s recorded `, h('button.btn.sm.ghost.icon', { title: 'Listen', 'aria-label': 'Listen', onclick: () => playSound(recorded) }, icon('play', 14)))
        if (!transcript.value.trim()) transcript.value = readAloud
      }
      mr.start(); recBtn.replaceChildren(icon('stop', 13), 'Stop')
    } catch (e) { mr = null; toast(e.name === 'NotAllowedError' ? 'Allow the microphone in your browser to record a voice.' : 'The microphone is not available. Upload a recording instead.', 'error') }
  }
  const add = h('button.btn.primary', { onclick: async () => {
    if (!consent.checked) return toast('Please confirm you have the right to use this voice.', 'error')
    const blob = recorded || file.files[0]
    if (!blob) return toast('Record or choose an audio file first.', 'error')
    const fd = new FormData()
    fd.append('name', name.value || 'My voice'); fd.append('transcript', transcript.value); fd.append('consent', 'true')
    fd.append('file', blob, recorded ? 'recording.webm' : blob.name)
    add.disabled = true; add.replaceChildren(h('span.spinner'), 'Saving…')
    try {
      const meta = await api('/api/voices', { method: 'POST', body: fd })
      cfg.tts.reference = meta.id
      await save(`Added "${meta.name}" and selected it`)
      done()
    } catch (e) { toast(e.message, 'error', 10000); add.disabled = false; add.textContent = 'Add voice' }
  } }, 'Add voice')
  return h('section', h('h2', 'Add a voice'),
    h('p.muted', 'Read this aloud in a quiet room, at your normal teaching pace:'), h('div.readaloud', readAloud),
    h('div.row.my-6', recBtn, recState, h('span.muted.small', 'or upload one'), file),
    h('div.grid2', field('Name', name), field('Transcript', transcript)),
    h('label.check', consent, h('span', 'This is my own voice, or I have the speaker\'s explicit permission to clone it. I will not use it to impersonate anyone.')),
    h('div.mt-5', add))
}

// ------------------------------------------------------------------ rendering / defaults / system
async function renderSection(root) {
  const r = cfg.render
  root.append(h('section', h('h2', 'Drawing and checking'),
    h('div.grid2',
      field('Preview quality (Chalkboard)', select(r, 'manim_quality', [['l', 'Low 480p (fastest)'], ['m', 'Medium 720p'], ['h', 'High 1080p']])),
      field('Export quality (Chalkboard)', select(r, 'export_quality', [['m', '720p'], ['h', '1080p'], ['k', '4K']])),
      field('Parts made at the same time', num(r, 'parallel_segments', { min: 1, max: 8 }))),
    h('h3', 'Extra care (better lessons, more time)'),
    checkbox(r, 'clarity_check', 'Read each script as a beginner, and rewrite what would lose them'),
    checkbox(r, 'fact_check', 'Check every number, formula and claim'),
    checkbox(r, 'visual_review', 'Fix overlapping, cut-off or hidden text'),
    checkbox(r, 'adapt_plan', 'Let my questions reshape the parts that are not made yet'),
    advanced(h('div.grid2', field('How Chalkboard parts are animated', select(r, 'build', [['lines', 'One narration line at a time, checking the screen after each (best)'], ['whole', 'Whole part in one go (faster, more overlaps)']])),
      field('Extra tries for a line with layout problems', num(r, 'step_fixes', { min: 0, max: 5 })),
      field('Attempts to fix code that fails', num(r, 'max_repairs', { min: 0, max: 6 })),
      field('Render time limit per part (s)', num(r, 'timeout', { min: 60 })),
      field('Run generated Manim code', select(r, 'sandbox', [['local', 'Locally (checked against an allow-list)'], ['docker', 'Inside Docker without network']]))),
    h('div.mt-2', field('Chrome / Chromium / Edge executable for Storybook (optional)', text(cfg, 'chromium_path', { placeholder: 'auto-detect' })))),
    saveBtn()))
}

// ------------------------------------------------------------------ web research
const SEARCH = [
  ['duckduckgo', 'DuckDuckGo', 'free, no key'],
  ['brave', 'Brave Search', 'API key (free plan available)'],
  ['tavily', 'Tavily', 'API key (free plan available)'],
  ['searxng', 'SearXNG', 'your own instance, free'],
  ['openrouter', 'OpenRouter web search', 'uses your OpenRouter key, under 1 cent a search'],
]

async function researchSection(root) {
  const r = cfg.research = cfg.research || {}
  for (const k of ['brave', 'tavily', 'searxng', 'openrouter']) r[k] = r[k] || {}
  let order = Array.isArray(r.backends) ? [...r.backends] : ['duckduckgo']
  const list = h('div')
  const drawList = () => {
    list.innerHTML = ''
    const rows = [...order, ...SEARCH.map(s => s[0]).filter(k => !order.includes(k))]
    rows.forEach(k => {
      const [, label, note] = SEARCH.find(s => s[0] === k) || [k, k, '']
      const box = h('input', { type: 'checkbox', checked: order.includes(k) })
      box.onchange = () => { order = box.checked ? [...order, k] : order.filter(x => x !== k); drawList() }
      const i = order.indexOf(k)
      list.append(h('div.row',
        h('label.check', box, h('span', h('b', label), h('span.muted.small', ' · ' + note))),
        i > 0 ? h('button.btn.sm.ghost.icon', { title: 'Try earlier', 'aria-label': `Try ${label} earlier`, onclick: () => { order.splice(i, 1); order.splice(i - 1, 0, k); drawList() } }, icon('up', 14)) : null))
    })
  }
  drawList()
  const [mcp, mcpNote] = jsonBox({ rows: 7, 'aria-label': 'MCP servers', placeholder: '{\n  "tavily": {"command": "npx", "args": ["-y", "tavily-mcp"], "env": {"TAVILY_API_KEY": "tvly-..."}},\n  "my-wiki": {"url": "https://example.org/mcp", "headers": {"Authorization": "Bearer ..."}}\n}' },
    Object.keys(r.mcp || {}).length ? JSON.stringify(r.mcp, null, 2) : '', v => JSON.parse(v.trim() || '{}'))
  const q = h('input', { type: 'text', placeholder: 'e.g. gradient descent intuition', value: 'gradient descent intuition' })
  const out = h('div.small')
  const commit = () => {
    r.backends = order
    try { r.mcp = mcp.value.trim() ? JSON.parse(mcp.value) : {} } catch (e) { toast('The connected tools are not valid JSON.', 'error'); return false }
    return true
  }
  const tryIt = h('button.btn', { onclick: async () => {
    if (!commit()) return
    tryIt.disabled = true; out.replaceChildren(h('span.spinner'), ' Searching…')
    try {
      await save('Saved')
      const res = await api('/api/research/test', { method: 'POST', json: { query: q.value } })
      out.innerHTML = ''
      if (res.error) out.append(problem(res.error))
      else out.append(h('div.muted', `Answered by ${res.backend}:`), ...res.results.map(x => h('p.mt-1', h('a', { href: x.url, target: '_blank', rel: 'noopener' }, x.title || x.url))))
      if (res.tools && res.tools.length) out.append(h('div.muted.mt-3', `Connected tools: ${res.tools.join(', ')}`))
      for (const w of res.warnings || []) out.append(h('div.text-bad.mt-3', w))
    } catch (e) { out.innerHTML = ''; out.append(problem(e.message)) } finally { tryIt.disabled = false }
  } }, 'Try a search')
  root.append(h('section', h('h2', 'Web research'),
    h('p.muted', 'Before a lesson is planned, the AI can look the topic up: it searches, reads the best pages (courses, textbooks, well-known explainers) and notes the facts to get exactly right, how others explain it well, and what confuses beginners. The plan, the scripts and the accuracy checks use those notes.'),
    h('div.hint', 'Privacy: only the topic you type and the searches the AI writes are sent to the search engine, never your attachments. With "Only for a topic with nothing attached", lessons made from your own material are not looked up at all.'),
    field('When to look things up', select(r, 'mode', [['auto', 'Only for a topic with nothing attached (default)'], ['on', 'Always'], ['off', 'Never']])),
    advanced(h('h3', 'Search, in this order (the next one is tried when one does not answer)'), list,
    h('div.grid2.mt-4',
      field('Brave API key', text(r.brave, 'api_key', { type: 'password', placeholder: 'or set BRAVE_API_KEY in .env', autocomplete: 'off' })),
      field('Tavily API key', text(r.tavily, 'api_key', { type: 'password', placeholder: 'or set TAVILY_API_KEY in .env', autocomplete: 'off' })),
      field('SearXNG address', text(r.searxng, 'url', { placeholder: 'http://localhost:8888' }), 'Enable the JSON format in its settings.yml.'),
      field('Model for OpenRouter search', text(r.openrouter, 'model', { placeholder: 'empty = your OpenRouter connection\'s model' }))),
    h('h3', 'Connected tools (MCP servers, optional)'),
    h('p.muted.small', 'Any MCP server\'s tools are offered to the AI next to search: a paid search engine, your notes, a library catalogue. Give each a name, and either the command that starts it or the address of a running one. A "mcpServers" block copied from Claude Desktop works as it is. Needs Python 3.11 or newer and: pip install "mcp>=2".'),
    mcp, mcpNote,
    h('div.grid3.mt-4',
      field('Rounds of searching', num(r, 'max_rounds', { min: 1, max: 6, placeholder: 3 })),
      field('Results per search', num(r, 'max_results', { min: 2, max: 10, placeholder: 5 })),
      field('Pages read in full', num(r, 'max_pages', { min: 0, max: 10, placeholder: 4 })))),
    h('div.row.mb-4', h('div.grow', q), tryIt), out,
    h('button.btn.primary.mt-6', { onclick: action(async () => { if (commit()) await save() }) }, 'Save')))
}

async function defaultsSection(root) {
  const d = cfg.defaults
  root.append(h('section', h('h2', 'Defaults for new lessons'),
    h('div.grid2',
      field('Style', select(d, 'engine', [['auto', 'Let the AI choose'], ['manim', 'Chalkboard (Manim)'], ['canvas', 'Storybook (2.5D canvas)']])),
      field('Length (minutes)', num(d, 'minutes', { min: 1, max: 60 })),
      field('Explain it for', text(d, 'level')),
      field('Language', select(d, 'language', LANGUAGES.map(l => [l, l])))),
    saveBtn()))
}

async function systemSection(root) {
  root.append(h('section', h('h2', 'System check'), h('p.muted', h('span.spinner'), ' Checking…')))
  const { checks } = await api('/api/doctor')
  root.innerHTML = ''
  const mark = c => h('span.mark' + (c.ok ? '' : c.optional ? '.muted' : '.text-bad'),
    { role: 'img', 'aria-label': c.ok ? 'OK' : c.optional ? 'Optional, not there' : 'Missing' }, c.ok ? icon('check') : c.optional ? '–' : icon('close'))
  const rows = checks.map(c => h('div.check-row', mark(c), h('b', c.name),
    h('div', h('div', c.detail), c.fix && !c.ok ? h('div.fix', c.fix) : null)))
  const browser = checks.find(c => c.name.startsWith('Storybook'))
  root.append(h('section', h('h2', 'System check'), ...rows,
    browser && !browser.ok ? h('div.mt-5', installBrowser()) : null))
}

function installBrowser() {
  const btn = h('button.btn.primary', { onclick: async () => {
    btn.disabled = true
    try { await api('/api/setup/browser', { method: 'POST' }) } catch (e) { toast(e.message, 'error'); btn.disabled = false }
    watchActivity()
  } }, 'Set up Storybook drawings')
  return btn
}
