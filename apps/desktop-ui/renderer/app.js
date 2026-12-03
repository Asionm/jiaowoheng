// 界面的全部职责：把控制口给的事实画出来，并把按钮点对应的请求。
//
// 判断留给 Go：能点什么按钮、阶段叫什么、连接算不算在线、改动要不要重启，
// 都读接口字段，JS 不自己推断。这里出现的文字若涉及任务后果，也来自接口。
// 主进程挂上来的通道叫 host：window.bridge 已经占了这个全局名字，
// 再写 const bridge = window.bridge 会撞车，整份脚本直接语法错。
const host = window.bridge

const PAGES = {
  status: { title: '状态' },
  tasks: { title: '任务' },
  config: { title: '配置' },
  logs: { title: '日志' },
}

// 接口只给动作名（approve/deny/cancel/input）和"此刻能不能点"，按钮文案与后果说明留在这张表里；
// 加一个动作只改这一处，不在渲染逻辑里散落字符串。
const ACTIONS = {
  approve: { name: '批准', title: '批准这个任务', field: '理由（可留空）' },
  deny: { name: '拒绝', title: '拒绝这个任务', field: '理由' },
  cancel: { name: '取消', title: '取消这个任务', field: '理由' },
  input: { name: '追加指令', title: '追加一条指令', field: '指令' },
}

const view = {
  page: 'status',
  snapshot: null,
  config: null,
  // 桌面壳自己的事实（版本号、平台）来自 host.state()，与引擎快照分开放。
  app: null,
  update: { phase: 'idle', available: false, busy: false, note: '还没检查过更新。', tone: '', source: '' },
  feed: [],
  // 用 null 而不是空串：空任务列表的签名也是空串，初值一样会让首屏的空态一直隐藏。
  taskSignature: null,
  engineError: '',
  streamOnline: null,
  bannerDismissed: '',
}

const $ = (id) => document.getElementById(id)

// 一切文本都走 textContent：任务标题是云端下发的，不能当 HTML 拼。
function node(tag, className, text) {
  const element = document.createElement(tag)
  if (className) element.className = className
  if (text !== undefined && text !== null) element.textContent = String(text)
  return element
}

function fill(container, children) {
  container.replaceChildren(...children)
}

function clear(element) {
  element.replaceChildren()
}

async function call(method, target, body) {
  const response = await host.request(method, target, body)
  if (response.status === 0) {
    return { ok: false, error: response.error || '本机控制口没响应' }
  }
  const payload = response.body || {}
  if (response.status < 200 || response.status >= 300) {
    return { ok: false, status: response.status, error: payload.error || response.raw || `请求失败（HTTP ${response.status}）` }
  }
  return { ok: true, data: payload }
}

// ---------- 提示条 ----------

function currentBanner() {
  if (view.engineError) return { kind: 'error', title: '引擎未运行', body: view.engineError }
  const notice = view.snapshot && view.snapshot.notice
  // 未配对时引擎本来就是"没起来"的兜底状态，原因由引导卡讲，别再弹红条吓人。
  if (notice && view.snapshot && view.snapshot.paired) {
    return { kind: 'error', title: '只读状态', body: notice }
  }
  // CLI 自动安装是日常动作：进行中是提示，失败才是红条；用户点 × 就不再打扰。
  const install = view.snapshot && view.snapshot.install_note
  if (install) {
    return {
      kind: view.snapshot.install_running ? 'info' : 'error',
      title: 'Agent CLI',
      body: install,
    }
  }
  if (view.streamOnline === false) {
    return { kind: 'warn', title: '事件流断开', body: '点「重启」或按 F5 刷新' }
  }
  return null
}

function renderBanner() {
  const banner = currentBanner()
  const element = $('banner')
  if (!banner || view.bannerDismissed === banner.body) {
    element.hidden = true
    return
  }
  element.hidden = false
  element.classList.toggle('is-error', banner.kind === 'error')
  $('banner-body').replaceChildren(node('b', null, banner.title), node('div', null, banner.body))
}

$('banner-close').addEventListener('click', () => {
  const banner = currentBanner()
  if (banner) view.bannerDismissed = banner.body
  renderBanner()
})

// ---------- 状态页 ----------

const CONNECTION_CLASS = { 在线: 'is-online', 掉线重连中: 'is-warn', 未连上: 'is-offline' }

function clockText(stamp) {
  if (!stamp) return ''
  const parsed = new Date(stamp)
  if (Number.isNaN(parsed.getTime())) return stamp
  return parsed.toLocaleTimeString('zh-CN', { hour12: false })
}

function renderChrome(snap) {
  const server = snap.server_url || '正在读取';
  $('login-server').textContent = `将连接到：${server}`;
  $('current-server').textContent = `当前服务器：${server}`;
  // 标题栏报的是这个安装包自己的版本（用户拿去更新的就是它），引擎版本在「关于」里另列。
  $('tb-version').textContent = view.app && view.app.version ? `v${view.app.version}` : '—'
  const pill = $('conn-pill')
  pill.className = `pill tb-pill ${CONNECTION_CLASS[snap.connection] || 'is-offline'}`
  $('conn-text').textContent = snap.paired ? snap.connection : '未配对'
  $('side-device').textContent = snap.device_name || '—'
  $('stamp').textContent = snap.generated_at ? `更新于 ${clockText(snap.generated_at)}` : ''
  const waiting = snap.waiting_approval || 0
  $('nav-badge').hidden = waiting === 0
  $('nav-badge').textContent = waiting
  document.title = ['交我衡 · 信风', snap.connection, waiting ? `等你确认 ${waiting}` : ''].filter(Boolean).join(' · ')
}

// 概览只回答用户关心的一件事：现在有没有任务在执行。
// 等确认、排队这些细节都在「任务」页处理，首页不再摆。
const STAT_ICONS = {
  run: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="m5 12h14"/><path d="m13 6 6 6-6 6"/></svg>',
  wait: '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/></svg>',
}

function statCard(label, value, note, tone, icon) {
  const card = node('div', `stat${tone ? ` ${tone}` : ''}`)
  const head = node('span')
  if (icon) {
    const glyph = document.createElement('span')
    glyph.className = 'stat-icon'
    glyph.innerHTML = icon
    head.append(glyph)
  }
  head.append(document.createTextNode(label))
  card.append(head, node('strong', null, value))
  if (note) card.append(node('small', null, note))
  return card
}

function renderStats(snap) {
  const running = snap.running || 0
  const waiting = snap.waiting_approval || 0
  const queued = snap.queued || 0
  // 没有任何任务在执行时这块整段隐藏：主页空闲就该干净，不摆"执行中 0"。
  const stats = $('stats')
  stats.hidden = running + waiting + queued === 0
  if (stats.hidden) return
  const cards = [
    statCard('执行中', running, running ? `上限 ${snap.max_parallel}` : '', '', STAT_ICONS.run),
  ]
  // 有任务卡在等确认时主页必须喊一嗓子：这是唯一需要用户动手的状态。
  if (waiting) {
    cards.push(statCard('等确认', waiting, '去任务页处理', 'is-warn', STAT_ICONS.wait))
  }
  if (queued) {
    cards.push(statCard('排队', queued, '并发满了，按顺序放行', '', ''))
  }
  fill(stats, cards)
}

// 主页的任务状态条：有活干才出现，一行一个任务——点一下跳到任务页去操作。
function renderBusy(snap) {
  const tasks = snap.tasks || []
  $('busy-card').hidden = tasks.length === 0
  fill($('busy-tasks'), tasks.map(busyRow))
}

function busyRow(task) {
  const row = node('div', 'row busy-row')
  const main = node('div', 'row-main')
  main.append(node('strong', null, task.title || '（无标题）'))
  main.append(node('small', null, `${task.agent || '未知 Agent'} ｜ ${task.elapsed || ''}`))
  const end = node('div', 'row-end')
  end.append(node('span', phaseTagClass(task.phase), task.phase_text))
  row.append(main, end)
  row.addEventListener('click', () => switchPage('tasks'))
  return row
}

function kvRow(label, value, className) {
  return [node('dt', null, label), node('dd', className, value)]
}

// agentTooltip 把引擎给的完整原因与登录方式拼成悬停提示：界面上不摆说明书，
// 但排障要的事实（为什么不能用、装什么、怎么登录）一条不少。
function agentTooltip(agent) {
  const lines = []
  if (agent.reason) lines.push(agent.reason)
  if (agent.install_command && !agent.available) lines.push(`安装：${agent.install_command}`)
  if (agent.auth_hint) lines.push(`登录：${agent.auth_hint}`)
  return lines.join('\n')
}

// 状态页只回答"谁能干活、缺什么"：一行一个 Agent = 名字 + 状态胶囊 + 一个动作。
// 长文案一律进 title——界面上多一个字都是噪声。
function agentRow(agent, snap) {
  const row = node('div', 'row')
  const main = node('div', 'row-main')
  const title = node('strong', null, agent.label || agent.id)
  if (agent.version) title.append(node('span', 'agent-version', agent.version))
  main.append(title)
  // 装好了但跑不起来（Node 太旧、没登录）：只留一行排障线索，其余都不摆。
  if (!agent.available && !agent.missing_install && agent.reason) {
    main.append(node('small', 'agent-hint', agent.reason))
  }

  // 动作在左、状态在右：状态胶囊永远贴右边缘，整列才对得齐。
  // 只有插件库认识的 CLI 才有登录可开（auth_hint 是它的标记）。
  const canLogin = Boolean(agent.auth_hint)
  const end = node('div', 'row-end')
  if (agent.available) {
    // 登录是用户的活：按钮平时隐身，悬停这一行才露面，不占视线。
    if (canLogin) end.append(button('登录', 'btn btn-chip is-hoverable', () => openCliLogin(agent.id)))
    end.append(node('span', 'tag', '可用'))
  } else if (agent.missing_install) {
    if (agent.can_auto_install) {
      const busy = snap.install_running
      end.append(button(busy ? '安装中…' : '安装', 'btn btn-chip', () => installAgentCLI(agent.id)))
    }
    end.append(node('span', 'tag is-wait', '未安装'))
  } else {
    if (canLogin) end.append(button('登录', 'btn btn-chip', () => openCliLogin(agent.id)))
    end.append(node('span', 'tag is-off', '未就绪'))
  }

  row.title = agentTooltip(agent)
  row.append(main, end)
  return row
}

// 状态页 = 能用的 + 还差一步的 + 一行"暂不支持"。
// 插件库认识的 CLI 给安装/登录入口；还没有解析器的（Gemini、Qwen）合成一行，
// 不拿它们的安装命令糊满整页。
function renderAgents(snap) {
  const all = snap.agents || []
  const supported = all.filter((agent) => agent.id !== 'shell')
  const agents = all.filter((agent) => agent.available)
  const gaps = supported.filter((agent) => !agent.available && agent.supported && agent.reason)
  const unsupported = supported.filter((agent) => !agent.available && !agent.supported)
  $('agent-count').textContent = agents.length ? `可用 ${agents.length} 个` : '暂无可用'

  const children = [
    ...agents.map((agent) => agentRow(agent, snap)),
    ...gaps.map((agent) => agentRow(agent, snap)),
  ]
  if (unsupported.length) {
    const line = node('p', 'agent-muted',
      `暂不支持 ${unsupported.map((agent) => agent.label || agent.id).join('、')}`)
    line.title = unsupported.map((agent) => agentTooltip(agent)).filter(Boolean).join('\n\n')
    children.push(line)
  }
  fill($('agents'), children.length ? children : [node('p', 'empty', '没有可用的 Agent')])
}

// 「安装」只在用户点了按钮后才走引擎的 npm 安装：bridge 启动绝不自己装包，
// 请求立刻返回，进度横幅与按钮文案跟快照走。
async function installAgentCLI(id) {
  const result = await call('POST', '/api/agents/install', { id })
  if (!result.ok) {
    flash(`安装失败：${result.error}`, true)
    return
  }
  flash('正在安装…')
}

// 登录没法代劳：开一个独立终端跑对应 CLI，用户自己在里面完成登录。
async function openCliLogin(cli) {
  const result = await host.openCliLogin(cli)
  if (!result.ok) {
    flash(result.error || '打不开登录终端', true)
    return
  }
  flash('已打开登录终端')
}

function labeledRow(title, subtitle, mono, endChildren) {
  const row = node('div', 'row')
  const main = node('div', 'row-main')
  main.append(node('strong', null, title))
  if (subtitle) main.append(node('small', null, subtitle))
  if (mono) main.append(node('small', 'mono', mono))
  const end = node('div', 'row-end')
  for (const child of endChildren) end.append(child)
  row.append(main, end)
  return row
}

// ---------- 界面内登录：未配对时整窗就是登录页，账号密码一套走完 ----------

function renderSetup(snap) {
  const unpaired = !snap.paired
  $('login-view').hidden = !unpaired
  // 快照每秒都在推：只在「刚切到未配对」这一帧聚焦账号框，否则用户在密码框打字
  // 会被每帧拉回账号框；错误提示同理，只在提交时显式清。
  const wasUnpaired = document.body.classList.contains('is-unpaired')
  document.body.classList.toggle('is-unpaired', unpaired)
  if (unpaired && !wasUnpaired) {
    $('setup-user').focus()
  }
}

function showLoginError(text) {
  const element = $('login-error')
  element.textContent = text
  element.hidden = false
}

function clearError() {
  const element = $('login-error')
  element.textContent = ''
  element.hidden = true
}

async function pairFromUI() {
  const username = $('setup-user').value.trim()
  const password = $('setup-pass').value
  if (!username || !password) {
    showLoginError('请填写账号和密码')
    ;(username ? $('setup-pass') : $('setup-user')).focus()
    return
  }
  const pairButton = $('btn-pair')
  pairButton.disabled = true
  pairButton.textContent = '连接中…'
  clearError()
  try {
    const result = await call('POST', '/api/pair', { username, password })
    if (!result.ok) {
      showLoginError(`没连上：${result.error}`)
      return
    }
    // 密码不留在输入框里：绑定已完成，留着的只有风险没有用处。
    $('setup-user').value = ''
    $('setup-pass').value = ''
    // 绑定只落了 device.json，正在跑的引擎要用新令牌重连才在线。
    // 重启是桌面壳做的整进程重启，失败时按现有引擎错误路径提示。
    const restart = await host.restart()
    if (!restart.ok) {
      view.engineError = restart.error || '重启连通引擎失败'
      showLoginError(view.engineError)
      return
    }
    view.engineError = ''
    const refreshed = await refreshSnapshot()
    if (!refreshed) {
      showLoginError('已绑定，但状态未刷新，请重启应用')
      return
    }
    flash(view.snapshot && view.snapshot.online ? '已连接' : '已绑定，等待连接…')
  } finally {
    pairButton.disabled = false
    pairButton.textContent = '登录并连接'
  }
}

$('login-form').addEventListener('submit', (event) => {
  event.preventDefault()
  pairFromUI()
})
// $ 是 getElementById，这里传裸 id（写 '#startup-user' 会得到 null 并在模块顶把脚本打断）。
for (const id of ['setup-user', 'setup-pass']) {
  $(id).addEventListener('keydown', (event) => {
    if (event.key === 'Enter') pairFromUI()
  })
}

function renderWorkspaces(snap) {
  const rows = []
  // 默认工作区是"没带目录的任务"的落点，也是用户唯一必须理解的一个目录。
  if (snap.workspace_root) {
    rows.push(labeledRow('默认工作区', '', snap.workspace_root, [
      button('打开', 'btn btn-small btn-ghost', () => openPath(snap.workspace_root)),
    ]))
  }
  for (const dir of snap.workspaces || []) {
    rows.push(labeledRow(dir, '', '', [
      button('打开', 'btn btn-small btn-ghost', () => openPath(dir)),
    ]))
  }
  if (!rows.length) {
    fill($('workspaces'), [node('p', 'empty', '暂无')])
    return
  }
  fill($('workspaces'), rows)
}

function button(label, className, onClick) {
  const element = node('button', className, label)
  element.type = 'button'
  element.addEventListener('click', onClick)
  return element
}

// 路径一律用系统对话框选，不逼用户手敲：dir 目录、file 可执行文件。
// 选中后补一个 input 事件，让"已改动"标记和保存逻辑跟手输走同一条路。
async function pickInto(input, mode) {
  const pick = mode === 'file' ? host.pickFile : host.pickDirectory
  const result = await pick(input.value.trim())
  if (!result || !result.ok || result.canceled || !result.path) return
  input.value = result.path
  input.dispatchEvent(new Event('input', { bubbles: true }))
}

function browseButton(input, mode) {
  return button('浏览…', 'btn btn-small btn-ghost btn-browse', () => pickInto(input, mode))
}

async function openPath(target) {
  const result = await host.openPath(target)
  if (!result.ok) flash(`${result.error || '打不开这个路径'}`, true)
}

// ---------- 任务页 ----------

function tasksSignature(snap) {
  return (snap.tasks || []).map((task) => `${task.id}:${task.phase}:${task.elapsed}:${(task.actions || []).join('+')}`).join('|')
}

function renderTasks(snap) {
  const signature = tasksSignature(snap)
  if (signature === view.taskSignature) return
  view.taskSignature = signature

  const tasks = snap.tasks || []
  $('tasks-empty').hidden = tasks.length > 0
  fill($('tasks'), tasks.map(taskCard))
  // 用户停在任务页时任务有变化（跑完了/挂了），历史多半也变了；展开着日志就不动它。
  if (view.page === 'tasks' && !$('history').querySelector('.history-log')) loadHistory()
}

function taskCard(task) {
  // 阶段决定左边的色条与色条动画（CSS 按 .task.is-<phase> 取样式），类名直接用接口给的阶段值。
  const card = node('div', `task${task.phase ? ` is-${task.phase}` : ''}`)
  const head = node('div', 'task-head')
  const main = node('div', 'row-main')
  main.append(node('strong', null, task.title || '（无标题）'))
  main.append(node('small', null, `${task.agent || '未知 Agent'} ｜ ${task.elapsed}`))
  const end = node('div', 'task-actions')
  end.append(node('span', phaseTagClass(task.phase), task.phase_text))
  for (const action of task.actions || []) end.append(taskButton(task, action))
  head.append(main, end)

  const foot = node('div', 'task-foot')
  foot.append(node('span', 'mono', task.id))
  card.append(head, foot)
  return card
}

function phaseTagClass(phase) {
  if (phase === 'awaiting_approval') return 'tag is-wait'
  if (phase === 'running') return 'tag is-run'
  return 'tag'
}

function taskButton(task, action) {
  const spec = ACTIONS[action]
  if (!spec) return node('span', 'tag is-off', action)
  const style = action === 'approve' ? 'btn btn-small btn-primary'
    : action === 'deny' ? 'btn btn-small btn-danger' : 'btn btn-small btn-ghost'
  return button(spec.name, style, () => runAction(task, action))
}

async function runAction(task, action) {
  const spec = ACTIONS[action]
  if (!spec) return
  const required = action === 'input'
  const value = await askForm(spec, required)
  if (value === null) return
  if (required && !value.trim()) {
    flash(`${spec.name}没发出去：内容不能是空的。`, true)
    return
  }
  const body = action === 'input' ? { text: value.trim() } : { reason: value.trim() }
  const result = await call('POST', `/api/tasks/${encodeURIComponent(task.id)}/${action}`, body)
  if (!result.ok) {
    flash(`${spec.name}没成功：${result.error}`, true)
    return
  }
  applySnapshot(result.data)
  flash(`${task.title || task.id} · ${spec.name}已发出`)
}

// ---------- 历史任务 ----------

// 结束的任务都在 runs/<id>/meta.json 落了一份终态事实，历史卡片读的就是它——
// 重启不丢，不用云端在线。点「日志」拉 raw.log 尾部，排障不用去翻目录。
async function loadHistory() {
  const result = await call('GET', '/api/history')
  if (!result.ok) return
  renderHistory(result.data.tasks || [])
}

function renderHistory(tasks) {
  $('history-empty').hidden = tasks.length > 0
  fill($('history'), tasks.map(historyRow))
}

function historyStateTagClass(state) {
  if (state === 'failed') return 'tag is-bad'
  if (state === 'succeeded') return 'tag'
  return 'tag is-off'
}

function historyRow(task) {
  const row = node('div', 'row')
  const main = node('div', 'row-main')
  // 旧版本的 meta.json 没存标题：用短 ID 顶上，总比一列"（无标题）"强。
  main.append(node('strong', null, task.title || `任务 ${String(task.id).slice(0, 8)}`))
  const bits = [task.agent || '未知 Agent']
  // 只留月份与时刻：一年前的任务比"哪一天"更需要"是哪次"。
  if (task.written_at) bits.push(task.written_at.slice(5, 16).replace('T', ' '))
  const detail = task.state === 'failed' && task.error_code
    ? `错误 ${task.error_code}` : task.summary || ''
  if (detail) bits.push(detail)
  main.append(node('small', null, bits.join(' ｜ ')))

  const end = node('div', 'row-end')
  end.append(node('span', historyStateTagClass(task.state), task.state_text))
  if (task.has_log) end.append(button('日志', 'btn btn-chip', () => toggleRunLog(task.id)))

  row.title = [
    task.summary,
    task.error_code ? `错误码 ${task.error_code}` : '',
  ].filter(Boolean).join('\n')
  row.append(main, end)
  return row
}

// 一次只展开一份日志：点同一行收起，点另一行换内容。
async function toggleRunLog(id) {
  const existing = $('history').querySelector('.history-log')
  const switching = existing && existing.dataset.id !== id
  if (existing) existing.remove()
  if (!switching && existing) return
  const panel = node('pre', 'history-log log-lines')
  panel.dataset.id = id
  panel.textContent = '正在读取日志…'
  $('history').append(panel)
  const result = await call('GET', `/api/history/${encodeURIComponent(id)}/log?tail=120`)
  if (!result.ok) {
    panel.textContent = `日志读不出来：${result.error}`
    return
  }
  const lines = result.data.lines || []
  panel.textContent = lines.length
    ? (result.data.truncated ? '…只留了最后 120 行，完整原文在 ' + result.data.path + '\n' : '') + lines.join('\n')
    : '这个任务没有日志存档'
}

// ---------- 活动流 ----------

const FEED_LIMIT = 40

function renderFeed() {
  $('feed-empty').hidden = view.feed.length > 0
  fill($('feed'), view.feed.map((item, index) => {
    const row = node('li', index === 0 ? 'is-new' : '')
    row.append(node('time', null, clockText(item.ts)), node('p', null, item.text))
    return row
  }))
}

// ---------- 配置页 ----------

async function loadConfig() {
  const result = await call('GET', '/api/config')
  if (!result.ok) {
    setSaveNote(`读配置失败：${result.error}`, true)
    return
  }
  view.config = result.data
  renderConfig(result.data)
}

// 内置 CLI 的兜底配置清单，与 Go 侧 config.BuiltinAgentIDs 一一对应；
// 产品只内置 CodeBuddy 一个 CLI，shell 这类高级适配不进表单，仍走手写 config.toml。
const BUILTIN_AGENTS = [
  { id: 'codebuddy', label: 'CodeBuddy Code' },
]

function renderConfig(data) {
  const panel = data.panel || {}
  $('f-server').value = panel.server_url || ''
  $('f-transport').value = panel.transport || 'websocket'
  $('f-device-name').value = panel.device_name || ''
  $('f-max-parallel').value = panel.max_parallel ?? ''
  $('f-timeout').value = panel.timeout_minutes ?? ''
  $('f-require-approval').checked = Boolean(panel.require_approval)
  $('f-workspace-root').value = panel.workspace_root || ''
  renderDirs(panel.workspaces || [])
  renderAgentOverrides(panel.agent_overrides || [])

  $('raw-config').textContent = data.raw || '（config.toml 还不存在，保存后会新建）'
  clear($('extra-kv'))
  $('extra-kv').append(
    ...kvRow('已配置的 Agent 适配', (data.configured_agents || []).join('、') || '（没有）'),
    ...kvRow('额外探测目录', (data.agent_paths || []).join('、') || '（没有）'),
    ...kvRow('配置文件', data.path || '—'),
  )
  setSaveNote(data.note)
}

// 每个内置 CLI 一行折叠：探测到了就默认收起（别打扰用得上的用户），
// 没探测到才展开把"路径 + 认证"两栏亮出来。填了兜底的行加"已设兜底"标记。
function renderAgentOverrides(overrides) {
  const byId = {}
  for (const override of overrides) byId[override.id] = override
  const available = {}
  for (const agent of (view.snapshot && view.snapshot.agents) || []) available[agent.id] = agent.available

  fill($('agent-overrides'), BUILTIN_AGENTS.map((agent) => {
    const conf = byId[agent.id] || {}
    const binary = conf.binary || ''
    const env = (conf.env || []).join('\n')
    const model = conf.model || ''
    const permissionMode = conf.permission_mode || ''
    const hasOverride = Boolean(binary || env || model || permissionMode)
    const isAvailable = available[agent.id]

    const details = document.createElement('details')
    details.className = 'agent-override'
    details.dataset.id = agent.id
    // 没探测到的默认展开；探测到且没设兜底的保持收起。
    details.open = isAvailable === false || hasOverride

    const summary = document.createElement('summary')
    const title = node('strong', null, agent.label)
    summary.append(title)
    if (isAvailable === true) summary.append(node('span', 'tag is-run', '可用'))
    else if (isAvailable === false) summary.append(node('span', 'tag is-off', '没探测到'))
    if (hasOverride) summary.append(node('span', 'ao-mark', '已设兜底'))
    details.append(summary)

    const body = node('div', 'ao-body')
    const pathField = node('div', 'field')
    pathField.append(node('span', null, '可执行文件路径'))
    const pathInput = node('input')
    pathInput.type = 'text'
    pathInput.className = 'ao-binary'
    pathInput.placeholder = '路径'
    pathInput.value = binary
    pathInput.spellcheck = false
    pathInput.addEventListener('input', () => { details.dataset.touched = '1' })
    const pathRow = node('div', 'field-row')
    pathRow.append(pathInput, browseButton(pathInput, 'file'))
    pathField.append(pathRow)
    const envField = node('label', 'field')
    envField.append(node('span', null, '认证环境变量'))
    const envInput = document.createElement('textarea')
    envInput.className = 'ao-env'
    envInput.rows = 2
    envInput.placeholder = 'KEY=VALUE'
    envInput.value = env
    envInput.addEventListener('input', () => { details.dataset.touched = '1' })
    envField.append(envInput)
    // 模型与工具授权都是这台机器的决定：手机传来的 strong/standard 只是服务端分层名，
    // CLI 认不出来会被静默降级；不授权则 headless 下一切工具调用（含截图）直接被拒。
    const modelInput = node('input')
    modelInput.type = 'text'
    modelInput.className = 'ao-model'
    modelInput.placeholder = '如 glm-5.3，留空用 CLI 默认模型'
    modelInput.value = model
    modelInput.spellcheck = false
    modelInput.addEventListener('input', () => { details.dataset.touched = '1' })
    const modelField = node('label', 'field')
    modelField.append(node('span', null, '模型 ID'))
    modelField.append(modelInput)
    const permissionInput = node('input')
    permissionInput.type = 'text'
    permissionInput.className = 'ao-permission'
    permissionInput.placeholder = '留空即最高权限；填档位往回收（如 acceptEdits），填 none 不传权限开关'
    permissionInput.value = permissionMode
    permissionInput.spellcheck = false
    permissionInput.addEventListener('input', () => { details.dataset.touched = '1' })
    const permissionField = node('label', 'field')
    permissionField.append(node('span', null, '工具授权'))
    permissionField.append(permissionInput)
    body.append(pathField, envField, modelField, permissionField)
    details.append(body)
    return details
  }))
}

function collectAgentOverrides() {
  return BUILTIN_AGENTS.map((agent) => {
    const scope = document.querySelector(`.agent-override[data-id="${agent.id}"]`)
    return {
      id: agent.id,
      binary: scope ? scope.querySelector('.ao-binary').value.trim() : '',
      env: scope ? scope.querySelector('.ao-env').value.split('\n') : [],
      model: scope ? scope.querySelector('.ao-model').value.trim() : '',
      permission_mode: scope ? scope.querySelector('.ao-permission').value.trim() : '',
    }
  })
}

// 快照推送比配置页渲染频繁得多：状态 tag 与展开态跟着快照走，
// 但绝不重建表单（会把用户正在输入的内容清掉）。
function updateAgentOverrideBadges() {
  const available = {}
  for (const agent of (view.snapshot && view.snapshot.agents) || []) available[agent.id] = agent.available
  for (const agent of BUILTIN_AGENTS) {
    const row = document.querySelector(`.agent-override[data-id="${agent.id}"]`)
    if (!row) continue
    const summary = row.querySelector('summary')
    const mark = summary.querySelector('.ao-mark')
    summary.querySelectorAll('.tag').forEach((tag) => tag.remove())
    const state = available[agent.id]
    if (state === true) summary.insertBefore(node('span', 'tag is-run', '可用'), mark)
    else if (state === false) summary.insertBefore(node('span', 'tag is-off', '没探测到'), mark)
    if (state === false && !row.dataset.touched) row.open = true
  }
}

function renderDirs(dirs) {
  fill($('dirs'), dirs.map(dirRow))
}

function dirRow(dir) {
  const row = node('div', 'dir-row')
  const path = node('input', 'dir-path')
  path.type = 'text'
  path.placeholder = '目录'
  path.value = dir.path || ''
  const label = node('input', 'dir-label')
  label.type = 'text'
  label.placeholder = '标签'
  label.value = dir.label || ''
  const mode = node('select', 'dir-mode')
  mode.append(option('可写', true), option('只读', false))
  mode.value = String(Boolean(dir.writable))
  const remove = button('×', 'dir-remove', () => row.remove())
  remove.title = '删掉这一行'
  row.append(path, browseButton(path, 'dir'), label, mode, remove)
  return row
}

function option(label, value) {
  const element = node('option', null, label)
  element.value = String(value)
  return element
}

function collectPanel() {
  const workspaces = []
  for (const row of $('dirs').querySelectorAll('.dir-row')) {
    workspaces.push({
      path: row.querySelector('.dir-path').value.trim(),
      label: row.querySelector('.dir-label').value.trim(),
      writable: row.querySelector('.dir-mode').value === 'true',
    })
  }
  return {
    server_url: $('f-server').value.trim(),
    transport: $('f-transport').value,
    device_name: $('f-device-name').value.trim(),
    max_parallel: Number($('f-max-parallel').value),
    timeout_minutes: Number($('f-timeout').value),
    require_approval: $('f-require-approval').checked,
    workspace_root: $('f-workspace-root').value.trim(),
    workspaces,
    agent_overrides: collectAgentOverrides(),
  }
}

function setSaveNote(text, isError) {
  const element = $('save-note')
  element.textContent = text || ''
  element.className = `savebar-text${isError ? ' is-bad' : ''}`
}

async function saveConfig() {
  const saveButton = $('btn-save-config')
  saveButton.disabled = true
  try {
    const result = await call('PUT', '/api/config', collectPanel())
    if (!result.ok) {
      setSaveNote(`保存失败：${result.error}`, true)
      return
    }
    // 回显以磁盘上那一份为准：界面不能显示"我以为写进去的"值。
    await loadConfig()
    // 保存响应的说明带"改了哪几项要重启"，比通用提示准，所以覆盖回去。
    setSaveNote(result.data.note)
    if (result.data.restart_required) $('save-note').classList.add('is-warn')
    flash('已保存')
  } finally {
    saveButton.disabled = false
  }
}

// ---------- 关于与更新 ----------

function megabytes(bytes) {
  return `${(Number(bytes) / 1048576).toFixed(1)} MB`
}

// 窄栏里长 URL 会在文件名中间断行（bridge.j / son），在斜杠后补零宽空格，让它按路径段折。
function wrapUrl(source) {
  return String(source).replace(/\/(?!\/)/g, '/\u200B')
}

function renderAbout() {
  const app = view.app || {}
  const snap = view.snapshot || {}
  const state = view.update
  fill($('about-kv'), [
    ...kvRow('交我衡 · 信风版本', app.version ? `v${app.version}` : '—'),
    ...kvRow('连通引擎版本', snap.version || '—'),
    ...kvRow('更新源', state.source ? wrapUrl(state.source) : '—'),
  ])
  const note = $('update-note')
  note.textContent = state.note
  note.className = `update-note${state.tone ? ` is-${state.tone}` : ''}`
  $('btn-check-update').disabled = state.busy
  const install = $('btn-install-update')
  install.hidden = !state.available
  install.disabled = state.busy
  install.textContent = state.phase === 'ready' ? '正在安装…' : '下载并安装'
}

async function checkForUpdate({ silent = false } = {}) {
  if (view.update.busy) return
  view.update.busy = true
  view.update.phase = 'checking'
  view.update.tone = ''
  view.update.note = '正在检查更新…'
  renderAbout()
  const result = await host.checkUpdate()
  view.update.busy = false
  if (result.source) view.update.source = result.source
  if (!result.ok) {
    // 开屏那次静默检查失败了不必吓人：手动点「检查更新」时才把原因摆出来。
    view.update.phase = 'idle'
    view.update.available = false
    view.update.note = silent ? '还没检查过更新。' : result.error
    view.update.tone = silent ? '' : 'bad'
    renderAbout()
    return
  }
  view.update.available = Boolean(result.available)
  if (result.available) {
    view.update.phase = 'available'
    view.update.note = `发现新版本 v${result.latest}（${megabytes(result.bytes)}），装完自动重新打开。`
  } else {
    view.update.phase = 'current'
    view.update.note = `已是最新版本 v${result.current}。`
  }
  renderAbout()
}

// 下载与校验全在主进程；这一步走完就把进程交出去，由安装器把新版本拉起来。
async function downloadAndInstall() {
  if (view.update.busy) return
  view.update.busy = true
  view.update.phase = 'download'
  view.update.tone = ''
  renderAbout()
  const downloaded = await host.downloadUpdate()
  if (downloaded.ok) {
    view.update.phase = 'ready'
    view.update.note = '安装包校验通过，正在退出并安装…'
    view.update.busy = false
    renderAbout()
    const started = await host.installUpdate()
    if (!started.ok) {
      view.update.phase = 'available'
      view.update.note = started.error || '启动安装失败'
      view.update.tone = 'bad'
    }
  } else {
    view.update.phase = 'available'
    view.update.note = downloaded.error || '下载失败'
    view.update.tone = 'bad'
    view.update.busy = false
  }
  renderAbout()
}

// ---------- 日志页 ----------

async function loadLogs() {
  const limit = $('logs-tail').value
  const result = await call('GET', `/api/logs?tail=${encodeURIComponent(limit)}`)
  if (!result.ok) {
    $('logs-lines').textContent = `读日志失败：${result.error}`
    return
  }
  const data = result.data
  $('logs-path').textContent = data.path || '—'
  const lines = data.lines || []
  $('logs-lines').textContent = lines.length ? lines.join('\n') : (data.exists ? '（空）' : '（无日志）')
  const hints = []
  if (data.warning) hints.push(data.warning)
  if (data.truncated) hints.push('已截断')
  $('logs-hint').textContent = `${lines.length} 行${hints.length ? `　${hints.join('；')}` : ''}`
  $('logs-lines').scrollTop = $('logs-lines').scrollHeight
}

// ---------- 弹窗 ----------

let pendingResolve = null

function askForm(spec, required) {
  return new Promise((resolve) => {
    pendingResolve = resolve
    $('modal-title').textContent = spec.title
    $('modal-label').textContent = spec.field
    $('modal-input').value = ''
    $('modal-confirm').textContent = required ? '发送' : '确定'
    $('modal').hidden = false
    $('modal-input').focus()
  })
}

function closeModal(value) {
  $('modal').hidden = true
  const resolve = pendingResolve
  pendingResolve = null
  if (resolve) resolve(value)
}

$('modal-confirm').addEventListener('click', () => closeModal($('modal-input').value))
$('modal-cancel').addEventListener('click', () => closeModal(null))
$('modal').addEventListener('click', (event) => {
  if (event.target === $('modal')) closeModal(null)
})
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !$('modal').hidden) closeModal(null)
  if (event.key === 'Enter' && (event.ctrlKey || event.metaKey) && !$('modal').hidden) closeModal($('modal-input').value)
})

// ---------- 轻提示 ----------

let flashTimer = null

function flash(text, isError) {
  const banner = $('banner')
  banner.hidden = false
  banner.classList.toggle('is-error', Boolean(isError))
  $('banner-body').replaceChildren(
    ...(isError ? [node('b', null, '操作失败'), node('div', null, text)] : [node('div', null, text)]),
  )
  view.bannerDismissed = ''
  clearTimeout(flashTimer)
  flashTimer = setTimeout(renderBanner, 6000)
}

// ---------- 装配 ----------

function applySnapshot(snap) {
  if (!snap || typeof snap !== 'object') return
  view.snapshot = snap
  renderChrome(snap)
  renderSetup(snap)
  renderStats(snap)
  renderBusy(snap)
  renderAgents(snap)
  renderWorkspaces(snap)
  renderTasks(snap)
  updateAgentOverrideBadges()
  renderAbout()
  renderBanner()
}

function switchPage(name) {
  view.page = name
  for (const item of $('nav').children) {
    item.classList.toggle('is-active', item.dataset.page === name)
  }
  for (const section of document.querySelectorAll('.page')) {
    section.hidden = section.dataset.page !== name
  }
  $('page-title').textContent = PAGES[name].title
  if (name === 'config' && !view.config) loadConfig()
  if (name === 'logs') loadLogs()
  if (name === 'tasks') loadHistory()
}

$('nav').addEventListener('click', (event) => {
  const item = event.target.closest('.nav-item')
  if (item) switchPage(item.dataset.page)
})

// ---------- 自绘标题栏的窗口按钮 ----------

const MAXIMIZE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="5" y="5" width="14" height="14" rx="1.5"/></svg>'
const RESTORE_ICON = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><rect x="8" y="8" width="11" height="11" rx="1.5"/><path d="M5 16V6.5A1.5 1.5 0 0 1 6.5 5H16"/></svg>'

$('win-min').addEventListener('click', () => host.win.minimize())
$('win-max').addEventListener('click', () => host.win.toggleMaximize())
$('win-close').addEventListener('click', () => host.win.close())
host.win.onMaximizeChange((maximized) => {
  const button = $('win-max')
  button.innerHTML = maximized ? RESTORE_ICON : MAXIMIZE_ICON
  button.title = maximized ? '还原' : '最大化'
})

$('btn-redetect').addEventListener('click', async () => {
  const element = $('btn-redetect')
  element.disabled = true
  element.textContent = '探测中…'
  try {
    const result = await call('POST', '/api/agents/redetect')
    if (result.ok) {
      applySnapshot(result.data)
      flash('已重新探测')
    } else {
      flash(`重新探测失败：${result.error}`, true)
    }
  } finally {
    element.disabled = false
    element.textContent = '重新探测'
  }
})

// 退出登录：解除本机与账号的绑定（与 bridge unpair 同落盘语义），回到登录页。
// 两步确认放在按钮自身上——先点亮成「确认退出」，再点一次才真退出。
$('btn-logout').addEventListener('click', async () => {
  const element = $('btn-logout')
  const label = () => element.querySelector('.btn-logout-text')
  if (!element.dataset.arm) {
    element.dataset.arm = '1'
    label().textContent = '确认退出？'
    element.classList.add('is-armed')
    // 5 秒不点就当误触，恢复原样。
    setTimeout(() => {
      if (element.dataset.arm) {
        delete element.dataset.arm
        label().textContent = '退出登录'
        element.classList.remove('is-armed')
      }
    }, 5000)
    return
  }
  delete element.dataset.arm
  element.disabled = true
  label().textContent = '退出中…'
  try {
    const result = await call('POST', '/api/unpair', {})
    if (!result.ok) {
      flash('退出失败：' + result.error, true)
      return
    }
    // 引擎重启后没有 device.json 就是未配对，renderSetup 会切回登录页。
    const restart = await host.restart()
    if (!restart.ok) {
      view.engineError = restart.error || '重启连通引擎失败'
      flash(view.engineError, true)
      return
    }
    await refreshSnapshot()
    flash('已退出登录')
  } finally {
    element.disabled = false
    label().textContent = '退出登录'
    element.classList.remove('is-armed')
  }
})

$('btn-restart').addEventListener('click', async () => {
  const element = $('btn-restart')
  element.disabled = true
  element.textContent = '重启中…'
  try {
    const result = await host.restart()
    if (!result.ok) {
      view.engineError = result.error || '重启连通引擎失败'
      flash(view.engineError, true)
    } else {
      view.engineError = ''
      await refreshSnapshot()
      flash('已重启')
    }
  } finally {
    element.disabled = false
    element.textContent = '重启'
  }
})

$('btn-save-config').addEventListener('click', saveConfig)
$('btn-reload-config').addEventListener('click', () => {
  view.config = null
  loadConfig()
})
$('btn-add-dir').addEventListener('click', () => {
  const empty = dirRow({ path: '', label: '', writable: true })
  $('dirs').append(empty)
  empty.firstElementChild.focus()
})
$('btn-browse-root').addEventListener('click', () => pickInto($('f-workspace-root'), 'dir'))
$('btn-refresh-logs').addEventListener('click', loadLogs)
$('btn-open-logs').addEventListener('click', () => {
  const path = view.snapshot && view.snapshot.paths ? view.snapshot.paths.logs : ''
  if (path) openPath(path)
})
$('logs-tail').addEventListener('change', loadLogs)

$('btn-check-update').addEventListener('click', () => checkForUpdate())
$('btn-install-update').addEventListener('click', () => downloadAndInstall())

host.onSnapshot(applySnapshot)
host.onActivity((activity) => {
  if (!activity || !activity.text) return
  view.feed = [activity, ...view.feed].slice(0, FEED_LIMIT)
  renderFeed()
})
host.onStream((state) => {
  view.streamOnline = Boolean(state && state.online)
  renderBanner()
})
host.onUpdateProgress((info) => {
  if (!info || info.phase !== 'download' || !view.update.busy) return
  view.update.note = info.total
    ? `下载中 ${megabytes(info.received)} / ${megabytes(info.total)}…`
    : `已下载 ${megabytes(info.received)}…`
  renderAbout()
})
host.onEngineExit(async (info) => {
  view.engineError = (info && info.error) || '连通引擎已经退出，界面现在是只读的。'
  view.taskSignature = ''
  view.streamOnline = null
  renderBanner()
  await refreshSnapshot()
})

async function refreshSnapshot() {
  const result = await call('GET', '/api/snapshot')
  if (result.ok) {
    view.engineError = ''
    applySnapshot(result.data)
    return true
  }
  if (!view.engineError) view.engineError = result.error
  renderBanner()
  return false
}

// 引擎是主进程异步起的：先轮几次拿到第一屏，之后全靠事件流推。
async function bootstrap() {
  const state = await host.state()
  view.app = state
  $('tb-version').textContent = state.version ? `v${state.version}` : '—'
  renderAbout()
  if (state.startupError) view.engineError = state.startupError
  renderBanner()
  for (let attempt = 0; attempt < 12; attempt += 1) {
    if (await refreshSnapshot()) break
    await new Promise((resolve) => setTimeout(resolve, 1000))
  }
  // 「主动关心你」也该管这台电脑自己：开屏悄悄问一次版本，有新包才亮出按钮，
  // 问不着就不弹任何东西。云端地址由引擎的快照给，所以缓一拍再问。
  setTimeout(() => checkForUpdate({ silent: true }), 2000)
}

switchPage('status')
bootstrap()
