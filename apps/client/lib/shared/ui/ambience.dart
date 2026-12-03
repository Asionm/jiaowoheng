import 'dart:async';

enum AmbientSound { rain, waves, stream }

extension AmbientSoundLabel on AmbientSound {
  String get label => switch (this) {
    AmbientSound.rain => '雨声',
    AmbientSound.waves => '海浪',
    AmbientSound.stream => '溪流',
  };
}

abstract interface class AmbienceChannel {
  Future<void> load(AmbientSound sound);
  Future<void> volume(double value);
  Future<void> resume();
  Future<void> pause();
  Future<void> stop();
  Future<void> dispose();
}

/// Serializes player commands; a slow, earlier selection cannot restart audio
/// after a later pause, selection or exit. Failures allow the next attempt.
class AmbienceController {
  AmbienceController(
    this.createChannel, {
    this.fadeDuration = const Duration(milliseconds: 240),
  });

  final AmbienceChannel Function() createChannel;
  final Duration fadeDuration;
  AmbienceChannel? _channel;
  AmbientSound? _sound;
  bool _playing = false;
  double _gain = 0;
  double _targetVolume = 0.3;
  int _revision = 0;
  int _volumeRevision = 0;
  Future<void> _tail = Future<void>.value();

  Future<bool> _enqueue(Future<void> Function(int revision) action) {
    final revision = ++_revision;
    final result = _tail.then((_) async {
      if (revision != _revision) return true;
      try {
        await action(revision);
        return true;
      } catch (_) {
        final channel = _channel;
        _channel = null;
        _sound = null;
        _playing = false;
        _gain = 0;
        try {
          await channel?.dispose();
        } catch (_) {}
        return false;
      }
    });
    _tail = result.then((_) {});
    return result;
  }

  Future<void> _fade(double target, int revision) async {
    final from = _gain;
    if ((from - target).abs() < 0.001) return;
    const steps = 12;
    for (var step = 1; step <= steps; step++) {
      if (revision != _revision) return;
      final t = step / steps;
      _gain = from + (target - from) * t * t * (3 - 2 * t);
      await _channel?.volume(_gain);
      if (fadeDuration > Duration.zero) {
        await Future<void>.delayed(fadeDuration ~/ steps);
      }
    }
  }

  Future<bool> play(AmbientSound sound, {double volume = 0.3}) {
    _targetVolume = volume.clamp(0.0, 1.0);
    return _enqueue((revision) async {
      final channel = _channel ??= createChannel();
      if (_sound != sound) {
        if (_playing) await _fade(0, revision);
        if (revision != _revision) return;
        await channel.stop();
        await channel.load(sound);
        _sound = sound;
        _playing = false;
      }
      if (revision != _revision) return;
      if (!_playing) {
        _gain = 0;
        await channel.volume(0);
        if (revision != _revision) return;
        await channel.resume();
        _playing = true;
      }
      await _fade(_targetVolume, revision);
    });
  }

  Future<void> setVolume(double volume) {
    _targetVolume = volume.clamp(0.0, 1.0);
    // Moving a slider while loading must not cancel the pending selection.
    final revision = _revision;
    final volumeRevision = ++_volumeRevision;
    final result = _tail
        .then((_) async {
          if (revision == _revision &&
              volumeRevision == _volumeRevision &&
              _playing) {
            await _fade(_targetVolume, revision);
          }
        })
        .catchError((Object _) {});
    _tail = result;
    return result;
  }

  Future<bool> pause() => _enqueue((revision) async {
    if (!_playing) return;
    await _fade(0, revision);
    if (revision != _revision) return;
    await _channel?.pause();
    _playing = false;
  });

  Future<bool> stop() => _enqueue((revision) async {
    if (_playing) await _fade(0, revision);
    if (revision != _revision) return;
    await _channel?.stop();
    _playing = false;
    _sound = null;
    _gain = 0;
  });

  Future<bool> dispose() => _enqueue((revision) async {
    await _channel?.dispose();
    _channel = null;
    _sound = null;
    _playing = false;
    _gain = 0;
  });
}
