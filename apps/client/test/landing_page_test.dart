import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';

import 'package:jiawoheng_client/features/landing/public.dart';

void main() {
  testWidgets('landing introduces the product and offers both downloads', (
    tester,
  ) async {
    final entered = <bool>[];
    await tester.pumpWidget(
      MaterialApp(home: LandingPage(onEnter: entered.add)),
    );
    await tester.pumpAndSettle();

    // 标题是 Text.rich 的两段着色 span，用 textContaining 匹配。
    expect(find.textContaining('找到自己的衡'), findsOneWidget);
    for (final feature in ['无感', '主动', '一键']) {
      expect(find.text(feature), findsOneWidget);
    }
    expect(find.textContaining('免费'), findsNothing);
    expect(find.textContaining('付费'), findsNothing);
    expect(find.text('下载 Windows EXE'), findsOneWidget);
    expect(find.text('下载 APK'), findsOneWidget);
    expect(find.text('开启我的日常'), findsOneWidget);
    expect(tester.takeException(), isNull);

    // Hero 的「免费注册」与顶栏「登录 / 注册」都把控制权交还给 app.dart，
    // 并带上用户想注册还是登录。
    await tester.tap(find.text('开启我的日常'));
    await tester.pumpAndSettle();
    await tester.ensureVisible(find.text('登录 / 注册'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('登录 / 注册'));
    await tester.pumpAndSettle();
    expect(entered, [true, false]);
  });

  testWidgets('top bar anchors reveal sections without errors', (tester) async {
    await tester.pumpWidget(MaterialApp(home: LandingPage(onEnter: (_) {})));
    await tester.pumpAndSettle();
    await tester.tap(find.text('三大特性'));
    await tester.pumpAndSettle();
    // 页面已滚到功能分区，顶栏按钮离开视口，先滚回再点。
    await tester.ensureVisible(find.text('客户端下载'));
    await tester.pumpAndSettle();
    await tester.tap(find.text('客户端下载'));
    await tester.pumpAndSettle();
    expect(tester.takeException(), isNull);
  });

  testWidgets(
    'desktop hero and three features use the available width without unbounded height',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);
      for (final width in [1024.0, 1280.0, 1440.0, 1920.0]) {
        tester.view.physicalSize = Size(width, 900);
        await tester.pumpWidget(
          MaterialApp(home: LandingPage(onEnter: (_) {})),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull, reason: 'width $width');
        if (width >= 1280) {
          final title = tester.getTopLeft(find.textContaining('找到自己的衡'));
          final preview = tester.getTopLeft(
            find.byKey(const ValueKey('landing-product-scene')),
          );
          expect(preview.dx, greaterThan(title.dx + 350));
          final quiet = tester.getTopLeft(find.text('无感'));
          final proactive = tester.getTopLeft(find.text('主动'));
          expect((quiet.dy - proactive.dy).abs(), lessThan(2));
        }
      }
    },
  );

  testWidgets(
    'narrow screens and larger text retain readable navigation and downloads',
    (tester) async {
      tester.view.devicePixelRatio = 1;
      tester.platformDispatcher.textScaleFactorTestValue = 1.3;
      addTearDown(tester.view.resetDevicePixelRatio);
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.platformDispatcher.clearTextScaleFactorTestValue);
      for (final width in [320.0, 390.0, 768.0]) {
        tester.view.physicalSize = Size(width, 844);
        await tester.pumpWidget(
          MaterialApp(home: LandingPage(onEnter: (_) {})),
        );
        await tester.pumpAndSettle();
        expect(tester.takeException(), isNull, reason: 'width $width');
        expect(find.text('登录 / 注册'), findsOneWidget);
        expect(find.text('下载 APK'), findsOneWidget);
      }
    },
  );
}
