import 'package:web/web.dart' as web;

final _fallback = <String, String>{};

String? readDemo(String key) {
  try {
    return web.window.localStorage.getItem(key) ?? _fallback[key];
  } catch (_) {
    return _fallback[key];
  }
}

void writeDemo(String key, String value) {
  _fallback[key] = value;
  try {
    web.window.localStorage.setItem(key, value);
  } catch (_) {
    // Private browsing may deny storage; keep this frame usable in memory.
  }
}
