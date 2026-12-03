import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';

/// 未结束的状态：手机端据此继续订阅或轮询。
const activeTaskStates = {
  'queued',
  'assigned',
  'awaiting_approval',
  'running',
  'awaiting_input',
};

const _taskStateLabels = {
  'queued': '排队中',
  'assigned': '已下发',
  'awaiting_approval': '等待审批',
  'running': '执行中',
  'awaiting_input': '等你补充',
  'succeeded': '执行成功',
  'failed': '失败',
  'cancelled': '已取消',
  'expired': '已超时过期',
};

const _deviceStateLabels = {
  'paired': '已配对',
  'online': '在线',
  'offline': '离线',
  'revoked': '已吊销',
};

/// 事件 kind → 给人看的一行标签（与协议里的 kind 一一对应）。
const _eventLabels = {
  'state': '状态',
  'message': 'Agent 回复',
  'reasoning_summary': '思路摘要',
  'tool_call': '调用工具',
  'tool_output': '工具输出',
  'file_change': '文件改动',
  'usage': '用量',
  'artifact': '产物',
  'question': 'Agent 提问',
  'answer': '追加指令',
  'error': '出错',
  'log': '日志',
  'decision': '审批',
};

/// 设备自报的 Agent 在手机上的一行标识：不可用要如实写「未安装」。
String agentChipLabel(DeviceAgent agent) {
  final name = agent.label.isEmpty ? agent.id : agent.label;
  if (!agent.available) return '$name 未安装';
  return agent.version.isEmpty ? name : '$name ${agent.version}';
}

String taskStateLabel(String state) => _taskStateLabels[state] ?? state;

String deviceStateLabel(String state) => _deviceStateLabels[state] ?? state;

/// 任务来源：待办、Agent 或手机手动指派。
String originLabel(String origin) => switch (origin) {
  'todo' => '来自待办',
  'agent' => '来自 Agent',
  _ => '手动指派',
};

String eventKindLabel(String kind) => _eventLabels[kind] ?? kind;

bool isActiveTask(String state) => activeTaskStates.contains(state);

String reportPreview(String text) {
  final lines = text
      .split('\n')
      .map((s) => s.trim())
      .where((s) => s.isNotEmpty && !s.startsWith('#'));
  return (lines.firstOrNull ?? text.replaceFirst(RegExp(r'^#+\s*'), ''))
      .replaceFirst(RegExp(r'^[-*]\s+'), '')
      .replaceAll('**', '')
      .replaceAll('`', '');
}

Color taskStateColor(String state) => switch (state) {
  'succeeded' => forest,
  'failed' => const Color(0xffb3452f),
  'awaiting_approval' => const Color(0xffb0762c),
  'expired' || 'cancelled' => muted,
  _ => sage,
};

/// 设备状态色：在线才是绿的，吊销要说得清楚。
Color deviceStateColor(String state) => switch (state) {
  'online' => forest,
  'revoked' => const Color(0xffb3452f),
  'offline' => muted,
  _ => sage,
};

/// 一行事件正文：不同 kind 用的字段不同，取第一个有值的，未知字段不猜。
String eventText(Map<String, dynamic> payload) {
  for (final key in ['text', 'message', 'detail', 'reason', 'summary']) {
    final value = payload[key];
    if (value is String && value.trim().isNotEmpty) return value;
  }
  if (payload['approved'] != null) {
    return payload['approved'] == true ? '已批准' : '已拒绝';
  }
  return '';
}

/// 用量事件的紧凑一行，缺失字段直接省略，不写 0 迷惑人。
String eventUsageText(Map<String, dynamic> payload) {
  final parts = <String>[];
  final input = payload['input_tokens'];
  final output = payload['output_tokens'];
  if (input is int && input > 0) parts.add('输入 $input');
  if (output is int && output > 0) parts.add('输出 $output');
  final model = payload['model'];
  if (model is String && model.isNotEmpty) parts.add(model);
  return parts.join(' · ');
}

/// 设备策略里真正生效的闸门，路径与仓库内容都留在桌面上，这里只显示开关本身。
String policySummary(Map<String, dynamic> policy) {
  final parts = <String>[];
  final parallel = policy['max_parallel'];
  if (parallel is int && parallel > 0) parts.add('并发 $parallel');
  final timeout = policy['timeout_minutes'];
  if (timeout is int && timeout > 0) parts.add('超时 $timeout 分钟');
  parts.add(policy['require_approval'] == true ? '执行前审批' : '自动执行');
  final workspaces = policy['workspaces'];
  parts.add(
    workspaces is List && workspaces.isNotEmpty
        ? '开放 ${workspaces.length} 个目录'
        : '仅默认工作区',
  );
  return parts.join(' · ');
}

/// 白名单目录：手机端指派时只能从中选，越界会被桌面拒绝。
List<Map<String, dynamic>> policyWorkspaces(Map<String, dynamic> policy) {
  final value = policy['workspaces'];
  if (value is! List) return const [];
  return value.whereType<Map<String, dynamic>>().toList();
}
