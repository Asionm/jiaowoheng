import 'dart:io';

import 'package:flutter_secure_storage/flutter_secure_storage.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:jiawoheng_client/shared/api/transport_native.dart';

class RealNetwork extends HttpOverrides {}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();
  setUp(() => FlutterSecureStorage.setMockInitialValues({}));
  test(
    'native cookies persist by origin, carry CSRF and clear after logout',
    () async {
      await HttpOverrides.runWithHttpOverrides(() async {
        final server = await HttpServer.bind(InternetAddress.loopbackIPv4, 0);
        final otherServer = await HttpServer.bind(
          InternetAddress.loopbackIPv4,
          0,
        );
        final seen = <HttpRequest>[];
        final subscription = server.listen((request) async {
          seen.add(request);
          if (request.uri.path == '/login') {
            request.response.cookies.add(
              Cookie('jwh_session', 'test-session')..httpOnly = true,
            );
            request.response.cookies.add(Cookie('jwh_csrf', 'test-csrf'));
          }
          if (request.uri.path == '/logout') {
            request.response.cookies.add(Cookie('jwh_session', '')..maxAge = 0);
            request.response.cookies.add(Cookie('jwh_csrf', '')..maxAge = 0);
          }
          request.response.write('{}');
          await request.response.close();
        });
        final otherSubscription = otherServer.listen((request) async {
          expect(request.cookies, isEmpty);
          expect(request.headers.value('X-CSRF-Token'), isNull);
          request.response.write('{}');
          await request.response.close();
        });
        final origin = 'http://127.0.0.1:${server.port}';
        final first = NativeTransport();
        final restored = NativeTransport();
        try {
          await first.send('POST', Uri.parse('$origin/login'), {});
          first.close();
          await restored.send('POST', Uri.parse('$origin/write'), {});
          expect(
            seen.last.cookies.singleWhere((c) => c.name == 'jwh_session').value,
            'test-session',
          );
          expect(seen.last.headers.value('X-CSRF-Token'), 'test-csrf');
          await restored.send(
            'GET',
            Uri.parse('http://127.0.0.1:${otherServer.port}/'),
            null,
          );
          await restored.send('DELETE', Uri.parse('$origin/logout'), null);
          await restored.send('GET', Uri.parse('$origin/check'), null);
          expect(seen.last.cookies, isEmpty);
          expect(
            await const FlutterSecureStorage().read(key: 'session:$origin'),
            isNull,
          );
        } finally {
          restored.close();
          await subscription.cancel();
          await otherSubscription.cancel();
          await server.close(force: true);
          await otherServer.close(force: true);
        }
      }, RealNetwork());
    },
  );
}
