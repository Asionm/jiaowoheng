part of 'agent.dart';

class _ActionCard extends StatelessWidget {
  const _ActionCard({required this.controller, required this.action});
  final AgentController controller;
  final AgentAction action;
  static const labels = {
    'title': '内容',
    'due_at': '截止时间',
    'estimated_minutes': '预计分钟',
    'status': '状态',
    'important': '重要',
    'recurrence': '重复',
    'minutes': '专注分钟',
    'page': '页面',
    'items': '食物',
    'activity': '运动',
    'duration_minutes': '运动分钟',
    'sleep_hours': '睡眠小时',
    'stress_rating': '压力（1–5）',
    'energy_rating': '精力（1–5）',
    'mood_note': '心情',
    'occurred_at': '记录时间',
    'changes': '设置变更',
    'display_name': '称呼',
    'completed': '完成',
    'energy_min_kcal': '估计热量下限',
    'energy_max_kcal': '估计热量上限',
    'proactive': '主动建议',
    'proactive_questions': '每日三问',
    'daily_summary': '自动每日小结',
    'weekly_summary': '每周回顾',
    'health_nudge': '健康关怀',
    'carbon_nudge': '低碳建议',
    'health_visible': '健康展示',
    'carbon_visible': '碳足迹展示',
    'agent_health_access': '允许 Agent 读取健康',
    'agent_planning_access': '允许 Agent 读取计划',
  };
  String describe(Object? value) {
    if (value is bool) return value ? '开启' : '关闭';
    if (value is List) return value.map(describe).join('、');
    if (value is Map) {
      return value.entries
          .map((e) => '${labels[e.key] ?? e.key}：${describe(e.value)}')
          .join('\n');
    }
    return switch (value) {
      'pending' => '待处理',
      'completed' => '已完成',
      'cancelled' => '取消',
      'planning' => '计划',
      'health' => '健康',
      'journal' => '我的回顾',
      'settings' => '设置',
      'agent' => 'Agent',
      null => '清除',
      _ => '$value',
    };
  }

  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.only(top: 12),
    child: Surface(
      color: mint,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            action.title,
            style: const TextStyle(fontSize: 17, fontWeight: FontWeight.bold),
          ),
          const SizedBox(height: 6),
          Text(switch (action.status) {
            'pending' => '待执行',
            'executed' => action.tool == 'desktop_assign' ? '已派发，可查看进度' : '已完成',
            'dismissed' => '已取消，未执行',
            'expired' => '已过期，未执行',
            'deferred' => '已稍后提醒，尚未执行',
            'failed' => '执行失败',
            _ => '正在处理',
          }, style: const TextStyle(color: muted)),
          if (action.evidence['target_title'] case final String title)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text('操作对象：$title'),
            ),
          if (action.evidence['step_title'] case final String title)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Text('步骤：$title'),
            ),
          if (action.tool == 'delete_list')
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text('仅删除列表，其中的待办会保留。'),
            ),
          if (action.tool == 'adopt_recommended_list')
            for (final task in ((action.arguments['tasks'] ?? []) as List).map(
              (v) => TemplateTask.fromJson(v as Map<String, dynamic>),
            ))
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text('${task.title} · ${task.estimated_minutes} 分钟'),
                    for (final step in task.steps)
                      Text('· $step', style: const TextStyle(color: muted)),
                  ],
                ),
              ),
          for (final entry in action.arguments.entries)
            if (action.status == 'pending' && labels.containsKey(entry.key))
              Padding(
                padding: const EdgeInsets.only(top: 8),
                child: Text('${labels[entry.key]}：${describe(entry.value)}'),
              ),
          if (action.status != 'pending')
            ExpansionTile(
              title: const Text('操作详情', style: TextStyle(fontSize: 12)),
              tilePadding: EdgeInsets.zero,
              children: [
                for (final entry in action.arguments.entries)
                  if (labels.containsKey(entry.key))
                    Align(
                      alignment: Alignment.centerLeft,
                      child: Padding(
                        padding: const EdgeInsets.only(bottom: 6),
                        child: Text(
                          '${labels[entry.key]}：${describe(entry.value)}',
                        ),
                      ),
                    ),
                if (action.tool == 'desktop_assign')
                  Text('${action.arguments['prompt'] ?? ''}'),
              ],
            ),
          if (action.tool == 'desktop_assign') ...[
            const SizedBox(height: 10),
            Text(
              '执行电脑：${action.evidence['device_name'] ?? '指定电脑'} · ${action.arguments['agent'] ?? ''}',
              style: const TextStyle(color: muted, fontSize: 12),
            ),
            Text(
              '执行位置：${(action.arguments['workdir'] as String?)?.isNotEmpty == true ? action.arguments['workdir'] : '独立任务目录'}',
              style: const TextStyle(color: muted, fontSize: 12),
            ),
            if (action.status == 'pending') ...[
              const SizedBox(height: 8),
              Text(
                '${action.arguments['prompt'] ?? ''}',
                style: const TextStyle(fontSize: 13, height: 1.7),
              ),
            ],
            if (action.status == 'executed' && action.result?['id'] is String)
              Wrap(
                spacing: 8,
                children: [
                  TextButton.icon(
                    onPressed: () => controller.onClientAction?.call({
                      'client_action': 'open_desktop_task',
                      'task_id': action.result!['id'],
                    }),
                    icon: const Icon(Icons.article_outlined, size: 17),
                    label: Text(
                      controller.continuedDesktopActions.contains(action.id)
                          ? '查看进度'
                          : '等待执行结果',
                    ),
                  ),
                  if (!controller.continuedDesktopActions.contains(action.id))
                    TextButton(
                      onPressed: () => controller.continueAfterDispatch(action),
                      child: const Text('继续工作'),
                    ),
                ],
              ),
          ],
          if (action.status == 'executed' &&
              action.result?['client_action'] == 'start_focus')
            const Padding(
              padding: EdgeInsets.only(top: 8),
              child: Text(
                '已确认启动计时；完成情况请在计划中查看。',
                style: TextStyle(color: muted),
              ),
            ),
          if (action.status == 'pending') ...[
            const SizedBox(height: 12),
            Wrap(
              spacing: 8,
              children: [
                FilledButton(
                  onPressed: controller.actionInProgress != null
                      ? null
                      : () => controller.confirmAction(action),
                  child: Text(
                    controller.actionInProgress == action.id
                        ? '执行中…'
                        : action.tool == 'desktop_assign'
                        ? '交给电脑'
                        : action.title,
                  ),
                ),
                TextButton(
                  onPressed: controller.actionInProgress != null
                      ? null
                      : () => controller.dismissAction(action),
                  child: const Text('先不用'),
                ),
                TextButton(
                  onPressed: controller.actionInProgress != null
                      ? null
                      : () => controller.dismissAction(action, later: true),
                  child: const Text('稍后提醒'),
                ),
              ],
            ),
          ],
        ],
      ),
    ),
  );
}
