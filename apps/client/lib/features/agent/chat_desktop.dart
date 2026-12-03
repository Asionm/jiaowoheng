part of 'agent.dart';

/// 首页只呈现「电脑上正在发生的事」：没在跑的任务整卡不出现，
/// 完成的报告在任务工作台看——首屏不堆历史。
class _DesktopActivityCard extends StatelessWidget {
  const _DesktopActivityCard({required this.controller});
  final AgentController controller;
  IconData _icon(String state) => switch (state) {
    'awaiting_approval' || 'awaiting_input' => Icons.pending_outlined,
    'running' => Icons.desktop_windows_outlined,
    _ => Icons.schedule_outlined,
  };

  String _label(String state) => switch (state) {
    'awaiting_approval' => '等你批准',
    'awaiting_input' => '等你补充',
    'running' => '执行中',
    'queued' || 'assigned' => '等待执行',
    _ => '进行中',
  };
  @override
  Widget build(BuildContext context) {
    final active = controller.desktopTasks
        .where((t) => isActiveTask(t.state))
        .toList(growable: false);
    if (active.isEmpty) return const SizedBox.shrink();
    return Padding(
      padding: const EdgeInsets.only(bottom: 16),
      child: Surface(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Row(
              children: [
                const Expanded(
                  child: Text(
                    '电脑任务进行中',
                    style: TextStyle(fontWeight: FontWeight.w700),
                  ),
                ),
                Text(
                  '${active.length} 项',
                  style: const TextStyle(fontSize: 12, color: sage),
                ),
                TextButton(
                  onPressed: () => controller.onClientAction?.call({
                    'client_action': 'open_desktop',
                  }),
                  child: const Text('查看全部'),
                ),
              ],
            ),
            for (final task in active.take(3))
              ListTile(
                contentPadding: EdgeInsets.zero,
                dense: true,
                leading: Icon(_icon(task.state), color: sage, size: 21),
                title: Text(
                  task.title,
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                  style: const TextStyle(fontSize: 14),
                ),
                subtitle: Text(
                  _label(task.state),
                  style: TextStyle(
                    fontSize: 12,
                    color: taskStateColor(task.state),
                  ),
                ),
                trailing: const Icon(
                  Icons.chevron_right,
                  color: sage,
                  size: 18,
                ),
                onTap: () => controller.onClientAction?.call({
                  'client_action': 'open_desktop_task',
                  'task_id': task.id,
                }),
              ),
          ],
        ),
      ),
    );
  }
}
