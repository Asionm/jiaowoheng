import 'dart:async';
import 'dart:convert';

import 'package:flutter_test/flutter_test.dart';
import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/features/identity/public.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

class RegistrationTransport implements ApiTransport {
  final requests = <Map<String, dynamic>>[];
  bool conflict = false;
  @override
  Future<void> clear() async {}
  @override
  void close() {}
  @override
  Future<TransportResponse> send(String method, Uri uri, Object? body) async {
    expect(method, 'POST');
    expect(uri.path, '/api/v1/accounts');
    requests.add(body as Map<String, dynamic>);
    if (conflict) {
      return const TransportResponse(409, '{"error":{"message":"该账号已被注册"}}');
    }
    return TransportResponse(
      201,
      jsonEncode({
        'user': {
          'id': 'new-user',
          'username': 'new_account',
          'display_name': '新同学',
          'timezone': 'Asia/Shanghai',
          'preferences': Preferences.fromJson({}).toJson(),
        },
      }),
    );
  }

  @override
  Stream<String> streamLines(String method, Uri uri, Object? body) =>
      const Stream.empty();
}

void main() {
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  testWidgets(
    'registration needs no verification and validates before creating a session',
    (tester) async {
      tester.view.physicalSize = const Size(390, 844);
      tester.view.devicePixelRatio = 1;
      addTearDown(tester.view.resetPhysicalSize);
      addTearDown(tester.view.resetDevicePixelRatio);
      final transport = RegistrationTransport();
      Profile? signedIn;
      await tester.pumpWidget(
        MaterialApp(
          home: LoginPage(
            api: IdentityApi(
              ApiClient(transport: transport, baseUrl: 'http://localhost'),
            ),
            onLogin: (user) => signedIn = user,
          ),
        ),
      );
      await tester.ensureVisible(find.text('没有账号？注册'));
      await tester.tap(find.text('没有账号？注册'));
      await tester.pumpAndSettle();
      expect(find.text('无需手机号、邮箱或验证码'), findsOneWidget);
      await tester.enterText(
        find.widgetWithText(TextFormField, '账号'),
        'new_account',
      );
      await tester.enterText(
        find.widgetWithText(TextFormField, '昵称（选填）'),
        '新同学',
      );
      await tester.enterText(
        find.byKey(const ValueKey('account-password')),
        'password123',
      );
      await tester.enterText(
        find.byKey(const ValueKey('register-confirmation')),
        'different',
      );
      await tester.ensureVisible(find.text('注册并进入'));
      await tester.tap(find.text('注册并进入'));
      await tester.pumpAndSettle();
      expect(find.text('两次输入的密码不一致'), findsOneWidget);
      expect(transport.requests, isEmpty);
      await tester.enterText(
        find.byKey(const ValueKey('register-confirmation')),
        'password123',
      );
      transport.conflict = true;
      await tester.ensureVisible(find.text('注册并进入'));
      await tester.tap(find.text('注册并进入'));
      await tester.pumpAndSettle();
      expect(find.text('该账号已被注册'), findsOneWidget);
      expect(signedIn, isNull);
      transport.conflict = false;
      await tester.ensureVisible(find.text('注册并进入'));
      await tester.tap(find.text('注册并进入'));
      await tester.pumpAndSettle();
      expect(signedIn?.display_name, '新同学');
      expect(transport.requests.last.keys.toSet(), {
        'username',
        'password',
        'display_name',
      });
      expect(tester.takeException(), isNull);
    },
  );
}
