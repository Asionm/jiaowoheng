import '../../shared/api/client.dart';

/// 「关于交我衡」数据源：服务端发布清单（功能介绍、更新日志、最新版本与下载地址）。
/// 内容随服务端文件热更新，客户端每次打开页面都读最新的一份。
class AboutApi {
  AboutApi(this.client);
  final ApiClient client;

  Future<AboutAppInfo> info() async =>
      AboutAppInfo.fromJson(await client.object('/about/app'));

  /// 相对下载地址按当前服务器解析成完整地址。
  Uri resolveDownload(String downloadUrl) =>
      Uri.parse(client.baseUrl).resolve(downloadUrl);
}
