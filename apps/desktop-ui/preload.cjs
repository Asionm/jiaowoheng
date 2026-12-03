// 渲染进程能用的全部能力，只有这几个方法。
//
// 令牌、端口、HTTP 细节都留在主进程：这里挂上去的每个函数都只是"请主进程替我跑一次控制口调用"。
// sandbox: true 下 preload 拿不到 require 之外的 Node 能力，因此 contextBridge 是唯一出口。
const { contextBridge, ipcRenderer } = require('electron')

// pick 决定这条消息要不要给这个订阅者，顺便把要交给它的那一段拆出来：
// 界面拿到的是事件本身的内容，而不是 {name, payload} 这层包装。
function on(channel, pick, handler) {
  if (typeof handler !== 'function') return () => {}
  const wrapped = (_event, raw) => {
    const value = pick ? pick(raw) : raw
    if (value !== undefined && value !== null) handler(value)
  }
  ipcRenderer.on(channel, wrapped)
  return () => ipcRenderer.removeListener(channel, wrapped)
}

const eventNamed = (name) => (event) => (event && event.name === name ? event.payload : null)

contextBridge.exposeInMainWorld('bridge', {
  request: (method, target, body) =>
    ipcRenderer.invoke('bridge:request', { method, path: target, body }),

  state: () => ipcRenderer.invoke('bridge:state'),

  restart: () => ipcRenderer.invoke('bridge:restart'),

  openPath: (target) => ipcRenderer.invoke('bridge:open-path', target),

  // 系统目录/文件选择：主进程弹原生对话框，回包只有用户挑中的那一个路径。
  pickDirectory: (defaultPath) => ipcRenderer.invoke('bridge:pick-dir', defaultPath),

  pickFile: (defaultPath) => ipcRenderer.invoke('bridge:pick-file', defaultPath),

  // CLI 还没登录时：开一个独立终端让用户自己登录（这一步无法代劳）。
  openCliLogin: (cli) => ipcRenderer.invoke('bridge:open-cli-login', cli),

  // 应用内更新：界面只发指令、只看进度，下载地址与文件都留在主进程。
  checkUpdate: () => ipcRenderer.invoke('bridge:update-check'),

  downloadUpdate: () => ipcRenderer.invoke('bridge:update-download'),

  installUpdate: () => ipcRenderer.invoke('bridge:update-install'),

  onUpdateProgress: (handler) => on('bridge:update-progress', null, handler),

  // 自绘标题栏的窗口按钮：无回包，点了就生效；最大化状态变化由主进程推送。
  win: {
    minimize: () => ipcRenderer.send('win:minimize'),
    toggleMaximize: () => ipcRenderer.send('win:maximize'),
    close: () => ipcRenderer.send('win:close'),
    onMaximizeChange: (handler) => on('bridge:win-state', null, handler),
  },

  // 快照与活动共用一条 SSE：主进程负责重连，界面只按事件名订阅自己要的那一类。
  onSnapshot: (handler) => on('bridge:event', eventNamed('snapshot'), handler),

  onActivity: (handler) => on('bridge:event', eventNamed('activity'), handler),

  onStream: (handler) => on('bridge:stream', null, handler),

  onEngineExit: (handler) => on('bridge:engine-exit', null, handler),
})
