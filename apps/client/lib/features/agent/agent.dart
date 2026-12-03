import 'dart:async';
import 'dart:convert';

import 'package:flutter_markdown/flutter_markdown.dart';
import 'package:image_picker/image_picker.dart';
import 'package:material_ui/material_ui.dart';
import 'package:uuid/uuid.dart';
import 'package:flutter/services.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import '../../shared/ui/card_stack.dart';
import '../desktop/public.dart' show isActiveTask, taskStateColor;
import '../life_capture/public.dart' show DemoLifeFragmentCard;
import 'draft_native.dart'
    if (dart.library.js_interop) 'draft_web.dart'
    as storage;
import 'proactive_native.dart'
    if (dart.library.js_interop) 'proactive_web.dart'
    as proactive;

part 'chat_controller.dart';
part 'chat_actions.dart';
part 'chat_initiative.dart';
part 'chat_messages.dart';
part 'chat_desktop.dart';

class AgentPage extends StatelessWidget {
  const AgentPage({
    required this.controller,
    required this.navigate,
    this.discover,
    this.active = true,
    this.timezone = 'Asia/Shanghai',
    super.key,
  });
  final AgentController controller;
  final ValueChanged<int> navigate;
  final VoidCallback? discover;
  final bool active;
  final String timezone;

  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: controller,
    builder: (context, _) => RefreshIndicator(
      onRefresh: controller.load,
      child: ListView(
        controller: controller.scroll,
        physics: const AlwaysScrollableScrollPhysics(),
        keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
        padding: const EdgeInsets.fromLTRB(20, 12, 20, 24),
        children: [
          // 首页做减法：一行问候 + 新对话入口，其余交给下面的主动卡。
          Row(
            crossAxisAlignment: CrossAxisAlignment.center,
            children: [
              Expanded(
                child: Text(
                  _greeting(),
                  style: TextStyle(
                    fontSize: controller.showsPanel ? 28 : 22,
                    fontWeight: FontWeight.w700,
                    height: 1.3,
                  ),
                ),
              ),
              IconButton(
                tooltip: '任务工作台',
                onPressed: () => controller.onClientAction?.call({
                  'client_action': 'open_desktop',
                }),
                icon: const Icon(Icons.desktop_windows_outlined, size: 21),
              ),
              IconButton(
                tooltip: '开始新一轮',
                onPressed: controller.openPanel,
                icon: const Icon(Icons.add_comment_outlined, size: 22),
              ),
            ],
          ),
          if (controller.loading)
            const Center(
              child: Padding(
                padding: EdgeInsets.all(20),
                child: CircularProgressIndicator(),
              ),
            )
          else if (controller.showsPanel)
            ..._panel()
          else ...[
            // 聚焦本轮时，顶部入口展开更早的聊天记录。
            if (controller.canExpandHistory)
              Center(
                child: TextButton.icon(
                  onPressed: controller.showHistory,
                  icon: const Icon(Icons.expand_less, size: 18),
                  label: const Text('查看更早的聊天'),
                ),
              )
            else if (controller.hasMore)
              Center(
                child: controller.loadingMore
                    ? const Padding(
                        padding: EdgeInsets.all(12),
                        child: SizedBox(
                          width: 16,
                          height: 16,
                          child: CircularProgressIndicator(strokeWidth: 2),
                        ),
                      )
                    : TextButton.icon(
                        onPressed: controller.loadMore,
                        icon: const Icon(Icons.expand_less, size: 18),
                        label: const Text('查看更早'),
                      ),
              ),
            for (final message in controller.visibleMessages) ...[
              GestureDetector(
                onLongPress: () =>
                    _showMessageMenu(context, message, controller),
                child: _MessageBubble(
                  content: message.content,
                  isUser: message.role == 'user',
                  attachmentId: message.attachment_id,
                  controller: controller,
                  message: message,
                ),
              ),
              for (final action in controller.cardsFor(message))
                _ActionCard(controller: controller, action: action),
            ],
            if (controller.busy && !controller.replyReceived) ...[
              if (controller._pendingMessageId == null)
                _MessageBubble(
                  content: controller.pendingText ?? '',
                  isUser: true,
                  localImageBytes: controller.pendingSentImage,
                  controller: controller,
                ),
              if (controller.streamText != null &&
                  controller.streamText!.isNotEmpty)
                _MessageBubble(
                  content: controller.streamText!,
                  isUser: false,
                  controller: controller,
                ),
              Padding(
                padding: const EdgeInsets.symmetric(vertical: 8),
                child: Row(
                  children: [
                    const SizedBox(
                      width: 16,
                      height: 16,
                      child: CircularProgressIndicator(strokeWidth: 2),
                    ),
                    const SizedBox(width: 10),
                    Text(
                      (controller.streamText ?? '').isEmpty
                          ? '正在整理回复…'
                          : '正在输出…',
                      style: const TextStyle(color: muted),
                    ),
                    const Spacer(),
                    IconButton(
                      tooltip: '停止生成',
                      onPressed: controller.stopGeneration,
                      icon: const Icon(
                        Icons.stop_circle_outlined,
                        size: 22,
                        color: sage,
                      ),
                    ),
                  ],
                ),
              ),
            ],
          ],
          // 面板态把待确认卡片和提示放在首屏顶部，这里只服务聊天态。
          if (!controller.showsPanel) ...[
            for (final action in controller.actions.where(
              (a) =>
                  !controller.messages.any((m) => m.id == a.source_message_id),
            ))
              _ActionCard(controller: controller, action: action),
            ..._statusNotices(),
          ],
        ],
      ),
    ),
  );

  List<Widget> _statusNotices() => [
    if (controller.actionsError != null)
      ErrorNotice(controller.actionsError!, retry: controller.refreshActions),
    if (controller.notice != null)
      Padding(
        padding: const EdgeInsets.symmetric(vertical: 8),
        child: Text(controller.notice!, style: const TextStyle(color: muted)),
      ),
    if (controller.error != null)
      ErrorNotice(controller.error!, retry: controller.retryFailed),
  ];

  /// 没有聊天记录时的 Panel 首屏：问候 + 入口 + 建议开场。
  List<Widget> _panel() {
    final initiative = controller.initiative;
    return [
      // 面板态的稳定标记（测试用来区分"欢迎面板"和"聊天记录"两种视图）。
      const SizedBox(key: ValueKey('agent-welcome'), width: 0, height: 0),
      // 待确认的操作卡排在面板最前：面板不渲染聊天消息，放到底部就等于看不见。
      for (final action in controller.panelCards)
        _ActionCard(controller: controller, action: action),
      ..._statusNotices(),
      if (controller.desktopTasks.isNotEmpty)
        _DesktopActivityCard(controller: controller),
      // 首屏由智能体开场：先自陈看到的现状，再问此刻该问的那一句。
      if (initiative != null)
        _InitiativeCard(
          controller: controller,
          data: initiative,
          navigate: navigate,
          active: active,
          timezone: timezone,
        )
      else
        AppCardStack(
          key: const ValueKey('home-card-stack'),
          cards: [
            CardStackEntry(
              'welcome',
              (_) => _LegacyHeroCard(
                controller: controller,
                greeting: _greeting(),
                navigate: navigate,
              ),
            ),
            CardStackEntry(
              'fragment',
              (front) => DemoLifeFragmentCard(
                accountKey: controller.userId ?? 'preview',
                timezone: timezone,
                active: active && front,
              ),
            ),
          ],
        ),
      Align(
        alignment: Alignment.centerLeft,
        child: ActionChip(
          label: const Text('灵感'),
          avatar: const Icon(Icons.auto_awesome_outlined, size: 16),
          onPressed: discover ?? () => navigate(1),
        ),
      ),
      // 已有聊天记录时，从面板回到聊天视图的入口。
      if (controller.messages.isNotEmpty)
        Center(
          child: TextButton.icon(
            onPressed: controller.closePanel,
            icon: const Icon(Icons.forum_outlined, size: 18),
            label: const Text('查看聊天记录'),
          ),
        ),
    ];
  }

  String _greeting() {
    final hour = DateTime.now().hour;
    return hour < 5
        ? '夜深了'
        : hour < 11
        ? '早上好'
        : hour < 13
        ? '中午好'
        : hour < 18
        ? '下午好'
        : '晚上好';
  }
}

/// Watch presentation reuses the same conversation state and confirmation cards.
class CompactAgentPage extends StatelessWidget {
  const CompactAgentPage({
    required this.controller,
    required this.onDiscover,
    super.key,
  });
  final AgentController controller;
  final Future<void> Function() onDiscover;
  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: controller,
    builder: (context, _) => ListView(
      controller: controller.scroll,
      padding: const EdgeInsets.fromLTRB(10, 4, 10, 20),
      keyboardDismissBehavior: ScrollViewKeyboardDismissBehavior.onDrag,
      children: [
        if (controller.loading) const LinearProgressIndicator(),
        if (controller.showsPanel) ...[
          for (final action in controller.panelCards)
            _ActionCard(controller: controller, action: action),
          if (controller.panelCards.isEmpty) const Text('想聊点什么？'),
          if (controller.messages.isNotEmpty)
            TextButton(
              onPressed: controller.closePanel,
              child: const Text('查看聊天记录'),
            ),
        ] else ...[
          if (controller.canExpandHistory || controller.hasMore)
            TextButton(
              onPressed: controller.canExpandHistory
                  ? controller.showHistory
                  : controller.loadMore,
              child: const Text('更早的聊天'),
            ),
          for (final message in controller.visibleMessages) ...[
            _MessageBubble(
              content: message.content,
              isUser: message.role == 'user',
              attachmentId: message.attachment_id,
              controller: controller,
              message: message,
            ),
            for (final action in controller.cardsFor(message))
              _ActionCard(controller: controller, action: action),
          ],
          for (final action in controller.actions.where(
            (a) => !controller.messages.any((m) => m.id == a.source_message_id),
          ))
            _ActionCard(controller: controller, action: action),
        ],
        if (controller.busy && !controller.replyReceived) ...[
          if (controller._pendingMessageId == null)
            _MessageBubble(
              content: controller.pendingText ?? '',
              isUser: true,
              controller: controller,
            ),
          if ((controller.streamText ?? '').isNotEmpty)
            Text(controller.streamText!),
          const LinearProgressIndicator(),
          TextButton(
            onPressed: controller.stopGeneration,
            child: const Text('停止生成'),
          ),
        ],
        if (controller.error != null)
          ErrorNotice(controller.error!, retry: controller.retryFailed),
        if (controller.actionsError != null)
          ErrorNotice(
            controller.actionsError!,
            retry: controller.refreshActions,
          ),
        if (controller.notice != null) Text(controller.notice!),
        const SizedBox(height: 8),
        TextField(
          controller: controller.draft,
          focusNode: controller.inputFocus,
          minLines: 1,
          maxLines: 4,
          maxLength: 4000,
          decoration: const InputDecoration(
            labelText: '想说点什么',
            counterText: '',
          ),
        ),
        const SizedBox(height: 8),
        FilledButton(
          onPressed: controller.busy
              ? null
              : () {
                  FocusScope.of(context).unfocus();
                  controller.send();
                },
          child: const Text('发送'),
        ),
        TextButton(onPressed: onDiscover, child: const Text('找点灵感')),
      ],
    ),
  );
}

class AgentComposer extends StatelessWidget {
  const AgentComposer({
    required this.controller,
    required this.onSend,
    super.key,
  });
  final AgentController controller;
  final VoidCallback onSend;
  @override
  Widget build(BuildContext context) => AnimatedBuilder(
    animation: controller,
    builder: (context, _) => Container(
      padding: const EdgeInsets.fromLTRB(16, 10, 16, 12),
      decoration: const BoxDecoration(
        color: canvas,
        border: Border(top: BorderSide(color: line)),
      ),
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          if (controller.desktopReportDraft != null)
            Row(
              children: [
                const Expanded(
                  child: Text(
                    '桌面报告已准备好，现有草稿已保留',
                    style: TextStyle(fontSize: 12, color: muted),
                  ),
                ),
                TextButton(
                  onPressed: controller.appendDesktopReport,
                  child: const Text('带入报告'),
                ),
                IconButton(
                  tooltip: '暂不带入报告',
                  onPressed: () {
                    controller.desktopReportDraft = null;
                    controller.changed();
                  },
                  icon: const Icon(Icons.close, size: 16),
                ),
              ],
            ),
          if (controller.editingMessage != null)
            Row(
              children: [
                const Expanded(
                  child: Text(
                    '编辑后作为新消息发送，原对话保留',
                    style: TextStyle(fontSize: 12, color: muted),
                  ),
                ),
                TextButton(
                  onPressed: controller.busy ? null : controller.cancelEditing,
                  child: const Text('取消编辑'),
                ),
              ],
            ),
          if (controller.pendingSignals.isNotEmpty ||
              controller.inheritedRefs.isNotEmpty)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Row(
                children: [
                  Expanded(
                    child: Text(
                      controller.pendingSignals.isEmpty
                          ? '附带原消息样例记录'
                          : controller.pendingSignals
                                .map(
                                  (s) =>
                                      '${s.kind == 'voice' ? '语音转写样例' : '位置样例'} · ${s.content}',
                                )
                                .join('\n'),
                      maxLines: 3,
                      overflow: TextOverflow.ellipsis,
                      style: const TextStyle(fontSize: 12, color: muted),
                    ),
                  ),
                  IconButton(
                    tooltip: '移除样例记录',
                    onPressed: controller.busy ? null : controller.clearSignals,
                    icon: const Icon(Icons.close),
                  ),
                ],
              ),
            ),
          // 待发送图片预览；点 × 移除。
          if (controller.pendingImageBytes != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: Row(
                children: [
                  ClipRRect(
                    borderRadius: BorderRadius.circular(10),
                    child: Image.memory(
                      controller.pendingImageBytes!,
                      width: 56,
                      height: 56,
                      fit: BoxFit.cover,
                    ),
                  ),
                  const SizedBox(width: 10),
                  const Expanded(
                    child: Text(
                      '随消息发送给交我衡看看',
                      style: TextStyle(fontSize: 12, color: muted),
                    ),
                  ),
                  IconButton(
                    tooltip: '移除图片',
                    visualDensity: VisualDensity.compact,
                    onPressed: controller.clearPendingImage,
                    icon: const Icon(Icons.close, size: 18),
                  ),
                ],
              ),
            ),
          Row(
            crossAxisAlignment: CrossAxisAlignment.end,
            children: [
              Expanded(
                child: Focus(
                  onKeyEvent: (node, event) {
                    if (event is! KeyDownEvent ||
                        event.logicalKey != LogicalKeyboardKey.enter ||
                        (controller.draft.value.composing.isValid &&
                            !controller.draft.value.composing.isCollapsed)) {
                      return KeyEventResult.ignored;
                    }
                    if (HardwareKeyboard.instance.isShiftPressed) {
                      final value = controller.draft.value;
                      final selection = value.selection;
                      final start = selection.isValid
                          ? selection.start
                          : value.text.length;
                      final end = selection.isValid
                          ? selection.end
                          : value.text.length;
                      final text = value.text.replaceRange(start, end, '\n');
                      if (text.length <= 4000) {
                        controller.draft.value = TextEditingValue(
                          text: text,
                          selection: TextSelection.collapsed(offset: start + 1),
                        );
                      }
                      return KeyEventResult.handled;
                    }
                    if (!controller.busy && !controller.loading) onSend();
                    return KeyEventResult.handled;
                  },
                  child: TextField(
                    controller: controller.draft,
                    focusNode: controller.inputFocus,
                    minLines: 1,
                    maxLines: 6,
                    maxLength: 4000,
                    decoration: InputDecoration(
                      hintText: controller.pendingImageBytes != null
                          ? '给这张图配句话，或直接发送…'
                          : '例如：帮我回顾最近的记录…',
                      counterText: '',
                      isDense: true,
                      prefixIcon: IconButton(
                        tooltip: '添加附件和样例记录',
                        onPressed: controller.busy
                            ? null
                            : () => _chooseAttachment(context, controller),
                        icon: const Icon(Icons.add, size: 20, color: sage),
                      ),
                    ),
                    textInputAction: TextInputAction.newline,
                    onSubmitted: (_) {
                      if (!controller.busy && !controller.loading) onSend();
                    },
                  ),
                ),
              ),
              const SizedBox(width: 10),
              ValueListenableBuilder(
                valueListenable: controller.draft,
                builder: (context, value, _) => SizedBox(
                  width: 48,
                  height: 48,
                  child: IconButton.filled(
                    tooltip: controller.busy ? '停止生成' : '发送消息',
                    style: IconButton.styleFrom(
                      shape: RoundedRectangleBorder(
                        borderRadius: BorderRadius.circular(14),
                      ),
                    ),
                    onPressed: controller.busy
                        ? controller.stopGeneration
                        : controller.loading ||
                              (value.text.trim().isEmpty &&
                                  controller.pendingImageBytes == null &&
                                  controller.pendingSignals.isEmpty &&
                                  controller.inheritedRefs.isEmpty)
                        ? null
                        : onSend,
                    icon: controller.busy
                        ? const Icon(Icons.stop_rounded, size: 24)
                        : const Icon(Icons.arrow_upward, size: 22),
                  ),
                ),
              ),
            ],
          ),
        ],
      ),
    ),
  );
}

Future<void> _chooseAttachment(
  BuildContext context,
  AgentController controller,
) async {
  final choice = await showModalBottomSheet<String>(
    context: context,
    useSafeArea: true,
    builder: (context) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          ListTile(
            leading: const Icon(Icons.photo_camera_outlined),
            title: const Text('拍照'),
            onTap: () => Navigator.pop(context, 'camera'),
          ),
          ListTile(
            leading: const Icon(Icons.photo_library_outlined),
            title: const Text('选择图片'),
            onTap: () => Navigator.pop(context, 'gallery'),
          ),
          ListTile(
            leading: const Icon(Icons.mic_none),
            title: const Text('载入语音转写样例'),
            subtitle: const Text('演示数据'),
            onTap: () => Navigator.pop(context, 'voice'),
          ),
          ListTile(
            leading: const Icon(Icons.location_on_outlined),
            title: const Text('载入位置样例'),
            subtitle: const Text('演示数据'),
            onTap: () => Navigator.pop(context, 'location'),
          ),
        ],
      ),
    ),
  );
  if (choice == 'camera' || choice == 'gallery') {
    await controller.pickImage(
      choice == 'camera' ? ImageSource.camera : ImageSource.gallery,
    );
  } else if (choice != null) {
    await controller.loadSignal(choice);
  }
}
