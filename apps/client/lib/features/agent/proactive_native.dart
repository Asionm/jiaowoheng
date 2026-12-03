import 'package:flutter/services.dart';

import '../../shared/api/client.dart';

const _channel = MethodChannel('jiawoheng/proactive');

/// 主动问询的时刻交付：Android 用系统闹钟 + 通知栏，Web 没有后台能力时什么都不做。
/// 返回通知栏到底能不能送达（null = 这个平台没有系统通道），只用于如实说明，不改变问询本身。
Future<bool?> applyInitiative(Initiative? value) async {
  final reminders = <Map<String, Object?>>[
    for (final item in [...?value?.plan, ...?value?.upcoming])
      if (item.status == 'pending')
        {
          'id': item.id,
          'question': item.question,
          'at': DateTime.parse(item.planned_at).toUtc().millisecondsSinceEpoch,
        },
  ];
  try {
    final result = await _channel.invokeMethod<Map<Object?, Object?>>('apply', {
      'reminders': reminders,
    });
    final allowed = result?['notifications'];
    return allowed is bool ? allowed : null;
  } catch (_) {
    // 通知只是应用外的入口，投递失败（含测试环境没有插件）不能影响主页问询本身。
    return null;
  }
}

/// 取回并清空"由通知打开"的那条问询；下一次进入应用时才有值。
Future<String?> takePendingInquiry() async {
  try {
    return await _channel.invokeMethod<String>('takePendingInquiry');
  } catch (_) {
    return null;
  }
}
