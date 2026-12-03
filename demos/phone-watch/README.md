# 手机与手表演示素材

手机和 OPPO Watch 2 安装同一个 Android APK。应用根据 Android 手表设备标记及逻辑屏幕尺寸自动选择界面。HTML 在两个尺寸容器中嵌入同一个正式 Flutter Web 应用，不再维护独立的待办模拟界面。

本目录为用户自用的本地演示素材，不部署到正式服务器。`phone-watch-preview.html` 和 `recording-todo-demo.html` 已从线上撤下；发布脚本从 `dist/web` 排除这两个文件。本地入口、源HTML和截图保留。

## 项目录音待办入口

[首页堆叠与生活碎片](http://127.0.0.1:18087/phone-watch-preview.html?sample=home) 使用同一个Flutter项目，手机打开Agent首页，手表保留计划。左右滑动或点卡片下方的前后按钮，切到生活碎片，可播放与直接转写。后层显示经过高斯模糊的真实卡片，切到前景时逐渐清晰，长拖与中途反向拖动继续跟随指针，拖动只更新缓存内容的图层变换。点击「新增录音样例」开始一份新的共享模拟状态。

启动项目 Web 与 API 后，访问 [录音待办](http://127.0.0.1:18087/recording-todo-demo.html)。此入口转到 `phone-watch-preview.html?sample=recording`，使用原有 Agent／计划／健康／我的导航、图标和播放器；录音与计划数据在本机模拟。手机直接打开「计划 → 全部待办」，手表直接打开计划。

演示壳使用公开的随机账号 `demo_005` 登录原应用。录音入口在 iframe URL 中显式设置 `demo=recording`，启用项目内 `features/life_capture/recording_demo.dart` 的合成待办、录音元数据与固定转写样例。该模式不调用生活碎片或计划接口，不写入服务器；其他栏目的原有接口和导航照常使用。普通入口不启用模拟适配，不会自动将接口错误伪装成样例。

播放由项目内录音附件组件完成，4.04秒英文合成语音来自 Flutter 资源。点击转写直接显示带标识的中文模拟文字，不弹确认框，不读取或上传音频。完成、重要与标题编辑只改变本机模拟状态；浏览器两侧共享本地模拟存储，刷新后可恢复，重新载入时可同步查看。点击「新增录音样例」开始一份新的模拟状态，方便反复体验。该入口以录音附件交互为验收范围，清单创建、子步骤写入与专注提交等操作提示返回正常入口，不会向服务器提交样例。

全部录音数据明确标为模拟，在首页生活碎片卡与原有计划待办中展示同一份样例，不增加独立生活记录页面。网页不读取麦克风或心率。实际ASR与OPPO实表联调仍未完成。

## 构建与访问

仅在本地演示环境中，构建 Flutter Web、初始化随机演示库且 API 可访问后，将这两个文件复制到本地 Web 静态根目录：

```powershell
Copy-Item demos/phone-watch/index.html apps/client/build/web/phone-watch-preview.html -Force
Copy-Item demos/phone-watch/recording-todo-demo.html apps/client/build/web/recording-todo-demo.html -Force
```

Web 重建会清理构建目录，需重新复制。页面要求同源 `/api/v1` 可用；当前本机服务为 `http://127.0.0.1:18087`。人工打包本地构建目录时同样排除上述两个HTML，不上传正式服务器。随机库说明见 [画像与推荐](../../docs/tasks/portrait-recommendations.md)。

常规 [手机与手表预览](http://127.0.0.1:18087/phone-watch-preview.html) 仍默认打开原有首页，两侧可操作和滚动，42mm／46mm 按钮改变手表窗口尺寸。通过本地文件打开 `index.html` 仅展示内嵌静态截图；`recording-todo-demo.html` 仅提供服务链接，不支持离线模拟业务。

## 文件

- `index.html`：嵌入真实应用的预览壳，选择本机模拟模式并保留离线截图。
- `home-card-stack-overview.jpg`：0.1.13前景清晰、后层高斯模糊的真实卡片。
- `home-life-fragment-before.jpg`、`home-life-fragment.jpg`：0.1.12首页模拟生活碎片的转写前后截图，早于后层模糊调整。
- `card-real-drag.jpg`：0.1.13按住拖过半张时露出下一张经过模糊的真实卡片。
- `card-motion-performance.json`：0.1.12同一浏览器4次拖动的修复前后统计，早于后层模糊；仅代表本机Web样本，非Android帧率。
- `recording-todo-demo.html`：项目入口跳转，不实现另一套导航或业务。
- `recording-html-preview.jpg`：当前实际项目的录音待办截图。
- `preview.jpg`：手机与手表布局截图，可用于PPT与文档。
- `home-life-plan.jpg`、`recording-todo-before.jpg`：沿用路径的历史录音待办素材。
- `life-capture.jpg`：已移除的历史独立记录页面，仅归档。

原有设置中的模拟入口也可添加普通录音待办。真实音频留在原手表，其他设备只同步文字，模拟资源有独立标识。平台与验证边界见 [手表适配](../../docs/tasks/oppo-watch2-layout.md)、[待办录音](../../docs/tasks/watch-life-capture.md)。
