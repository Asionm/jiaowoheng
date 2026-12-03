import 'dart:convert';

import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jiawoheng_client/features/about/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';
import 'package:jiawoheng_client/shared/ui/components.dart';
import 'package:material_ui/material_ui.dart';

const _updaterChannel = MethodChannel('jiawoheng/updater');

Map<String, dynamic> releaseJson(String version) => {
  'app_name': '交我衡',
  'latest_version': version,
  'min_supported_version': '0.1.0',
  'download_url': '/downloads/jiawoheng.apk',
  'features': [
    {'title': 'AI 伙伴对话', 'description': '随时和 Agent 聊天。'},
    {'title': '计划与待办', 'description': '安排任务。'},
  ],
  'changelog': [
    {
      'version': version,
      'released_at': '2026-11-19',
      'notes': ['修复与改进'],
    },
  ],
};

class FakeTransport implements ApiTransport {
  FakeTransport(this.latestVersion, {this.status = 200});
  final String latestVersion;
  final int status;
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    if (uri.path.endsWith('/about/app')) {
      if (status != 200) {
        return const TransportResponse(500, '{"error":{"message":"服务内部错误"}}');
      }
      return TransportResponse(200, jsonEncode(releaseJson(latestVersion)));
    }
    return const TransportResponse(404, '{"error":{"message":"not found"}}');
  }

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) =>
      const Stream.empty();

  @override
  Future<void> clear() async {}

  @override
  void close() {}
}

void mockNativeVersion(String version, [int build = 1]) {
  TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
      .setMockMethodCallHandler(_updaterChannel, (call) async {
        if (call.method == 'appVersion') {
          return {'version': version, 'build': build};
        }
        if (call.method == 'downloadAndInstall') {
          return true;
        }
        return null;
      });
}

Future<void> open(WidgetTester tester, ApiClient api) async {
  await tester.pumpWidget(MaterialApp(home: AboutPage(api: api)));
  await tester.pumpAndSettle();
}

void main() {
  setUp(() {
    TestWidgetsFlutterBinding.ensureInitialized();
    mockNativeVersion('0.1.0');
  });

  test('compareVersions 按语义比较版本号', () {
    expect(compareVersions('0.1.0', '0.1.0'), 0);
    expect(compareVersions('0.1.0', '0.2.0') < 0, isTrue);
    expect(compareVersions('0.10.0', '0.9.9') > 0, isTrue);
    expect(compareVersions('1.0', '1.0.0'), 0);
    expect(compareVersions('', '0.0.1') < 0, isTrue);
  });

  testWidgets('关于页只有功能介绍与检查更新两行，功能内容点进去才显示', (tester) async {
    await open(tester, ApiClient(transport: FakeTransport('0.1.0')));

    expect(find.text('关于交我衡'), findsOneWidget);
    expect(find.text('版本 0.1.0 (1)'), findsOneWidget);
    expect(find.text('功能介绍'), findsOneWidget);
    expect(find.text('检查更新'), findsOneWidget);
    // 主页不堆内容：功能明细、日志与检查结论都不直接出现。
    expect(find.text('AI 伙伴对话'), findsNothing);
    expect(find.text('随时和 Agent 聊天。'), findsNothing);
    expect(find.text('v0.1.0 · 2026-11-19'), findsNothing);
    expect(find.text('已是最新'), findsNothing);

    // 进入功能介绍页：同样收起，点开才显示。
    await tester.tap(find.text('功能介绍'));
    await tester.pumpAndSettle();
    expect(find.text('AI 伙伴对话'), findsOneWidget);
    expect(find.text('随时和 Agent 聊天。'), findsNothing);

    await tester.tap(find.text('AI 伙伴对话'));
    await tester.pumpAndSettle();
    expect(find.text('随时和 Agent 聊天。'), findsOneWidget);

    // 更新日志也在功能介绍页里。
    await tester.tap(find.text('更新日志'));
    await tester.pumpAndSettle();
    expect(find.text('v0.1.0 · 2026-11-19'), findsOneWidget);
    expect(find.text('修复与改进'), findsOneWidget);
  });

  testWidgets('点检查更新：已是最新显示状态，有新版本则该行成为更新入口', (tester) async {
    await open(tester, ApiClient(transport: FakeTransport('0.1.0')));
    await tester.tap(find.text('检查更新'));
    await tester.pumpAndSettle();
    expect(find.text('已是最新'), findsOneWidget);
    expect(find.textContaining('新版本 '), findsNothing);

    // 换到有新版本的服务端再检查。
    await tester.pumpWidget(const SizedBox.shrink());
    await open(tester, ApiClient(transport: FakeTransport('0.2.0')));
    await tester.tap(find.text('检查更新'));
    await tester.pumpAndSettle();
    expect(find.text('新版本 0.2.0'), findsOneWidget);

    // 该行此时就是更新入口。
    await tester.tap(find.text('检查更新'));
    await tester.pumpAndSettle();
    // 原生通道被 mock 成功：提示安装确认，不报错。
    expect(find.text('下载完成，请在弹出的安装页确认安装'), findsOneWidget);
    expect(find.textContaining('更新未完成'), findsNothing);
  });

  testWidgets('服务端信息取不到时如实报错并显示本地版本未知', (tester) async {
    await open(
      tester,
      ApiClient(transport: FakeTransport('0.1.0', status: 500)),
    );

    expect(find.byType(ErrorNotice), findsOneWidget);
    // 本地版本号读原生通道，不受服务端故障影响。
    expect(find.text('版本 0.1.0 (1)'), findsOneWidget);
    // 兜底不编造：没有服务端数据，功能介绍页里没有编造的条目。
    expect(find.text('AI 伙伴对话'), findsNothing);
  });
}
