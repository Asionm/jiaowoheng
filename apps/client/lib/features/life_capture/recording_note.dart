import 'dart:async';

import 'package:audioplayers/audioplayers.dart';
import 'package:material_ui/material_ui.dart';

import '../../shared/ui/components.dart';
import 'capture_platform.dart';

/// An attachment inside an existing todo. Private audio stays in the native vault.
class RecordingNote extends StatefulWidget {
  const RecordingNote({
    required this.capture,
    required this.duration,
    required this.simulated,
    this.clip,
    this.transcript,
    this.onTranscribe,
    this.active = true,
    super.key,
  });
  final CapturePlatform capture;
  final LocalClip? clip;
  final double duration;
  final bool simulated, active;
  final String? transcript;
  final Future<String?> Function()? onTranscribe;
  @override
  State<RecordingNote> createState() => _RecordingNoteState();
}

class _RecordingNoteState extends State<RecordingNote>
    with WidgetsBindingObserver {
  AudioPlayer? _sample;
  final _subscriptions = <StreamSubscription<dynamic>>[];
  Timer? _poll;
  bool _playing = false, _busy = false, _polling = false;
  int _ticket = 0;
  double _position = 0;
  String? _text, _error;
  bool _disposed = false;
  @override
  void initState() {
    super.initState();
    _text = widget.transcript;
    WidgetsBinding.instance.addObserver(this);
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state != AppLifecycleState.resumed) unawaited(_stop());
  }

  @override
  void didUpdateWidget(RecordingNote old) {
    super.didUpdateWidget(old);
    if (old.active && !widget.active) unawaited(_stop());
    if (widget.transcript != old.transcript) {
      _text = widget.transcript;
    }
  }

  Future<void> _stop() async {
    _ticket++;
    _poll?.cancel();
    if (_playing) {
      if (widget.simulated) {
        await _sample?.stop();
      } else if (widget.clip != null) {
        await widget.capture.stopClipPlayback(widget.clip!);
      }
    }
    if (mounted && !_disposed) setState(() => _playing = false);
  }

  Future<void> _play() async {
    if (_playing) return _stop();
    final ticket = ++_ticket;
    setState(() {
      _playing = true;
      _position = 0;
      _error = null;
    });
    try {
      if (widget.simulated) {
        final player = _sample ??= AudioPlayer();
        if (_subscriptions.isEmpty) {
          _subscriptions.add(
            player.onPositionChanged.listen((at) {
              if (mounted) setState(() => _position = at.inMilliseconds / 1000);
            }),
          );
          _subscriptions.add(
            player.onPlayerComplete.listen((_) {
              if (mounted) {
                setState(() {
                  _playing = false;
                  _position = widget.duration;
                });
              }
            }),
          );
        }
        await player.play(AssetSource('audio/recording_demo.wav'));
        if (!mounted || ticket != _ticket) await player.stop();
      } else {
        _poll = Timer.periodic(const Duration(milliseconds: 250), (_) async {
          if (_polling || !mounted) return;
          _polling = true;
          try {
            final position = await widget.capture.playbackPosition(
              widget.clip!,
            );
            if (mounted && ticket == _ticket) {
              setState(() => _position = position);
            }
          } catch (_) {
            /* Playback errors are reported by play(). */
          } finally {
            _polling = false;
          }
        });
        await widget.capture.play(widget.clip!);
        if (mounted && ticket == _ticket) {
          _poll?.cancel();
          setState(() {
            _playing = false;
            _position = widget.duration;
          });
        }
      }
    } catch (e) {
      if (mounted && ticket == _ticket) {
        _poll?.cancel();
        setState(() {
          _playing = false;
          _error = '无法播放录音：$e';
        });
      }
    }
  }

  Future<void> _transcribe() async {
    if (_busy) return;
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      await _stop();
      final text = widget.transcript ?? await widget.onTranscribe?.call();
      if (mounted && text != null) setState(() => _text = text);
    } catch (e) {
      if (mounted) setState(() => _error = '$e');
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  void dispose() {
    _disposed = true;
    WidgetsBinding.instance.removeObserver(this);
    unawaited(_stop());
    for (final sub in _subscriptions) {
      unawaited(sub.cancel());
    }
    unawaited(_sample?.dispose());
    super.dispose();
  }

  String _clock(double seconds) {
    final n = seconds.round();
    return '${n ~/ 60}:${(n % 60).toString().padLeft(2, '0')}';
  }

  @override
  Widget build(BuildContext context) => Column(
    crossAxisAlignment: CrossAxisAlignment.start,
    children: [
      Row(
        children: [
          IconButton(
            tooltip: _playing ? '停止播放' : '播放录音',
            onPressed:
                !widget.active ||
                    _busy ||
                    (!widget.simulated && widget.clip == null)
                ? null
                : _play,
            icon: Icon(
              _playing ? Icons.stop_circle_outlined : Icons.play_circle_outline,
              color: forest,
            ),
          ),
          Expanded(
            child: Column(
              crossAxisAlignment: CrossAxisAlignment.start,
              children: [
                Text(
                  widget.simulated ? '演示合成语音' : '录音',
                  style: const TextStyle(fontSize: 13),
                ),
                const SizedBox(height: 4),
                ExcludeSemantics(
                  child: LinearProgressIndicator(
                    value: widget.duration > 0
                        ? (_position / widget.duration).clamp(0, 1)
                        : 0,
                    minHeight: 3,
                  ),
                ),
                Text(
                  '${_clock(_position)} / ${_clock(widget.duration)}',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              ],
            ),
          ),
        ],
      ),
      if (!widget.simulated && widget.clip == null)
        const Text(
          '录音保存在原手表，本机没有音频。',
          style: TextStyle(fontSize: 12, color: muted),
        ),
      const SizedBox(height: 6),
      if (_text != null)
        SelectableText(_text!, style: const TextStyle(height: 1.5))
      else
        TextButton.icon(
          onPressed:
              _busy ||
                  !widget.active ||
                  (widget.transcript == null && widget.onTranscribe == null)
              ? null
              : _transcribe,
          icon: _busy
              ? const Icon(Icons.hourglass_top, size: 18)
              : const Icon(Icons.notes_outlined, size: 18),
          label: Text(_busy ? '转写中…' : '转写'),
        ),
      if (_error != null)
        Text(
          _error!,
          style: const TextStyle(color: Colors.redAccent, fontSize: 12),
        ),
    ],
  );
}
