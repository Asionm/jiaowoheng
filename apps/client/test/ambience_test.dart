import 'dart:async';

import 'package:flutter_test/flutter_test.dart';
import 'package:jiawoheng_client/shared/ui/ambience.dart';

class FakeChannel implements AmbienceChannel {
  final calls = <String>[];
  final gains = <double>[];
  Completer<void>? loading;
  bool fail = false;

  @override
  Future<void> load(AmbientSound sound) async {
    calls.add('load:${sound.name}');
    await loading?.future;
    if (fail) throw StateError('temporary load failure');
  }

  @override
  Future<void> volume(double value) async => gains.add(value);
  @override
  Future<void> resume() async => calls.add('resume');
  @override
  Future<void> pause() async => calls.add('pause');
  @override
  Future<void> stop() async => calls.add('stop');
  @override
  Future<void> dispose() async => calls.add('dispose');
}

void main() {
  late FakeChannel channel;
  late AmbienceController controller;

  setUp(() {
    channel = FakeChannel();
    controller = AmbienceController(() => channel, fadeDuration: Duration.zero);
  });

  test('starts silently and ramps to a bounded volume', () async {
    await controller.play(AmbientSound.rain, volume: 2);
    expect(channel.gains.first, 0);
    expect(channel.gains.last, 1);
    expect(channel.gains, everyElement(inInclusiveRange(0, 1)));
    expect(channel.gains, orderedEquals([...channel.gains]..sort()));
  });

  test('pause fades out; same selection resumes without reloading', () async {
    await controller.play(AmbientSound.stream);
    await controller.pause();
    expect(channel.gains.last, 0);
    expect(channel.calls.last, 'pause');
    await controller.play(AmbientSound.stream);
    expect(channel.calls.where((c) => c.startsWith('load:')), hasLength(1));
    expect(channel.calls.where((c) => c == 'resume'), hasLength(2));
    expect(channel.gains.last, closeTo(0.3, 1e-9));
  });

  test('exit while loading cannot start audio later', () async {
    channel.loading = Completer<void>();
    final play = controller.play(AmbientSound.rain);
    await Future<void>.delayed(Duration.zero);
    final stop = controller.stop();
    channel.loading!.complete();
    await Future.wait([play, stop]);
    expect(channel.calls, isNot(contains('resume')));
    expect(channel.calls.last, 'stop');
  });

  test('rapid selection changes only resume the last sound', () async {
    channel.loading = Completer<void>();
    final rain = controller.play(AmbientSound.rain);
    await Future<void>.delayed(Duration.zero);
    final waves = controller.play(AmbientSound.waves);
    final stream = controller.play(AmbientSound.stream);
    channel.loading!.complete();
    await Future.wait([rain, waves, stream]);
    expect(channel.calls.where((c) => c == 'resume'), hasLength(1));
    expect(channel.calls, contains('load:stream'));
    expect(channel.calls, isNot(contains('load:waves')));
  });

  test('volume movement during loading preserves the selection', () async {
    channel.loading = Completer<void>();
    final play = controller.play(AmbientSound.rain);
    await Future<void>.delayed(Duration.zero);
    final volume = controller.setVolume(0.15);
    channel.loading!.complete();
    await Future.wait([play, volume]);
    expect(channel.calls.last, 'resume');
    expect(channel.gains.last, closeTo(0.15, 1e-9));
  });

  test('temporary load failure can be retried', () async {
    channel.fail = true;
    expect(await controller.play(AmbientSound.rain), isFalse);
    expect(channel.calls, contains('dispose'));
    channel.fail = false;
    expect(await controller.play(AmbientSound.rain), isTrue);
    expect(channel.calls.last, 'resume');
  });

  test('dispose invalidates a pending load', () async {
    channel.loading = Completer<void>();
    final play = controller.play(AmbientSound.waves);
    await Future<void>.delayed(Duration.zero);
    final dispose = controller.dispose();
    channel.loading!.complete();
    await Future.wait([play, dispose]);
    expect(channel.calls, isNot(contains('resume')));
    expect(channel.calls.last, 'dispose');
  });
}
