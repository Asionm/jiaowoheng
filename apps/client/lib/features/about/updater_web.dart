import 'dart:convert';
import 'dart:js_interop';

import 'package:web/web.dart' as web;

import 'current_version.dart';

/// Web 端没有应用内安装：新版本随页面资源一起发布，刷新页面即为热更新。
/// 本地版本读 flutter build web 生成的 version.json，读不到就如实显示「未知」。
Future<CurrentVersion?> loadCurrentVersion() async {
  try {
    final url = Uri.base.resolve('version.json').toString();
    final response = await web.window.fetch(url.toJS).toDart;
    if (!response.ok) return null;
    final text = (await response.text().toDart).toDart;
    final data = jsonDecode(text);
    if (data is Map) {
      // flutter build web 生成的字段名是 version / build_number；
      // 兼容 appVersion / buildNumber 旧写法，读不到就如实显示「未知」。
      return CurrentVersion(
        version: '${data['version'] ?? data['appVersion'] ?? ''}',
        build: int.tryParse(
          '${data['build_number'] ?? data['buildNumber'] ?? ''}',
        ),
      );
    }
  } catch (error) {
    // 读不到版本号如实显示「未知」，但把原因留痕到控制台便于排查。
    web.console.error('loadCurrentVersion failed: $error'.toJS);
    return null;
  }
  return null;
}

Future<void> installUpdate(Uri downloadUrl) async {
  web.window.location.reload();
}
