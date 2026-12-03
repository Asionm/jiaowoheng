import 'package:flutter/services.dart';
import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'desktop_labels.dart';

/// 报告中的正文直接来自桌面执行器，不把退出成功推断为验收通过。
class ExecutionReport extends StatelessWidget {
  const ExecutionReport({
    required this.task,
    required this.events,
    required this.artifacts,
    required this.onDiscuss,
    required this.onContinue,
    super.key,
  });
  final TaskRun task;
  final List<TaskEvent> events;
  final List<TaskArtifact> artifacts;
  final VoidCallback onDiscuss;
  final VoidCallback onContinue;

  String get discussion => executionDiscussion(task, artifacts);

  @override
  Widget build(BuildContext context) {
    final active = isActiveTask(task.state);
    final tools = events.where((e) => e.kind == 'tool_call').length;
    final files = events.where((e) => e.kind == 'file_change').length;
    final latest = events
        .where((e) => e.kind == 'message' || e.kind == 'state')
        .lastOrNull;
    return Surface(
      padding: const EdgeInsets.all(24),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Row(
            children: [
              Icon(
                active ? Icons.auto_awesome : Icons.article_outlined,
                color: forest,
                size: 22,
              ),
              const SizedBox(width: 10),
              Expanded(
                child: Text(
                  active ? '正在推进' : '执行报告',
                  style: const TextStyle(
                    fontSize: 21,
                    fontWeight: FontWeight.w700,
                  ),
                ),
              ),
            ],
          ),
          const SizedBox(height: 8),
          Text(
            active ? '来自桌面实时回传' : '${task.agent} 的执行结论 · 待你核对交付',
            style: const TextStyle(fontSize: 12, color: muted),
          ),
          const SizedBox(height: 20),
          if (task.result_summary.trim().isNotEmpty)
            MarkdownBody(
              data: task.result_summary,
              selectable: true,
              sizedImageBuilder: (_) => const Text('（报告图片请在交付文件中查看）'),
            )
          else
            Text(
              active
                  ? (latest == null ? '等待电脑回传进展。' : eventText(latest.payload))
                  : '桌面没有提供结果正文。可以查看对话、交付物和执行记录，核对实际完成了什么。',
              style: const TextStyle(fontSize: 14, height: 1.8),
            ),
          const SizedBox(height: 20),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              _Fact('工具调用', '$tools'),
              _Fact('改动事件', '$files'),
              _Fact('交付物', '${artifacts.length}'),
            ],
          ),
          const SizedBox(height: 8),
          const Text(
            '数量依据已回传记录；不代表测试或业务验收已通过。',
            style: TextStyle(fontSize: 11, color: muted),
          ),
          const SizedBox(height: 18),
          Wrap(
            spacing: 8,
            runSpacing: 8,
            children: [
              FilledButton.tonalIcon(
                onPressed: onDiscuss,
                icon: const Icon(Icons.auto_awesome, size: 17),
                label: const Text('让交我衡解读'),
              ),
              if (!active)
                OutlinedButton.icon(
                  onPressed: onContinue,
                  icon: const Icon(Icons.add_comment_outlined, size: 17),
                  label: const Text('继续这项任务'),
                ),
              TextButton.icon(
                onPressed: () async {
                  await Clipboard.setData(ClipboardData(text: discussion));
                  if (context.mounted) notify(context, '已复制任务要求与执行报告');
                },
                icon: const Icon(Icons.copy_outlined, size: 16),
                label: const Text('复制报告'),
              ),
            ],
          ),
        ],
      ),
    );
  }
}

class _Fact extends StatelessWidget {
  const _Fact(this.label, this.value);
  final String label, value;
  @override
  Widget build(BuildContext context) => Container(
    padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 8),
    decoration: BoxDecoration(
      color: mint,
      borderRadius: BorderRadius.circular(10),
    ),
    child: Text(
      '$label $value',
      style: const TextStyle(fontSize: 12, color: forest),
    ),
  );
}

String executionDiscussion(TaskRun task, List<TaskArtifact> artifacts) {
  // 只带有界正文，完整证据通过已有 desktop_task/desktop_digest 工具按需读取。
  final result = task.result_summary.isEmpty
      ? '桌面尚未提供执行结论。'
      : task.result_summary;
  return '请解读桌面任务「${task.title}」的执行结果，比较原要求，指出已完成、验证依据和待确认项。'
      '不要把执行成功直接当成待办完成。\n'
      '任务 ID：${task.id}\n状态：${taskStateLabel(task.state)}\n'
      '原要求：${task.prompt.length > 1000 ? task.prompt.substring(0, 1000) : task.prompt}\n'
      '桌面执行结论：${result.length > 1200 ? result.substring(0, 1200) : result}\n'
      '交付物：${artifacts.take(5).map((a) => a.name.isEmpty ? a.kind : a.name).join('、')}';
}
