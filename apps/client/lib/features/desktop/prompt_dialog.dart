import 'package:material_ui/material_ui.dart';

/// 一行输入的弹层，返回去掉首尾空格的文本；取消返回 null。
///
/// 控制器由对话框自己持有：showDialog 的 future 在点下的那一刻就完成，
/// 退场动画期间输入框还在组件树上，调用方在那一瞬间 dispose 会撞上已释放的控制器。
Future<String?> promptDialog(
  BuildContext context, {
  required String title,
  String message = '',
  String labelText = '',
  String initialText = '',
  int maxLength = 60,
  String confirmLabel = '保存',
  String cancelLabel = '取消',
}) => showDialog<String>(
  context: context,
  builder: (context) => _PromptDialog(
    title: title,
    message: message,
    labelText: labelText,
    initialText: initialText,
    maxLength: maxLength,
    confirmLabel: confirmLabel,
    cancelLabel: cancelLabel,
  ),
);

class _PromptDialog extends StatefulWidget {
  const _PromptDialog({
    required this.title,
    required this.message,
    required this.labelText,
    required this.initialText,
    required this.maxLength,
    required this.confirmLabel,
    required this.cancelLabel,
  });
  final String title;
  final String message;
  final String labelText;
  final String initialText;
  final int maxLength;
  final String confirmLabel;
  final String cancelLabel;
  @override
  State<_PromptDialog> createState() => _PromptDialogState();
}

class _PromptDialogState extends State<_PromptDialog> {
  late final _input = TextEditingController(text: widget.initialText);

  @override
  void dispose() {
    _input.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => AlertDialog(
    title: Text(widget.title),
    content: Column(
      mainAxisSize: MainAxisSize.min,
      children: [
        if (widget.message.isNotEmpty) ...[
          Text(
            widget.message,
            style: const TextStyle(fontSize: 13, height: 1.6),
          ),
          const SizedBox(height: 10),
        ],
        TextField(
          controller: _input,
          maxLength: widget.maxLength,
          decoration: InputDecoration(
            labelText: widget.labelText.isEmpty ? null : widget.labelText,
            counterText: '',
          ),
        ),
      ],
    ),
    actions: [
      TextButton(
        onPressed: () => Navigator.of(context).pop(),
        child: Text(widget.cancelLabel),
      ),
      FilledButton(
        onPressed: () => Navigator.of(context).pop(_input.text.trim()),
        child: Text(widget.confirmLabel),
      ),
    ],
  );
}
