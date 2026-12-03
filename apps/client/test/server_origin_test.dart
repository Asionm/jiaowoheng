import 'package:flutter_test/flutter_test.dart';
import 'package:jiawoheng_client/shared/api/client.dart';

void main() {
  group('后端来源校验', () {
    test('正式包放行生产明文地址', () {
      expect(
        () => validateApiOrigin(
          Uri.parse(productionApiOrigin),
          allowCleartext: false,
        ),
        returnsNormally,
      );
    });

    test('正式包拒绝其他明文地址', () {
      for (final value in [
        'http://192.168.1.2:5174',
        'http://localhost:8000',
        'http://localhost',
      ]) {
        expect(
          () => validateApiOrigin(Uri.parse(value), allowCleartext: false),
          throwsA(isA<ApiException>()),
          reason: value,
        );
      }
    });

    test('正式包接受 HTTPS', () {
      expect(
        () => validateApiOrigin(
          Uri.parse('https://api.example.com'),
          allowCleartext: false,
        ),
        returnsNormally,
      );
    });

    test('调试包接受任意明文', () {
      expect(
        () => validateApiOrigin(
          Uri.parse('http://10.0.2.2:8000'),
          allowCleartext: true,
        ),
        returnsNormally,
      );
    });

    test('缺少主机或协议时拒绝', () {
      for (final value in ['', 'not-a-url', 'ftp://localhost:5174']) {
        expect(
          () => validateApiOrigin(Uri.parse(value), allowCleartext: false),
          throwsA(isA<ApiException>()),
          reason: value,
        );
      }
    });
  });
}
