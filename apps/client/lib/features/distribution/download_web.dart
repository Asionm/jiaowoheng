import 'dart:js_interop';

import 'package:web/web.dart' as web;

/// 同源静态产物下载：先 HEAD 探测，防止未部署产物时把 SPA 的 index.html
/// 当成安装包下载。Web 上真实下载，其它平台走 download_native.dart 的空实现。
Future<void> downloadArtifact(String path, String saveAs) async {
  final url = Uri.base.resolve(path).toString();
  final response = await web.window
      .fetch(url.toJS, web.RequestInit(method: 'HEAD'))
      .toDart;
  final contentType = response.headers.get('content-type') ?? '';
  if (!response.ok || contentType.contains('text/html')) {
    throw StateError('$path is unavailable');
  }
  final link = web.HTMLAnchorElement()
    ..href = url
    ..download = saveAs;
  web.document.body!.append(link);
  link.click();
  link.remove();
}

Future<void> downloadAndroid() =>
    downloadArtifact('/downloads/jiawoheng.apk', 'jiawoheng.apk');

/// 桌面连通器（Windows）：单个 EXE，包含图形界面及连通引擎。
Future<void> downloadWindowsBridge() => downloadArtifact(
  '/downloads/jiawoheng-bridge-windows.exe',
  'jiawoheng-bridge-windows.exe',
);
