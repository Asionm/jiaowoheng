import 'package:web/web.dart' as web;

Future<String?> readDraft(String key) async =>
    web.window.localStorage.getItem(key);
Future<void> writeDraft(String key, String? value) async {
  if (value == null) {
    web.window.localStorage.removeItem(key);
  } else {
    web.window.localStorage.setItem(key, value);
  }
}
