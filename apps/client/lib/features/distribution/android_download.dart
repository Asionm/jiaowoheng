import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import '../../shared/ui/components.dart';
import 'download_native.dart' if (dart.library.js_interop) 'download_web.dart';

/// Web 上的安装入口；Android 应用内不展示自身安装包下载。
class AndroidDownload extends StatefulWidget {
  const AndroidDownload({super.key});

  @override
  State<AndroidDownload> createState() => _AndroidDownloadState();
}

class _AndroidDownloadState extends State<AndroidDownload> {
  bool _busy = false;

  Future<void> _download() async {
    setState(() => _busy = true);
    try {
      await downloadAndroid();
    } catch (_) {
      if (mounted) notify(context, '安装包暂时无法下载，请稍后重试');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) {
    if (!kIsWeb) return const SizedBox.shrink();
    return Column(
      children: [
        TextButton.icon(
          onPressed: _busy ? null : _download,
          icon: const Icon(Icons.android, size: 20),
          label: Text(_busy ? '正在准备下载…' : '下载 Android 安装包'),
        ),
        const Text(
          'Android 7.0 及以上 · 下载后打开 APK 安装',
          textAlign: TextAlign.center,
          style: TextStyle(fontSize: 12, color: muted, height: 1.6),
        ),
      ],
    );
  }
}
