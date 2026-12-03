part of 'agent.dart';

class _MessageBubble extends StatelessWidget {
  const _MessageBubble({
    required this.content,
    required this.isUser,
    this.attachmentId,
    this.localImageBytes,
    required this.controller,
    this.message,
  });
  final String content;
  final bool isUser;
  final String? attachmentId;
  // 发送中（还没有 attachmentId）的图片：直接显示内存字节。
  final Uint8List? localImageBytes;
  final AgentController controller;
  final Message? message;
  @override
  Widget build(BuildContext context) => Align(
    alignment: isUser ? Alignment.centerRight : Alignment.centerLeft,
    child: Container(
      constraints: BoxConstraints(
        maxWidth: MediaQuery.sizeOf(context).width.clamp(0, 760) * .86,
      ),
      margin: const EdgeInsets.only(top: 8, bottom: 8),
      padding: const EdgeInsets.all(16),
      decoration: BoxDecoration(
        color: isUser ? forest : Colors.white,
        border: isUser ? null : Border.all(color: line),
        borderRadius: BorderRadius.only(
          topLeft: const Radius.circular(18),
          topRight: const Radius.circular(18),
          bottomLeft: Radius.circular(isUser ? 18 : 4),
          bottomRight: Radius.circular(isUser ? 4 : 18),
        ),
      ),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          if (message?.revision_of != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                '编辑重发',
                style: TextStyle(
                  fontSize: 11,
                  color: isUser ? Colors.white70 : muted,
                ),
              ),
            ),
          if (!isUser)
            const Padding(
              padding: EdgeInsets.only(bottom: 6),
              child: Text(
                '交我衡',
                style: TextStyle(
                  fontSize: 12,
                  color: muted,
                  fontWeight: FontWeight.w600,
                ),
              ),
            ),
          if (localImageBytes != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(12),
                child: Image.memory(
                  localImageBytes!,
                  width: 220,
                  fit: BoxFit.cover,
                ),
              ),
            )
          else if (attachmentId != null)
            Padding(
              padding: const EdgeInsets.only(bottom: 8),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(12),
                child: ConstrainedBox(
                  constraints: const BoxConstraints(maxWidth: 260),
                  child: FutureBuilder<Uint8List?>(
                    future: controller.imageBytes(attachmentId!),
                    builder: (context, snapshot) {
                      if (snapshot.data == null) {
                        return const SizedBox(
                          width: 160,
                          height: 110,
                          child: Center(
                            child: Icon(
                              Icons.image_not_supported_outlined,
                              color: muted,
                              size: 26,
                            ),
                          ),
                        );
                      }
                      return Image.memory(
                        snapshot.data!,
                        width: 220,
                        fit: BoxFit.cover,
                      );
                    },
                  ),
                ),
              ),
            ),
          // 纯图片消息的落库占位文本不重复展示。
          if (content.isNotEmpty && content != '（发送了一张图片）')
            // 大模型回复是 Markdown（粗体/列表/代码块等），渲染成富文本。
            Markdown(
              data: content,
              selectable: true,
              softLineBreak: true,
              padding: EdgeInsets.zero,
              shrinkWrap: true,
              styleSheet: MarkdownStyleSheet(
                p: TextStyle(color: isUser ? Colors.white : ink, height: 1.7),
                h1: TextStyle(
                  color: isUser ? Colors.white : ink,
                  fontSize: 18,
                  fontWeight: FontWeight.w700,
                ),
                h2: TextStyle(
                  color: isUser ? Colors.white : ink,
                  fontSize: 16,
                  fontWeight: FontWeight.w700,
                ),
                h3: TextStyle(
                  color: isUser ? Colors.white : ink,
                  fontSize: 15,
                  fontWeight: FontWeight.w700,
                ),
                strong: TextStyle(
                  color: isUser ? Colors.white : ink,
                  fontWeight: FontWeight.w700,
                ),
                em: TextStyle(
                  color: isUser ? Colors.white : ink,
                  fontStyle: FontStyle.italic,
                ),
                listBullet: TextStyle(
                  color: isUser ? Colors.white : ink,
                  height: 1.7,
                ),
                blockquote: TextStyle(color: muted, height: 1.6),
                blockquoteDecoration: BoxDecoration(
                  border: Border(left: BorderSide(color: sage, width: 3)),
                ),
                code: TextStyle(
                  color: isUser ? Colors.white : ink,
                  backgroundColor: isUser ? Colors.white24 : line,
                  fontSize: 13,
                  fontFamily: 'monospace',
                ),
                codeblockDecoration: BoxDecoration(
                  color: isUser ? Colors.white24 : line.withValues(alpha: .5),
                  borderRadius: BorderRadius.circular(8),
                ),
                horizontalRuleDecoration: BoxDecoration(
                  border: Border(top: BorderSide(color: line)),
                ),
              ),
            ),
          if (message != null)
            Padding(
              padding: const EdgeInsets.only(top: 8),
              child: Wrap(
                spacing: 2,
                crossAxisAlignment: WrapCrossAlignment.center,
                children: [
                  IconButton(
                    tooltip: '复制消息',
                    visualDensity: VisualDensity.compact,
                    onPressed: () => _copyMessage(context, message!),
                    icon: Icon(
                      Icons.copy_outlined,
                      size: 16,
                      color: isUser ? Colors.white70 : muted,
                    ),
                  ),
                  if (controller.sourceFor(message!) != null)
                    IconButton(
                      tooltip: isUser ? '编辑重发' : '重新生成',
                      visualDensity: VisualDensity.compact,
                      onPressed: controller.busy
                          ? null
                          : () => isUser
                                ? controller.editMessage(message!)
                                : controller.regenerate(message!),
                      icon: Icon(
                        isUser ? Icons.edit_outlined : Icons.refresh,
                        size: 16,
                        color: isUser ? Colors.white70 : muted,
                      ),
                    ),
                  IconButton(
                    tooltip: '更多消息操作',
                    visualDensity: VisualDensity.compact,
                    onPressed: () =>
                        _showMessageMenu(context, message!, controller),
                    icon: Icon(
                      Icons.more_horiz,
                      size: 18,
                      color: isUser ? Colors.white70 : muted,
                    ),
                  ),
                ],
              ),
            ),
        ],
      ),
    ),
  );
}

Future<void> _copyMessage(BuildContext context, Message message) async {
  try {
    await Clipboard.setData(ClipboardData(text: message.content));
    if (context.mounted) notify(context, '已复制消息');
  } catch (_) {
    if (context.mounted) notify(context, '复制失败，可长按选择文字复制');
  }
}

Future<void> _showMessageMenu(
  BuildContext context,
  Message message,
  AgentController controller,
) async {
  final source = controller.sourceFor(message);
  final choice = await showModalBottomSheet<String>(
    context: context,
    showDragHandle: true,
    builder: (context) => SafeArea(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          ListTile(
            leading: const Icon(Icons.copy_outlined),
            title: const Text('复制消息'),
            onTap: () => Navigator.pop(context, 'copy'),
          ),
          if (source != null) ...[
            ListTile(
              leading: const Icon(Icons.edit_outlined),
              title: const Text('编辑后重新发送'),
              enabled: !controller.busy,
              onTap: () => Navigator.pop(context, 'edit'),
            ),
            ListTile(
              leading: const Icon(Icons.refresh),
              title: const Text('重新生成回复'),
              enabled: !controller.busy,
              onTap: () => Navigator.pop(context, 'regenerate'),
            ),
            ListTile(
              leading: const Icon(Icons.delete_outline),
              title: const Text('删除这轮对话'),
              enabled: !controller.busy,
              onTap: () => Navigator.pop(context, 'delete'),
            ),
          ],
        ],
      ),
    ),
  );
  if (!context.mounted) return;
  switch (choice) {
    case 'copy':
      await _copyMessage(context, message);
    case 'edit':
      await controller.editMessage(source!);
    case 'regenerate':
      await controller.regenerate(message);
    case 'delete':
      final confirmed = await showDialog<bool>(
        context: context,
        builder: (context) => AlertDialog(
          title: const Text('删除这轮对话？'),
          content: const Text('这条消息及其回复会删除；待确认操作会取消，已经保存的业务记录会保留。'),
          actions: [
            TextButton(
              onPressed: () => Navigator.pop(context, false),
              child: const Text('取消'),
            ),
            FilledButton(
              onPressed: () => Navigator.pop(context, true),
              child: const Text('确认删除'),
            ),
          ],
        ),
      );
      if (confirmed == true) await controller.deleteTurn(message);
  }
}
