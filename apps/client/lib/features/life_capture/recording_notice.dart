import 'dart:async';

import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'capture_page.dart';
import 'capture_platform.dart';

class CaptureRecordingNotice extends StatefulWidget {
  const CaptureRecordingNotice({
    required this.api,
    required this.userId,
    super.key,
  });
  final ApiClient api;
  final String userId;
  @override
  State<CaptureRecordingNotice> createState() => _CaptureRecordingNoticeState();
}

class _CaptureRecordingNoticeState extends State<CaptureRecordingNotice> {
  Timer? _timer;
  bool _active = false;
  bool _checking = false;
  @override
  void initState() {
    super.initState();
    _check();
    _timer = Timer.periodic(const Duration(seconds: 2), (_) => _check());
  }

  Future<void> _check() async {
    if (_checking) return;
    _checking = true;
    try {
      final state = await CapturePlatform.forAccount(
        widget.api.baseUrl,
        widget.userId,
      ).status();
      if (mounted && state.active != _active) {
        setState(() => _active = state.active);
      }
    } catch (_) {
      /* The foreground notification remains the native recording indicator. */
    } finally {
      _checking = false;
    }
  }

  @override
  void dispose() {
    _timer?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => !_active
      ? const SizedBox.shrink()
      : Padding(
          padding: const EdgeInsets.only(bottom: 10),
          child: Surface(
            color: mint,
            onTap: () => Navigator.push<void>(
              context,
              MaterialPageRoute(
                builder: (_) =>
                    LifeCapturePage(api: widget.api, userId: widget.userId),
              ),
            ),
            child: const Row(
              children: [
                Icon(Icons.mic, color: forest),
                SizedBox(width: 8),
                Expanded(child: Text('录音中 · 查看或暂停')),
              ],
            ),
          ),
        );
}
