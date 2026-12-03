import '../features/life_capture/public.dart';
import '../shared/api/client.dart';
import '../shared/api/transport_native.dart'
    if (dart.library.js_interop) '../shared/api/transport_web.dart';

ApiClient createAppClient(Uri? webUri) {
  final transport = createTransport();
  return ApiClient(
    transport: webUri?.queryParameters['demo'] == 'recording'
        ? RecordingDemoTransport(
            transport,
            sample: webUri!.queryParameters['sample_id'] ?? 'default',
          )
        : transport,
  );
}
