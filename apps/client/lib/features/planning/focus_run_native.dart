import 'dart:convert';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';

/// 正在跑的专注记录（native 端）：应用被系统回收后仍能接回剩余时间。
/// 三个函数都不往外抛：存不下只代表这次刷新接不回来，不该打断计时或启动。
const _focusRunKey = 'focus-run';

Future<void> saveFocusRun(Map<String, dynamic> run) async {
  try {
    await const FlutterSecureStorage().write(
      key: _focusRunKey,
      value: jsonEncode(run),
    );
  } catch (_) {
    // 忽略，见文件说明。
  }
}

Future<Map<String, dynamic>?> readFocusRun() async {
  String? raw;
  try {
    raw = await const FlutterSecureStorage().read(key: _focusRunKey);
  } catch (_) {
    return null;
  }
  if (raw == null) return null;
  try {
    return jsonDecode(raw) as Map<String, dynamic>;
  } on FormatException {
    return null;
  } on TypeError {
    return null;
  }
}

Future<void> clearFocusRun() async {
  try {
    await const FlutterSecureStorage().delete(key: _focusRunKey);
  } catch (_) {
    // 忽略，见文件说明。
  }
}
