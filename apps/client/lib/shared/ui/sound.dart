import 'package:audioplayers/audioplayers.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter/services.dart';

import 'ambience.dart';
export 'ambience.dart' show AmbientSound, AmbientSoundLabel;

enum SoundEffect { todoDone, tap, success, focusDone }

/// Quiet feedback. Failure never blocks the associated business action.
class SoundFx {
  SoundFx._();

  static bool enabled = true;
  static final Map<SoundEffect, AudioPlayer> _players = {};
  static Future<void>? _loading;
  static bool _creditsRegistered = false;
  static DateTime? _lastEffect;
  static final _ambience = AmbienceController(_AudioAmbienceChannel.new);

  static String _file(SoundEffect effect) => switch (effect) {
    SoundEffect.todoDone => 'sounds/todo_done.wav',
    SoundEffect.tap => 'sounds/tap.wav',
    SoundEffect.success => 'sounds/success.wav',
    SoundEffect.focusDone => 'sounds/focus_done.wav',
  };

  static double _volume(SoundEffect effect) => switch (effect) {
    SoundEffect.tap => 0.22,
    SoundEffect.todoDone => 0.48,
    SoundEffect.success => 0.42,
    SoundEffect.focusDone => 0.55,
  };

  static Future<void> preload() async {
    if (!enabled) return;
    if (!_creditsRegistered) {
      _creditsRegistered = true;
      LicenseRegistry.addLicense(() async* {
        final text = await rootBundle.loadString('assets/sounds/CREDITS.txt');
        yield LicenseEntryWithLineBreaks(['交我衡背景环境音'], text);
      });
    }
    await (_loading ??= _preload());
  }

  static Future<void> _preload() async {
    for (final effect in SoundEffect.values) {
      AudioPlayer? player;
      try {
        player = AudioPlayer();
        await player.setPlayerMode(PlayerMode.lowLatency);
        await player.setAudioContext(
          AudioContext(
            android: const AudioContextAndroid(
              audioFocus: AndroidAudioFocus.none,
            ),
          ),
        );
        await player.setReleaseMode(ReleaseMode.stop);
        await player.setVolume(_volume(effect));
        await player.setSource(AssetSource(_file(effect)));
        _players[effect] = player;
      } catch (_) {
        try {
          await player?.dispose();
        } catch (_) {}
      }
    }
  }

  static Future<void> play(SoundEffect effect) async {
    if (!enabled) return;
    final now = DateTime.now();
    if (effect != SoundEffect.focusDone &&
        _lastEffect != null &&
        now.difference(_lastEffect!) < const Duration(milliseconds: 90)) {
      return;
    }
    final player = _players[effect];
    if (player == null) return;
    _lastEffect = now;
    try {
      await player.stop();
      await player.setVolume(_volume(effect));
      await player.resume();
    } catch (_) {}
  }

  static Future<void> dispose() async {
    await _loading;
    for (final player in _players.values) {
      try {
        await player.dispose();
      } catch (_) {}
    }
    _players.clear();
    _loading = null;
    _lastEffect = null;
    await _ambience.dispose();
  }

  /// Retained for the current application session.
  static AmbientSound? lastAmbience;
  static double lastAmbienceVolume = 0.3;

  static Future<bool> playAmbience(AmbientSound sound, {double volume = 0.3}) =>
      enabled ? _ambience.play(sound, volume: volume) : Future.value(false);

  static Future<void> setAmbienceVolume(double volume) async {
    await _ambience.setVolume(volume);
  }

  static Future<void> pauseAmbience() async {
    await _ambience.pause();
  }

  static Future<void> stopAmbience() async {
    await _ambience.stop();
  }
}

class _AudioAmbienceChannel implements AmbienceChannel {
  final _player = AudioPlayer();

  @override
  Future<void> load(AmbientSound sound) async {
    await _player.setReleaseMode(ReleaseMode.loop);
    await _player.setSource(AssetSource('sounds/amb_${sound.name}.wav'));
  }

  @override
  Future<void> volume(double value) => _player.setVolume(value);
  @override
  Future<void> resume() => _player.resume();
  @override
  Future<void> pause() => _player.pause();
  @override
  Future<void> stop() => _player.stop();
  @override
  Future<void> dispose() => _player.dispose();
}
