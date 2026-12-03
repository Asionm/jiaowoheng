# ADR 0002：Android 与 Web 使用 Flutter 客户端

状态：采用。日期：2026-11-17。

用户要求交付真正可在手机使用的应用，Android 与 Web 均需支持，iPhone 暂不考虑。
此前 React 页面混入了原型展示容器，不符合手机端产品目标。

采用 `apps/client` Flutter 工程，共享 Android 与 Web 界面、导航及 feature 代码。
沿用 V8 产品设计，移除展示外壳；保留 FastAPI、PostgreSQL、API 契约和统一业务能力。
现有 React 页面暂保留为迁移参考，不再作为手机应用交付证明。

Android 通过安全存储持久化来源隔离的会话 Cookie/CSRF，Web 沿用浏览器同源 Cookie。
不创建第二套身份体系或业务规则；Dart 响应模型从已有 OpenAPI 生成。

应用边界沿用 app / features / shared，跨 feature 只从 `public.dart` 导入。
Flutter 依赖使用 pubspec.yaml 与 pubspec.lock；原 React 的 npm 锁文件及后端 requirements 保持各自用途。

首批迁移已有真实接口能力；健康录入、完整日历、照片、真实模型及提醒等不能因增加移动端而视为已实现。
验收分别记录静态检查、Widget 测试、Web 与 APK 构建、后端联调及真机测试，不能相互替代。
