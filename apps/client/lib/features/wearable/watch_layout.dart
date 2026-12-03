import 'package:flutter/services.dart';

export '../../shared/ui/watch_layout.dart';

/// Android reports the device type; small windows also support browser previews.
Future<bool> readWatchDevice() async {
  try {
    return await const MethodChannel('jiawoheng/device')
            .invokeMethod<bool>('isWatch') ??
        false;
  } on MissingPluginException {
    return false;
  } on PlatformException {
    return false;
  }
}

bool useWatchLayout(Size size, {bool watchDevice = false}) =>
    watchDevice || (size.width < 320 && size.longestSide <= 480);
