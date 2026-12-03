# 2026-11-22 服务器更新

状态：主站与APK 0.1.13已部署并校验。演示文件最初随包上传；用户明确演示网页仅供自己本地使用后，已从服务器撤下两个HTML，保留本地演示。额外的登录兼容补丁未上线，已取消。APK按用户指示采用本次新构建，不再追查旧签名。

## 实际检查

- 目标：`localhost:5174`，仓库 `/opt/jiaowoheng/jiaowoheng`。
- 服务器代码为 `40d1bd60eea14574f207f2a0d7d266b2eaad68f0`，工作区干净，是本次main代码的祖先，可以快进更新。
- API、worker、数据库、Web容器均健康；迁移容器退出码为0。
- 服务器现有APK为0.1.5（build 6），发布清单也为0.1.5。Web与APK需要分别上传更新，单独拉代码不会替换APK。

## 已确认并执行的部署范围

1. 备份旧Web、旧APK、外部发布清单和当前提交号，再将服务器仓库快进到本次main。
2. 上传本机构建的正式Flutter Web。最初随包上传的手机／手表HTML预览已按用户后续指示撤下，仅本地保留。客户端内容包括原有四栏导航修复、本机模拟录音与直接转写、首页通用真实卡片堆叠、连续拖动及后层高斯模糊。生活碎片仍使用明确标注的模拟数据。
3. 更新 `downloads/jiawoheng.apk` 为0.1.13（build 14），同时更新校验清单及 `downloads/app_release.json`，使「关于」页显示相同版本及下载地址。APK上传完成且校验成功后才切换发布清单。
4. 仅重新创建Web容器以刷新静态目录挂载，可能短暂影响网页访问。API、worker与数据库不重启；无数据库迁移、无新依赖，无需修改 `.env`、端口、模型配置或账号数据。
5. 检查网页和预览入口、API就绪状态、关于页版本、APK完整下载校验及不存在安装包的404；保留本轮备份用于回退。

## 已准备的本地产物

- Web：`apps/client/build/web/`，正式release构建通过；HTML内嵌截图同步为后层模糊效果。
- APK：`downloads/jiawoheng.apk` 与 `dist/android/jiawoheng.apk`，0.1.13+14，50,044,612字节，ARMv7／ARM64，最低API24、目标API36，v2签名校验通过。SHA256：`0d44c700bff7af22bc63ef4ff35838a90ded311194c778bb8584f29b37374115`。
- 发布清单源：`apps/api/app/modules/about/content/app_release.json`，latest_version为0.1.13。
- 8项受影响Flutter测试通过，分析无问题，架构与HTML脚本检查通过；实际浏览器已验证后层模糊、前景清晰、长距离与反向拖动，控制台无错误。此前0.1.12的全量147项已通过，未将该历史全量结果描述为本次重跑。

当前尚未安装到Android手机或OPPO Watch 2实表，Web小屏预览不代替硬件验收。

## 线上验证与回退

- 服务器仓库快进至 `48a0e8828dfc2a34841849668bf695fcf2393eea`，仅重新创建 `mobile-web` 容器；API、worker、数据库容器ID与部署前一致且健康，`.env`校验和一致。
- 旧Web、APK、发布／校验清单、提交号与容器ID保存在 `/opt/jiaowoheng/backups/card-blur-20261122T085245Z/`。该时间戳为UTC。
- 外部访问主站、两个HTML入口、关于接口均为200；版本提示为0.1.13；不存在的APK返回404。
- 外部完整下载APK为50,044,612字节，SHA256与本地产物一致；响应类型为Android安装包。外部下载 `main.dart.js` 的SHA256为 `f7ebb63b23ec1ec7d5c0acf6dbbf8cfa9cd78012305e884a71ac72c64badff2b`，与本机构建一致。
- 实际浏览器主站加载成功；没有使用生产账号读写数据。最初上传的演示HTML自动登录随机账号返回401，该现象不代表主站API故障；未据此创建或修改账号。

## 演示文件撤下

服务器的 `phone-watch-preview.html` 和 `recording-todo-demo.html` 已移动到上述备份目录的 `withdrawn-private-preview/`，不在Web根目录内。未重启服务、未改Nginx配置、未改数据库。旧地址按现有SPA规则回到正式应用，不再提供演示页面；主站JS和APK校验和不变。本地源HTML、服务入口及截图保留，未上线的登录兼容补丁取消，发布脚本排除这两个HTML。
