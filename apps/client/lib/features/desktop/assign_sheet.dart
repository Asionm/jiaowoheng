import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'assign_form.dart';
import 'desktop_api.dart';

/// 待办详情里的「指派给桌面 Agent」：先取在线设备，再弹同一张指派表单。
Future<void> assignTodoToDesktop(
  BuildContext context,
  ApiClient api, {
  required String taskId,
  required String title,
}) async {
  final bridge = DesktopApi(api);
  try {
    final devices = await bridge.devices();
    if (!context.mounted) return;
    final created = await showDesktopAssignSheet(
      context,
      bridge,
      devices: devices,
      initialTitle: _clip(title, 120),
      initialPrompt:
          '来自交我衡待办：$title\n\n'
          '完成后说明改了什么、如何验证；需要人工确认的地方单独列出。',
      origin: 'todo',
      originRef: taskId,
    );
    if (created == null || !context.mounted) return;
    notify(context, '已指派「${created.title}」给 ${created.agent}');
  } catch (e) {
    if (context.mounted) notify(context, e.toString());
  }
}

String _clip(String value, int max) =>
    value.length <= max ? value : value.substring(0, max);
