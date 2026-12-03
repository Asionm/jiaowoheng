import 'package:flutter_secure_storage/flutter_secure_storage.dart';

Future<String?> readDraft(String key) =>
    const FlutterSecureStorage().read(key: key);
Future<void> writeDraft(String key, String? value) => value == null
    ? const FlutterSecureStorage().delete(key: key)
    : const FlutterSecureStorage().write(key: key, value: value);
