const path = require('node:path')

const appDirectory = process.env.JWH_APP_STAGE || __dirname
module.exports = {
  appId: 'com.jiawoheng.desktop',
  productName: '交我衡桌面助手',
  executableName: 'jiawoheng-desktop',
  directories: {
    app: appDirectory,
    output: process.env.JWH_DESKTOP_OUTPUT || path.join(__dirname, '../../dist/desktop'),
  },
  electronDist: path.join(__dirname, 'node_modules/electron/dist'),
  electronVersion: require('electron/package.json').version,
  npmRebuild: false,
  asar: true,
  files: ['main.cjs', 'preload.cjs', 'renderer/**/*', 'assets/icon.ico', 'assets/icon.png', 'package.json'],
  extraResources: [
    { from: process.env.JWH_ENGINE_BINARY || path.join(__dirname, '../desktop-bridge/bin/bridge.exe'), to: 'bridge.exe' },
  ],
  win: {
    target: [{ target: 'nsis', arch: ['x64'] }],
    icon: path.join(appDirectory, 'assets/icon.ico'),
    // 换 NSIS 也保留这个名字：官网、下载页、打包脚本与分发文档都指着它。
    artifactName: 'jiawoheng-bridge-windows.exe',
    // 保留图标与版本资源编辑；比赛包暂不配置代码签名。
    signExecutable: false,
  },
  nsis: {
    // 一键装到当前用户目录：不弹向导、不选目录、不要 UAC，装完自动重新打开。
    // 提权由 perMachine/allowElevation 决定，NSIS 没有 requestExecutionLevel 这一项。
    oneClick: true,
    perMachine: false,
    allowElevation: false,
    runAfterFinish: true,
    // 卸载时留着 config.toml 与绑定：重装不该把这台电脑已经配好的东西清光。
    deleteAppDataOnUninstall: false,
    artifactName: 'jiawoheng-bridge-windows.exe',
  },
}
