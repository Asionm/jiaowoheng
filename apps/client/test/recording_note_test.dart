import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:material_ui/material_ui.dart';
import 'package:jiawoheng_client/features/life_capture/public.dart';

import 'life_capture_test.dart' show FakeCapture, clip;

class PlayerCapture extends FakeCapture {
  final finished = Completer<void>();
  int plays = 0, stopped = 0;
  @override
  Future<void> play(LocalClip clip) {
    plays++;
    return finished.future;
  }

  @override
  Future<double> playbackPosition(LocalClip clip) async => 2;
  @override
  Future<void> stopClipPlayback(LocalClip clip) async {
    stopped++;
  }
}

void main() {
  Future<void> mount(
    WidgetTester tester, {
    Future<String?> Function()? transcribe,
    PlayerCapture? player,
    String? text,
  }) => tester.pumpWidget(
    MaterialApp(
      home: Scaffold(
        body: SizedBox(
          width: 180,
          child: RecordingNote(
            capture: player ?? FakeCapture(),
            clip: clip(),
            duration: 45,
            simulated: false,
            transcript: text,
            onTranscribe: transcribe,
          ),
        ),
      ),
    ),
  );
  testWidgets(
    'deleting a synced transcript removes the cached text in the same todo',
    (tester) async {
      await mount(tester, text: '需要删除的文字');
      expect(find.text('需要删除的文字'), findsOneWidget);
      await mount(tester, transcribe: () async => '新转写');
      await tester.pumpAndSettle();
      expect(find.text('需要删除的文字'), findsNothing);
      expect(find.text('转写'), findsOneWidget);
    },
  );
  testWidgets(
    'transcribe replaces its button with text and failure permits retry',
    (tester) async {
      var attempts = 0;
      await mount(
        tester,
        transcribe: () async {
          if (attempts++ == 0) throw StateError('服务暂不可用');
          return '复习英语，再整理笔记。';
        },
      );
      expect(find.text('复习英语，再整理笔记。'), findsNothing);
      await tester.tap(find.text('转写'));
      await tester.pumpAndSettle();
      expect(find.text('转写'), findsOneWidget);
      await tester.tap(find.text('转写'));
      await tester.pumpAndSettle();
      expect(find.text('转写'), findsNothing);
      expect(find.text('复习英语，再整理笔记。'), findsOneWidget);
      expect(tester.takeException(), isNull);
    },
  );
  testWidgets(
    'shows loading while transcribing and keeps cached text after reopening',
    (tester) async {
      final pending = Completer<String?>();
      await mount(tester, transcribe: () => pending.future);
      await tester.tap(find.text('转写'));
      await tester.pump();
      expect(find.text('转写中…'), findsOneWidget);
      pending.complete('整理笔记');
      await tester.pumpAndSettle();
      expect(find.text('转写'), findsNothing);
      await tester.pumpWidget(const SizedBox());
      await mount(tester, text: '整理笔记');
      expect(find.text('整理笔记'), findsOneWidget);
      expect(find.text('转写'), findsNothing);
    },
  );
  testWidgets(
    'plays encrypted native audio, reads progress, and stops on disposal',
    (tester) async {
      final player = PlayerCapture();
      await mount(tester, player: player);
      await tester.tap(find.byTooltip('播放录音'));
      await tester.pump(const Duration(milliseconds: 300));
      await tester.pump();
      expect(player.plays, 1);
      expect(find.text('0:02 / 0:45'), findsOneWidget);
      await tester.tap(find.byTooltip('停止播放'));
      await tester.pump();
      expect(player.stopped, 1);
      await tester.pumpWidget(const SizedBox());
      player.finished.complete();
      await tester.pump();
      expect(tester.takeException(), isNull);
    },
  );
}
