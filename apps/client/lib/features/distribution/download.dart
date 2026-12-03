// 下载入口的条件导出：Web 走真实下载（download_web.dart），其它平台是空实现。
export 'download_native.dart' if (dart.library.js_interop) 'download_web.dart';
