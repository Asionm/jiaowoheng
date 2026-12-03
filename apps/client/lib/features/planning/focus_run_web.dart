import 'dart:convert';

import 'package:web/web.dart' as web;

/// 正在跑的专注记录（web 端）。
///
/// 用 sessionStorage 而不是 localStorage：刷新页面记录还在，关掉标签就一起消失。
/// 关标签是一次真实的放弃，下次打开不能再把它补记成一段完成过的专注。
/// 三个函数都不往外抛：浏览器禁用站点数据时只丢掉恢复能力，不打断计时或启动。
const _focusRunKey = 'focus-run';

web.Storage? get _store {
  try {
    return web.window.sessionStorage;
  } catch (_) {
    return null;
  }
}

Future<void> saveFocusRun(Map<String, dynamic> run) async {
  try {
    _store?.setItem(_focusRunKey, jsonEncode(run));
  } catch (_) {
    // 配额用尽或被策略拒绝，忽略。
  }
}

Future<Map<String, dynamic>?> readFocusRun() async {
  String? raw;
  try {
    raw = _store?.getItem(_focusRunKey);
  } catch (_) {
    return null;
  }
  if (raw == null || raw.isEmpty) return null;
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
    _store?.removeItem(_focusRunKey);
  } catch (_) {
    // 忽略，见文件说明。
  }
}
