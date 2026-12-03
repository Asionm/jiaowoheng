const { test } = require('node:test')
const assert = require('node:assert/strict')
const fs = require('node:fs')
const path = require('node:path')
const vm = require('node:vm')
const { EventEmitter } = require('node:events')

function desktop() {
  const windows = []
  const app = new EventEmitter()
  app.requestSingleInstanceLock = () => true
  app.whenReady = () => ({ then() {} })
  app.quit = () => {
    const event = { prevented: false, preventDefault() { this.prevented = true } }
    app.emit('before-quit', event)
    if (!event.prevented) windows.forEach((w) => w.close())
  }
  class Window extends EventEmitter {
    constructor() {
      super(); windows.push(this); this.visible = true; this.destroyed = false
      this.webContents = new EventEmitter()
      this.webContents.setWindowOpenHandler = () => {}
    }
    loadFile() {}
    isDestroyed() { return this.destroyed }
    isMinimized() { return false }
    show() { this.visible = true }
    hide() { this.visible = false }
    focus() { this.focused = true }
    close() {
      const event = { prevented: false, preventDefault() { this.prevented = true } }
      this.emit('close', event)
      if (!event.prevented) { this.destroyed = true; this.emit('closed') }
    }
  }
  class Tray extends EventEmitter {
    setToolTip() {}
    setContextMenu(menu) { this.menu = menu }
    destroy() { this.destroyed = true }
  }
  const electron = { app, BrowserWindow: Window, Tray, Menu: { buildFromTemplate: (v) => v } }
  const context = vm.createContext({
    require: (name) => name === 'electron' ? electron : require(name),
    process: { platform: 'win32', env: {} }, __dirname: path.resolve(__dirname, '..'),
    setTimeout, clearTimeout, shutdownCalls: 0,
  })
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../main.cjs'), 'utf8'), context)
  vm.runInContext('shutdownEngine = async () => { shutdownCalls++ }; buildTray(); createWindow()', context)
  return { context, app, window: windows[0], tray: vm.runInContext('tray', context) }
}

test('closing and minimizing hide the window while retaining the engine', () => {
  const { window, context, tray } = desktop()
  window.close()
  assert.equal(window.visible, false)
  assert.equal(window.destroyed, false)
  assert.equal(context.shutdownCalls, 0)
  tray.emit('double-click')
  assert.equal(window.visible, true)
  let prevented = false
  window.emit('minimize', { preventDefault() { prevented = true } })
  assert.equal(prevented, true)
  assert.equal(window.visible, false)
})

test('second launch restores the hidden window', () => {
  const { window, app } = desktop()
  window.close(); app.emit('second-instance')
  assert.equal(window.visible, true)
  assert.equal(window.focused, true)
})

test('explicit tray exit waits for engine shutdown and exits once', async () => {
  const { window, context, tray } = desktop()
  tray.menu.find((item) => item.label === '退出交我衡 · 信风').click()
  await new Promise((resolve) => setImmediate(resolve))
  assert.equal(context.shutdownCalls, 1)
  assert.equal(tray.destroyed, true)
  assert.equal(window.destroyed, true)
})
