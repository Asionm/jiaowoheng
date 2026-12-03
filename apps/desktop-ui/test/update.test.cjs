// 应用内更新的判定测试：比版本、认文件名、拼批处理——这三处一旦错了，
// 要么把旧包当新包装，要么在被污染过的清单面前去下不该下的东西。
const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { EventEmitter } = require('node:events')

function shell(current, manifest) {
  const app = new EventEmitter()
  app.requestSingleInstanceLock = () => true
  app.whenReady = () => ({ then() {} })
  app.getVersion = () => current
  app.quit = () => {}
  const electron = {
    app,
    BrowserWindow: class { constructor() { this.webContents = new EventEmitter() } },
    Tray: EventEmitter,
    Menu: { buildFromTemplate: (v) => v },
    ipcMain: { handle() {}, on() {} },
    shell: {}, dialog: {},
  }
  const calls = []
  const context = vm.createContext({
    require: (name) => (name === 'electron' ? electron : require(name)),
    process: { platform: 'win32', env: {}, pid: 4321 },
    __dirname: path.resolve(__dirname, '..'),
    URL, setTimeout, clearTimeout, console,
    fetch: async (url) => {
      calls.push(url)
      if (String(url).endsWith('bridge.json')) {
        if (manifest instanceof Error) throw manifest
        return { ok: true, status: 200, json: async () => manifest }
      }
      throw new Error('不该在这一步下载')
    },
  })
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../main.cjs'), 'utf8'), context)
  vm.runInContext('serverURL = "http://localhost:5174/api/v1"', context)
  return { context, calls }
}

const call = (context, name) => vm.runInContext(`${name}()`, context)

test('点分段比版本：0.1.10 比 0.1.9 新，相等不算新', () => {
  const { context } = shell('0.1.9', {})
  const isNewer = (a, b) => vm.runInContext(`isNewer(${JSON.stringify(a)}, ${JSON.stringify(b)})`, context)
  assert.equal(isNewer('0.1.10', '0.1.9'), true)
  assert.equal(isNewer('0.1.9', '0.1.10'), false)
  assert.equal(isNewer('0.1.4', '0.1.4'), false)
  assert.equal(isNewer('0.2', '0.1.9'), true)
})

test('清单里的文件名只认单个 exe，路径分隔与上级目录一律拒', async () => {
  const good = { version: '0.1.5', artifact: 'jiawoheng-bridge-windows.exe', sha256: 'a'.repeat(64), bytes: 1 }
  const { context } = shell('0.1.4', good)
  assert.equal((await call(context, 'checkUpdate')).available, true)
  for (const artifact of ['../../etc/passwd', 'a\\b.exe', 'setup.bat', '']) {
    const { context } = shell('0.1.4', { ...good, artifact })
    const result = await call(context, 'checkUpdate')
    assert.equal(result.available, false, artifact)
  }
})

test('更新包只从引擎报出的云端地址取，不带 /api/v1 前缀', async () => {
  const { context, calls } = shell('0.1.4', {
    version: '0.1.5', artifact: 'jiawoheng-bridge-windows.exe', sha256: 'a'.repeat(64), bytes: 1,
  })
  const result = await call(context, 'checkUpdate')
  assert.equal(result.ok, true)
  assert.equal(calls[0], 'http://localhost:5174/downloads/bridge.json')
  assert.match(result.source, /^http:\/\/localhost:5174\/downloads\/bridge\.json$/)
})

const ARTIFACT = 'jiawoheng-bridge-windows.exe'

test('批处理先等本进程退出，再静默装、清临时包、删自己', () => {
  const { context } = shell('0.1.4', {})
  const script = vm.runInContext(`installerScript(4321, ${JSON.stringify(ARTIFACT)})`, context)
  assert.ok(script.includes('"PID eq %TARGET%"'), '要按 PID 查进程')
  assert.ok(script.includes('if not "%alive%"=="%TARGET%" goto run'), '进程还在就继续等')
  assert.ok(script.includes(`start "" /wait "%~dp0${ARTIFACT}" /S`))
  assert.ok(script.includes(`del "%~dp0${ARTIFACT}"`), '装完要清掉这份 100 多兆的临时包')
  // NSIS 静默装不会自己开回应用（实测两次），所以脚本自己开，路径只从环境变量来。
  assert.ok(script.includes('if defined JIAWOHENG_UPDATE_RELAUNCH start "" "%JIAWOHENG_UPDATE_RELAUNCH%"'))
  assert.ok(script.includes('del "%~f0"'), '批处理要把自己删掉')
  assert.doesNotMatch(script, /[A-Za-z]:[\\/]/, '批处理里不该出现盘符路径')
})

// cmd 找命令只看 cwd 和 PATH：应用被 Shell 拉起过一次，PATH 就排在 System32 前面，
// 裸 find 命中的是 GNU find，脚本静默跑歪、安装器根本不启动。真实踩过，所以钉住。
test('批处理的外部工具全走 System32，进程判断不借道 find', () => {
  const { context } = shell('0.1.4', {})
  const script = vm.runInContext(`installerScript(4321, ${JSON.stringify(ARTIFACT)})`, context)
  for (const tool of ['tasklist.exe', 'ping.exe']) {
    const quoted = script.includes(`"%SystemRoot%\\System32\\${tool}`)
    const prefixed = script.includes(`%SystemRoot%\\System32\\${tool}`)
    assert.ok(prefixed && !quoted, `${tool} 要用绝对路径且不加引号`)
  }
  assert.ok(!script.includes('find'), '不用 find 匹配 PID：转义那对引号在 cmd 里会跑歪')
})

test('批处理的 PID 只认数字，不原样拼进去', () => {
  const { context } = shell('0.1.4', {})
  const script = vm.runInContext(`installerScript("1 & del C:\\\\*", ${JSON.stringify(ARTIFACT)})`, context)
  assert.ok(script.includes('set "TARGET=0"'), script.split('\r\n')[1])
  assert.ok(!script.includes('del C:'), 'PID 后面不能跟着别的命令')
})
