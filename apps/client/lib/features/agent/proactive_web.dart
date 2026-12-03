import '../../shared/api/client.dart';

/// 浏览器没有后台闹钟与系统通知授权，主动性只在应用内体现，不做任何承诺。
/// 返回 null 表示"这个平台没有系统通道"，主页因此不会提示未授权。
Future<bool?> applyInitiative(Initiative? value) async => null;

Future<String?> takePendingInquiry() async => null;
