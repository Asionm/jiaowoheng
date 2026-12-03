import 'package:flutter/services.dart';

import 'current_version.dart';

/// Android 端的版本与更新都走原生通道：版本号读 PackageManager，安装包由原生下载后调起系统安装器。
const MethodChannel _updater = MethodChannel('jiawoheng/updater');

Future<CurrentVersion?> loadCurrentVersion() async {
  try {
    final data = await _updater.invokeMethod('appVersion');
    if (data is Map) {
      return CurrentVersion(
        version: '${data['version']}',
        build: (data['build'] as num?)?.toInt(),
      );
    }
  } catch (_) {
    // 读不到（单测环境或通道未实现）就返回 null，页面显示「未知」。
  }
  return null;
}

/// 下载服务端安装包并调起系统安装器；失败抛出，由页面统一提示。
Future<void> installUpdate(Uri downloadUrl) => _updater.invokeMethod(
  'downloadAndInstall',
  {'url': downloadUrl.toString()},
);
