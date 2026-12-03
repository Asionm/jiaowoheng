import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/features/life_capture/public.dart';
import 'package:jiawoheng_client/features/life_capture/capture_actions.dart';
import 'package:jiawoheng_client/shared/api/client.dart';
import 'package:jiawoheng_client/shared/api/transport.dart';

import 'client_test.dart' show FakeTransport;
import 'life_capture_test.dart' show FakeCapture, clip;

class UploadCapture extends FakeCapture {
  final audioReady = Completer<Uint8List>();
  bool failMark = false;
  @override
  Future<Uint8List> audio(LocalClip clip) {
    reads++;
    return audioReady.future;
  }

  @override
  Future<void> mark(LocalClip clip, String serverId) async {
    if (failMark) throw StateError('local metadata write failed');
    clip.serverId = serverId;
  }
}

void main() {
  for (final changeServer in [false, true]) {
    testWidgets(
      changeServer
          ? 'changing server after confirmation cancels the old recording upload'
          : 'successful transcription survives a local upload-marker failure',
      (tester) async {
        final local = UploadCapture()..failMark = !changeServer;
        final audio = Uint8List.fromList([1, 2, 3]);
        var uploads = 0;
        final transport = FakeTransport()
          ..handler = (method, uri, body) async {
            uploads++;
            final input = body as Map<String, dynamic>;
            return TransportResponse(
              200,
              jsonEncode({
                ...input,
                'id': 'r',
                'transcript': '已保存的转写',
                'review_status': 'needs_review',
                'version': 1,
                'created_at': '2026-11-21T12:00:00Z',
              }),
            );
          };
        final api = ApiClient(
          transport: transport,
          baseUrl: 'https://original.local',
        );
        LifeRecord? result;
        Object? error;
        await tester.pumpWidget(
          MaterialApp(
            home: Scaffold(
              body: Builder(
                builder: (context) => TextButton(
                  onPressed: () async {
                    try {
                      result = await confirmClipUpload(
                        context,
                        api,
                        local,
                        clip(),
                        const CaptureServerStatus(
                          transcription_ready: true,
                          demo_mode: false,
                          processor: 'https://asr.local',
                          retains_audio: false,
                        ),
                      );
                    } catch (e) {
                      error = e;
                    }
                  },
                  child: const Text('转写'),
                ),
              ),
            ),
          ),
        );
        await tester.tap(find.text('转写'));
        await tester.pumpAndSettle();
        await tester.tap(find.text('确认上传转写'));
        await tester.pumpAndSettle();
        expect(local.reads, 1);
        if (changeServer) api.baseUrl = 'https://different.local';
        local.audioReady.complete(audio);
        await tester.pumpAndSettle();
        expect(error, isNull);
        expect(audio, everyElement(0));
        if (changeServer) {
          expect(uploads, 0);
          expect(result, isNull);
        } else {
          expect(uploads, 1);
          expect(result?.transcript, '已保存的转写');
          expect(local.reads, 1);
        }
      },
    );
  }
}
