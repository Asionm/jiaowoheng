import 'package:material_ui/material_ui.dart';

/// 列表与详情共用同一删除确认，明确保留用户的待办和电脑文件。
Future<bool> confirmTaskDeletion(BuildContext context, String title) async =>
    await showDialog<bool>(
      context: context,
      builder: (context) => AlertDialog(
        title: const Text('删除任务记录？'),
        content: Text(
          '「$title」的报告、对话和交付物引用将一并删除，无法恢复。\n\n'
          '关联的待办和电脑上的文件都会保留。',
        ),
        actions: [
          TextButton(
            onPressed: () => Navigator.pop(context, false),
            child: const Text('保留任务'),
          ),
          FilledButton(
            onPressed: () => Navigator.pop(context, true),
            child: const Text('确认删除'),
          ),
        ],
      ),
    ) ??
    false;
