// 桌面壳的主进程：负责起/停 Go 信风，并把界面请求代理到它的本机控制口。
//
// 分工是刻意的：判定、执行、上行、配置落盘全在 Go 里，这个文件只做进程与消息搬运。
// 令牌只待在主进程——渲染进程拿到的是端口号背后的事实，永远看不到 Bearer 值。
const { app, BrowserWindow, ipcMain, shell, Menu, dialog, Tray } = require('electron')
const { spawn } = require('node:child_process')
const readline = require('node:readline')
const crypto = require('node:crypto')
const fs = require('node:fs')
const path = require('node:path')

const HANDSHAKE_KIND = 'jiawoheng-bridge-ui'
const STARTUP_TIMEOUT_MS = 20000
const EVENT_RETRY_MS = 1500

let win = null
let engine = null
let endpoint = null
let startupError = ''
let homeDir = ''
let engineVersion = ''
let serverURL = ''
let allowedDirs = []
let quitting = false
let quitReady = false
let tray = null

function isWindows() {
  return process.platform === 'win32'
}

// 信风二进制的位置：开发时用 go build 的产物，打包后跟着 resources 走。
// 找不到时用 JIAWOHENG_BRIDGE_BIN 指路，联调阶段不必改代码。
function engineBinaryPath() {
  if (process.env.JIAWOHENG_BRIDGE_BIN) return process.env.JIAWOHENG_BRIDGE_BIN
  const name = isWindows() ? 'bridge.exe' : 'bridge'
  if (app.isPackaged) return path.join(process.resourcesPath, name)
  return path.join(__dirname, '..', 'desktop-bridge', 'bin', name)
}

function engineArgs() {
  const args = ['ui']
  if (process.env.JIAWOHENG_BRIDGE_HOME) args.push('--home', process.env.JIAWOHENG_BRIDGE_HOME)
  return args
}

function startEngine() {
  const binary = engineBinaryPath()
  return new Promise((resolve, reject) => {
    let child
    try {
      child = spawn(binary, engineArgs(), { windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] })
    } catch (error) {
      reject(new Error(`启动信风失败：${error.message}`))
      return
    }
    engine = child

    const timer = setTimeout(() => {
      child.kill()
      reject(new Error(`${STARTUP_TIMEOUT_MS / 1000} 秒内没拿到信风的握手信息：${binary}`))
    }, STARTUP_TIMEOUT_MS)

    // stdout 只有握手那一行 JSON，日志一律走 stderr，所以按行找就行，不必猜格式。
    const lines = readline.createInterface({ input: child.stdout })
    lines.on('line', (line) => {
      const text = line.trim()
      if (!text.startsWith('{')) return
      let payload = null
      try {
        payload = JSON.parse(text)
      } catch {
        return
      }
      if (!payload || payload.bridge !== HANDSHAKE_KIND) return
      clearTimeout(timer)
      endpoint = { port: payload.port, token: payload.token }
      homeDir = payload.home || ''
      engineVersion = payload.version || ''
      startupError = ''
      resolve(payload)
    })

    child.stderr.on('data', (chunk) => process.stderr.write(chunk))
    child.once('error', (error) => {
      clearTimeout(timer)
      reject(new Error(`启动信风失败：${error.message}（可用 JIAWOHENG_BRIDGE_BIN 指定二进制）`))
    })
    child.once('exit', (code, signal) => {
      endpoint = null
      engine = null
      allowedDirs = []
      if (!quitting) notify('bridge:engine-exit', { code, signal })
    })
  })
}

function notify(channel, payload) {
  if (!win || win.isDestroyed()) return
  win.webContents.send(channel, payload)
}

// 允许在资源管理器里打开的位置，只来自信风自己报出来的那些（数据目录、paths、白名单）。
// 界面被注入脚本也拿不到任意路径的打开权：清单是引擎给的，不是渲染进程给的。
function rememberOpenable(snapshot) {
  const reported = snapshot && snapshot.paths ? Object.values(snapshot.paths) : []
  const workspaces = snapshot && snapshot.workspaces ? snapshot.workspaces : []
  const roots = snapshot && snapshot.workspace_root ? [snapshot.workspace_root] : []
  allowedDirs = [homeDir, ...roots, ...reported, ...workspaces].filter(Boolean).map((dir) => path.resolve(dir))
  // 更新包就放在云端地址同一台服务器的 /downloads/ 下，所以云端地址也只能来自引擎，
  // 不让界面把下载地址写成别的机器。
  if (snapshot && snapshot.server_url) serverURL = snapshot.server_url
}

function isOpenable(target) {
  const resolved = path.resolve(target)
  return allowedDirs.some((dir) => resolved === dir || resolved.startsWith(dir + path.sep))
}

function requestUrl(target) {
  return `http://127.0.0.1:${endpoint.port}${target}`
}

function authHeaders() {
  return { authorization: `Bearer ${endpoint.token}` }
}

// 界面 → 本机控制口的唯一通道。响应原样转出去，状态码也由界面自己解释。
async function apiCall(method, target, body) {
  if (!endpoint) {
    return { status: 0, error: startupError || '连通引擎没在运行' }
  }
  try {
    const response = await fetch(requestUrl(target), {
      method,
      headers: { ...authHeaders(), 'content-type': 'application/json' },
      body: body === undefined || body === null ? undefined : JSON.stringify(body),
    })
    const text = await response.text()
    if (!text) return { status: response.status, body: null }
    try {
      return { status: response.status, body: JSON.parse(text) }
    } catch {
      return { status: response.status, body: null, raw: text }
    }
  } catch (error) {
    return { status: 0, error: `本机控制口没响应：${error.message}` }
  }
}

function parseEvent(raw) {
  let name = 'message'
  const data = []
  for (const line of raw.split('\n')) {
    if (line.startsWith('event: ')) name = line.slice(7).trim()
    else if (line.startsWith('data: ')) data.push(line.slice(6))
  }
  if (data.length === 0) return null
  try {
    return { name, payload: JSON.parse(data.join('\n')) }
  } catch {
    return null
  }
}

// 事件流挂主进程：SSE 要带 Authorization，而令牌不该进渲染进程。
// 断线自己重连，界面只需要知道"这条流现在还活着吗"。
async function pumpEvents() {
  for (;;) {
    if (quitting) return
    if (!endpoint) {
      await new Promise((resolve) => setTimeout(resolve, EVENT_RETRY_MS))
      continue
    }
    try {
      const response = await fetch(requestUrl('/api/events'), { headers: authHeaders() })
      if (!response.ok) throw new Error(`事件流 HTTP ${response.status}`)
      notify('bridge:stream', { online: true })
      const reader = response.body.getReader()
      const decoder = new TextDecoder()
      let buffer = ''
      for (;;) {
        const { done, value } = await reader.read()
        if (done) break
        buffer += decoder.decode(value, { stream: true })
        for (;;) {
          // 帧边界要在每次消费后重新找：keepalive 那种没有 data 的行也占一帧，
          // 跳过它时如果不在循环开头重算位置，就会原地转圈把主进程钉死。
          const index = buffer.indexOf('\n\n')
          if (index < 0) break
          const raw = buffer.slice(0, index)
          buffer = buffer.slice(index + 2)
          const event = parseEvent(raw)
          if (!event) continue
          if (event.name === 'snapshot') rememberOpenable(event.payload)
          notify('bridge:event', event)
        }
      }
    } catch {
      // 引擎重启或瞬时抖动都走这里；重连由下一轮循环负责。
    }
    notify('bridge:stream', { online: false })
    if (quitting) return
    await new Promise((resolve) => setTimeout(resolve, EVENT_RETRY_MS))
  }
}

// 干净退出：先请引擎自己收尾（执行器会取消任务并把取消写上云），再等子进程走。
async function shutdownEngine() {
  if (endpoint) {
    try {
      await fetch(requestUrl('/api/shutdown'), { method: 'POST', headers: authHeaders() })
    } catch {
      // 引擎可能已经退了，下面还有 kill 兜底。
    }
  }
  if (engine && engine.exitCode === null && engine.signalCode === null) {
    const child = engine
    await new Promise((resolve) => {
      const timer = setTimeout(() => {
        child.kill()
        resolve()
      }, 6000)
      child.once('exit', () => {
        clearTimeout(timer)
        resolve()
      })
    })
  }
  engine = null
  endpoint = null
}

async function restartEngine() {
  await shutdownEngine()
  try {
    const info = await startEngine()
    notify('bridge:engine-restarted', info)
    return { ok: true, info }
  } catch (error) {
    startupError = error.message
    notify('bridge:engine-exit', { code: null, signal: null, error: error.message })
    return { ok: false, error: error.message }
  }
}

// ---------- 应用内更新 ----------
//
// 更新源就是打包脚本已经写好的那份 bridge.json：版本、文件名、大小、sha256 全在里面。
// 不引 electron-updater：node_modules 根本不进包（打包只拷 main/preload/renderer），
// 加一个依赖就多一类装不进asar 的运行时；而服务端本来就在发这个文件。
// 下载和校验都在这层，渲染层只看到进度和"能不能点"。
const UPDATE_DIR = 'updates'
const UPDATE_PROGRESS_INTERVAL_MS = 400
// 退出要等引擎收尾（最长 6 秒），批处理先确认这个 PID 没了再动手，避免覆盖正在用的文件。
const INSTALLER_WAIT_ROUNDS = 20
// 只用来把「装完重开哪个 exe」递给批处理，不让绝对路径进脚本正文。
const RELAUNCH_ENV = 'JIAWOHENG_UPDATE_RELAUNCH'

let pendingUpdate = null
let updateBusy = false

function releaseOrigin() {
  if (!serverURL) return ''
  try {
    const parsed = new URL(serverURL)
    if (parsed.protocol !== 'http:' && parsed.protocol !== 'https:') return ''
    return `${parsed.protocol}//${parsed.host}`
  } catch {
    return ''
  }
}

// 0.1.4 比 0.1.10 新：按点分段取数字比，不能按字符串比。
function isNewer(candidate, current) {
  const left = String(candidate).split('.').map((part) => Number.parseInt(part, 10) || 0)
  const right = String(current).split('.').map((part) => Number.parseInt(part, 10) || 0)
  for (let index = 0; index < Math.max(left.length, right.length); index += 1) {
    const a = left[index] || 0
    const b = right[index] || 0
    if (a !== b) return a > b
  }
  return false
}

async function checkUpdate() {
  if (!isWindows()) return { ok: false, error: '应用内更新目前只发 Windows 安装包' }
  const origin = releaseOrigin()
  if (!origin) return { ok: false, error: '还没拿到云端地址，等信风连上再检查' }
  const source = `${origin}/downloads/bridge.json`
  try {
    const response = await fetch(source, { headers: { 'cache-control': 'no-cache' } })
    if (!response.ok) throw new Error(`HTTP ${response.status}`)
    const manifest = await response.json()
    const artifact = String(manifest.artifact || '')
    // 文件名只认这一种形状：清单是云端下发的，不能拿它拼出别的地址或路径。
    const usable = /^[A-Za-z0-9][A-Za-z0-9._-]*\.exe$/.test(artifact) && Boolean(manifest.sha256)
    const current = app.getVersion()
    const available = usable && isNewer(manifest.version, current)
    pendingUpdate = available ? { ...manifest, artifact, origin } : null
    notify('bridge:update-progress', { phase: available ? 'available' : 'current', current, latest: String(manifest.version || '') })
    return {
      ok: true,
      current,
      latest: String(manifest.version || ''),
      available,
      bytes: Number(manifest.bytes) || 0,
      source,
    }
  } catch (error) {
    return { ok: false, error: `检查更新失败：${error.message}`, source }
  }
}

// 把安装包落到 userData/updates/ 下，边写边算 sha256：
// 校验不过就删掉，绝不留下一个"看起来下好了"的半成品。
async function downloadUpdate() {
  const info = pendingUpdate
  if (!info) return { ok: false, error: '请先检查更新' }
  if (updateBusy) return { ok: false, error: '正在下载，稍等一下' }
  updateBusy = true
  const dir = path.join(app.getPath('userData'), UPDATE_DIR)
  let handle = null
  try {
    fs.mkdirSync(dir, { recursive: true })
    for (const name of fs.readdirSync(dir)) fs.rmSync(path.join(dir, name), { force: true })
    const target = path.join(dir, info.artifact)
    const url = `${info.origin}/downloads/${info.artifact}`
    const response = await fetch(url, { headers: { 'cache-control': 'no-cache' } })
    if (!response.ok || !response.body) throw new Error(`HTTP ${response.status}`)
    const total = Number(response.headers.get('content-length')) || Number(info.bytes) || 0
    const digest = crypto.createHash('sha256')
    handle = fs.openSync(target, 'w')
    const reader = response.body.getReader()
    let received = 0
    let reported = 0
    for (;;) {
      const { done, value } = await reader.read()
      if (done) break
      fs.writeSync(handle, value)
      digest.update(value)
      received += value.length
      if (Date.now() - reported > UPDATE_PROGRESS_INTERVAL_MS) {
        reported = Date.now()
        notify('bridge:update-progress', { phase: 'download', received, total })
      }
    }
    fs.closeSync(handle)
    handle = null
    const sha256 = digest.digest('hex')
    if (sha256 !== String(info.sha256).toLowerCase()) {
      fs.rmSync(target, { force: true })
      throw new Error('安装包校验不过（sha256 不一致）')
    }
    const file = target
    pendingUpdate = { ...info, file }
    notify('bridge:update-progress', { phase: 'ready', file })
    return { ok: true, file }
  } catch (error) {
    if (handle !== null) fs.closeSync(handle)
    notify('bridge:update-progress', { phase: 'error', error: error.message })
    return { ok: false, error: error.message }
  } finally {
    updateBusy = false
  }
}

// 退出与安装之间只隔一个批处理，它只做三件事：等这个 PID 消失、静默跑安装器、把临时包和自己删掉。
// 只能用 cmd：detached 起不活 PowerShell（三种 stdio 组合实测一行都没执行），detached cmd 没问题。
// 而 cmd 找命令只看 cwd 和 PATH，应用被 Shell 拉起过一次，PATH 就排在 System32 前面，
// 裸 find 命中的是 GNU find——脚本会静默跑歪、安装器根本不启动（真踩过），所以外部工具全写绝对路径。
// 进程存活用 for /f 读 tasklist 的 CSV 第二列，比较留在 cmd 内置的 if 里，不再过 find。
// 安装包路径用 %~dp0 现算，批处理里不出现绝对路径，免得用户名是中文时被系统代码页读坏。
// 装完要自己把应用开回来：NSIS 只在非静默（或 --force-run）时才 runAfterFinish，实测 /S 不会开。
function installerScript(pid, artifact) {
  const system = '%SystemRoot%\\System32'
  const lines = [
    '@echo off',
    `set "TARGET=${Number(pid) || 0}"`,
    'set /a round=0',
    ':wait',
    'set "alive="',
    `for /f "tokens=2 delims=," %%p in ('${system}\\tasklist.exe /nh /fo csv /fi "PID eq %TARGET%"') do set "alive=%%~p"`,
    'if not "%alive%"=="%TARGET%" goto run',
    'set /a round+=1',
    // 一轮约一秒（ping -n 2），到点还退不干净就直接装，让 NSIS 自己去拦正在用的应用。
    `if %round% lss ${INSTALLER_WAIT_ROUNDS} (${system}\\ping.exe -n 2 127.0.0.1 >nul & goto wait)`,
    ':run',
    `start "" /wait "%~dp0${artifact}" /S`,
    `del "%~dp0${artifact}"`,
    // 路径靠环境变量传，不写进批处理正文：cmd 按系统代码页读文件，用户名是中文就会读坏，环境变量是 UTF-16。
    `if defined ${RELAUNCH_ENV} start "" "%${RELAUNCH_ENV}%"`,
    'del "%~f0"',
    '',
  ]
  return lines.join('\r\n')
}

function installUpdate() {
  const info = pendingUpdate
  if (!info || !info.file || !fs.existsSync(info.file)) {
    return { ok: false, error: '安装包还没下载好，请先点「下载并安装」' }
  }
  if (quitting) return { ok: false, error: '已经在退出了' }
  const script = path.join(path.dirname(info.file), 'finish-update.cmd')
  try {
    fs.writeFileSync(script, installerScript(process.pid, info.artifact))
    const child = spawn('cmd.exe', ['/c', script], {
      detached: true, stdio: 'ignore', windowsHide: true,
      env: { ...process.env, [RELAUNCH_ENV]: process.execPath },
    })
    child.unref()
  } catch (error) {
    return { ok: false, error: `启动安装失败：${error.message}` }
  }
  // 走的就是托盘「退出交我衡 · 信风」那条路：先让引擎收尾、任务取消并写上云，进程才结束。
  // 批处理等到这个 PID 消失才动手，所以覆盖文件时这台机器上没有正在用的信风。
  app.quit()
  return { ok: true }
}

function registerIpc() {
  ipcMain.handle('bridge:request', (_event, options) =>
    apiCall(options.method || 'GET', options.path || '/', options.body))

  ipcMain.handle('bridge:state', () => ({
    startupError,
    home: homeDir,
    version: app.getVersion(),
    engineVersion,
    platform: process.platform,
    running: Boolean(endpoint),
  }))

  ipcMain.handle('bridge:restart', async () => restartEngine())

  // 更新只有三步：问一版、下一份、装一次。装完由安装器把新版本拉起来。
  ipcMain.handle('bridge:update-check', async () => checkUpdate())
  ipcMain.handle('bridge:update-download', async () => downloadUpdate())
  ipcMain.handle('bridge:update-install', () => installUpdate())

  // 只允许打开信风自己报出来的位置：界面被 XSS 了也拿不到任意路径的打开权。
  ipcMain.handle('bridge:open-path', async (_event, target) => {
    if (typeof target !== 'string' || !target) return { ok: false, error: '路径是空的' }
    if (!isOpenable(target)) return { ok: false, error: '只允许打开信风报出来的目录与文件' }
    const message = await shell.openPath(target)
    return { ok: !message, error: message }
  })

  // 目录/文件选择走系统对话框：渲染层拿不到文件系统，只会收到用户挑中的那一个路径。
  ipcMain.handle('bridge:pick-dir', async (_event, defaultPath) => {
    const options = { title: '选择目录', properties: ['openDirectory', 'createDirectory'] }
    if (typeof defaultPath === 'string' && defaultPath.trim()) {
      options.defaultPath = defaultPath.trim()
    }
    const result = await dialog.showOpenDialog(win, options)
    if (result.canceled || result.filePaths.length === 0) return { ok: false, canceled: true }
    return { ok: true, path: result.filePaths[0] }
  })

  ipcMain.handle('bridge:pick-file', async (_event, defaultPath) => {
    const options = {
      title: '选择可执行文件',
      properties: ['openFile'],
      filters: [
        { name: '可执行文件', extensions: ['exe', 'cmd', 'bat', 'ps1', 'com'] },
        { name: '所有文件', extensions: ['*'] },
      ],
    }
    if (typeof defaultPath === 'string' && defaultPath.trim()) {
      options.defaultPath = defaultPath.trim()
    }
    const result = await dialog.showOpenDialog(win, options)
    if (result.canceled || result.filePaths.length === 0) return { ok: false, canceled: true }
    return { ok: true, path: result.filePaths[0] }
  })

  // CLI 登录是交互式流程，只能在真实终端里完成：这里只负责开一个独立的 cmd
  // 窗口跑对应 CLI，登录本身永远由用户自己做。名字走白名单，不接受任意命令。
  const LOGIN_CLIS = new Set(['codebuddy', 'claude', 'codex', 'gemini', 'qwen'])
  ipcMain.handle('bridge:open-cli-login', async (_event, cli) => {
    const name = typeof cli === 'string' && LOGIN_CLIS.has(cli) ? cli : 'codebuddy'
    if (!isWindows()) {
      return { ok: false, error: `自动打开登录终端暂只支持 Windows，请在终端手动运行 ${name}` }
    }
    try {
      const child = spawn('cmd.exe', ['/c', 'start', '', 'cmd', '/k', name], {
        detached: true, stdio: 'ignore', windowsHide: false,
      })
      child.unref()
      return { ok: true }
    } catch (error) {
      return { ok: false, error: error.message }
    }
  })

  // 自绘标题栏的窗口按钮：fire-and-forget 的 send，不产生任何需要回包的等待。
  ipcMain.on('win:minimize', () => {
    if (win && !win.isDestroyed()) win.minimize()
  })
  ipcMain.on('win:maximize', () => {
    if (!win || win.isDestroyed()) return
    if (win.isMaximized()) win.unmaximize()
    else win.maximize()
  })
  ipcMain.on('win:close', () => {
    if (win && !win.isDestroyed()) win.close()
  })
}

function buildMenu() {
  const template = [
    {
      label: '信风',
      submenu: [
        { label: '重启连通引擎', click: () => restartEngine() },
        { label: '打开数据目录', click: () => openHome() },
        { label: '退出交我衡 · 信风', accelerator: 'CommandOrControl+Q', click: () => app.quit() },
      ],
    },
    {
      label: '视图',
      submenu: [
        { role: 'reload', label: '重新加载界面' },
        { role: 'toggleDevTools', label: '开发者工具' },
        { role: 'resetZoom', label: '实际大小' },
        { role: 'zoomIn', label: '放大' },
        { role: 'zoomOut', label: '缩小' },
      ],
    },
    { label: '窗口', submenu: [{ role: 'minimize', label: '最小化' }] },
  ]
  Menu.setApplicationMenu(Menu.buildFromTemplate(template))
}

function openHome() {
  if (homeDir) shell.openPath(homeDir)
}

function showWindow() {
  if (!win || win.isDestroyed()) createWindow()
  if (win.isMinimized()) win.restore()
  win.show()
  win.focus()
}

function buildTray() {
  tray = new Tray(path.join(__dirname, 'assets', 'icon.ico'))
  tray.setToolTip('交我衡 · 双击打开，右键退出')
  tray.setContextMenu(Menu.buildFromTemplate([
    { label: '打开交我衡', click: showWindow },
    { type: 'separator' },
    { label: '退出交我衡 · 信风', click: () => app.quit() },
  ]))
  tray.on('double-click', showWindow)
}

function createWindow() {
  win = new BrowserWindow({
    // 小窗形态：像托盘助手一样常驻，不是全尺寸工作台。未配对时整窗就是登录页，
    // 配对后四页内容按窄窗重排（styles.css 的 560px 断点收成图标导航）。
    width: 460,
    height: 740,
    minWidth: 400,
    minHeight: 600,
    // Windows 原生标题栏（灰白系统框）与整套深绿界面不搭：无边框 + 自绘标题栏，
    // 拖拽与双击最大化交给渲染层的 -webkit-app-region，窗口按钮走 IPC 回主进程。
    frame: false,
    // 交我衡品牌方块（scripts/make_brand_assets.py 生成），任务栏/alt-tab 不再显示默认图标。
    icon: path.join(__dirname, 'assets', 'icon.ico'),
    backgroundColor: '#f8faf6',
    title: '交我衡 · 信风',
    show: false,
    webPreferences: {
      preload: path.join(__dirname, 'preload.cjs'),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
    },
  })
  win.once('ready-to-show', () => win.show())
  const hideToTray = (event) => {
    if (quitting) return
    event.preventDefault()
    win.hide()
  }
  win.on('close', hideToTray)
  win.on('minimize', hideToTray)
  const reportMaximized = () => notify('bridge:win-state', win.isMaximized())
  win.on('maximize', reportMaximized)
  win.on('unmaximize', reportMaximized)
  win.webContents.setWindowOpenHandler(() => ({ action: 'deny' }))
  win.webContents.on('did-finish-load', () => {
    reportMaximized()
    if (startupError) notify('bridge:engine-exit', { code: null, signal: null, error: startupError })
  })
  win.on('closed', () => {
    win = null
  })
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'))
}

// 单实例：第二个窗口只会带来两个抢同一份上行队列的信风。
// 调试/验收指定引擎数据目录时，同时隔离界面配置，避免抢到用户正在运行的窗口。
if (process.env.JIAWOHENG_BRIDGE_HOME) {
  app.setPath('userData', path.join(path.resolve(process.env.JIAWOHENG_BRIDGE_HOME), 'desktop-ui'))
}
if (!app.requestSingleInstanceLock()) {
  app.quit()
} else {
  app.on('second-instance', showWindow)
  app.on('activate', showWindow)

  app.whenReady().then(() => {
    if (isWindows()) app.setAppUserModelId('com.jiawoheng.desktop')
    buildMenu()
    buildTray()
    registerIpc()
    createWindow()
    startEngine().catch((error) => {
      startupError = error.message
      notify('bridge:engine-exit', { code: null, signal: null, error: error.message })
    })
    pumpEvents()
  })

  app.on('before-quit', (event) => {
    if (quitReady) return
    event.preventDefault()
    if (quitting) return
    quitting = true
    shutdownEngine().finally(() => {
      if (tray) tray.destroy()
      quitReady = true
      app.quit()
    })
  })
}
