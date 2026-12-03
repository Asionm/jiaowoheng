import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import 'desktop_api.dart';
import 'desktop_labels.dart';

/// 弹出指派表单。设备离线或未配对时不发起请求，免得桌面永远收不到。
Future<TaskRun?> showDesktopAssignSheet(
  BuildContext context,
  DesktopApi api, {
  required List<DeviceInfo> devices,
  String initialTitle = '',
  String initialPrompt = '',
  String origin = 'manual',
  String? originRef,
}) {
  final online = devices.where((device) => device.online).toList();
  return showAppBottomSheet<TaskRun>(
    context: context,
    isScrollControlled: true,
    builder: (context) => online.isEmpty
        ? const _OfflineNotice()
        : _AssignForm(
            api: api,
            devices: online,
            initialTitle: initialTitle,
            initialPrompt: initialPrompt,
            origin: origin,
            originRef: originRef,
          ),
  );
}

class _OfflineNotice extends StatelessWidget {
  const _OfflineNotice();
  @override
  Widget build(BuildContext context) => Padding(
    padding: const EdgeInsets.fromLTRB(20, 20, 20, 32),
    child: Column(
      mainAxisSize: MainAxisSize.min,
      crossAxisAlignment: CrossAxisAlignment.stretch,
      children: [
        const Text(
          '桌面不在线',
          style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
        ),
        const SizedBox(height: 8),
        const Text(
          '在电脑上打开「交我衡」并登录，上线后再指派。'
          '任务会留在云端排队，不会丢，但要等桌面来取。',
          style: TextStyle(fontSize: 13, height: 1.6, color: muted),
        ),
        const SizedBox(height: 14),
        FilledButton(
          onPressed: () => Navigator.of(context).pop(),
          child: const Text('知道了'),
        ),
      ],
    ),
  );
}

class _AssignForm extends StatefulWidget {
  const _AssignForm({
    required this.api,
    required this.devices,
    required this.initialTitle,
    required this.initialPrompt,
    required this.origin,
    required this.originRef,
  });
  final DesktopApi api;
  final List<DeviceInfo> devices;
  final String initialTitle;
  final String initialPrompt;
  final String origin;
  final String? originRef;
  @override
  State<_AssignForm> createState() => _AssignFormState();
}

class _AssignFormState extends State<_AssignForm> {
  late DeviceInfo _device = widget.devices.first;
  late String _agentId = _firstAgentId(_device);
  late String _workdir = _defaultWorkdir(_device, _agentId);
  late bool _ask = _device.policy['require_approval'] == true;
  final _title = TextEditingController();
  final _prompt = TextEditingController();
  // 一次弹层一个 nonce：连点或重试合并成同一任务，事后重新指派仍是新任务。
  final _nonce = DateTime.now().microsecondsSinceEpoch;
  bool _saving = false;
  String? _error;

  @override
  void initState() {
    super.initState();
    _title.text = widget.initialTitle;
    _prompt.text = widget.initialPrompt;
  }

  @override
  void dispose() {
    _title.dispose();
    _prompt.dispose();
    super.dispose();
  }

  static List<DeviceAgent> _agents(DeviceInfo device) =>
      device.agents.where((agent) => agent.available).toList();

  static String _firstAgentId(DeviceInfo device) =>
      _agents(device).isEmpty ? '' : _agents(device).first.id;

  /// 目录候选：桌面白名单在前，「Agent 默认目录」用空值代表交给桌面决定
  /// （桌面会在自己的默认工作区下按任务建子文件夹，不在根里裸跑）。
  static List<(String, String)> _workdirs(DeviceInfo device, String agentId) {
    final options = <(String, String)>[];
    for (final workspace in policyWorkspaces(device.policy)) {
      final path = '${workspace['path'] ?? ''}';
      if (path.isEmpty) continue;
      final label = '${workspace['label'] ?? ''}';
      final writable = workspace['writable'] != false;
      options.add((
        path,
        '${label.isEmpty ? path.split('/').last : label}'
            '${writable ? '' : '（只读）'}',
      ));
    }
    if (agentId.isNotEmpty) {
      // 「Agent 默认目录」不再回传桌面报的路径：早先这里会把 runs 目录当 workdir
      // 发下去，桌面策略直接拒绝（不在白名单/工作区根内）。空值 = 交给桌面决定。
      options.add(('', '新建独立任务目录'));
    }
    return options;
  }

  static String _defaultWorkdir(DeviceInfo device, String agentId) {
    return ''; // 默认独立任务目录，修改已有项目时由用户明确选仓库。
  }

  void _selectDevice(DeviceInfo device) {
    final agentId = _firstAgentId(device);
    setState(() {
      _device = device;
      _agentId = agentId;
      _workdir = _defaultWorkdir(device, agentId);
      _ask = device.policy['require_approval'] == true;
      _error = null;
    });
  }

  Future<void> _submit() async {
    final title = _title.text.trim();
    final prompt = _prompt.text.trim();
    if (_agentId.isEmpty) {
      setState(() => _error = '这台电脑当前没有可用的 Agent');
      return;
    }
    if (title.isEmpty || prompt.isEmpty) {
      setState(() => _error = '请补充任务标题和具体要求');
      return;
    }
    setState(() {
      _saving = true;
      _error = null;
    });
    try {
      final task = await widget.api.assign(
        deviceId: _device.id,
        agent: _agentId,
        title: title,
        prompt: prompt,
        workdir: _workdir,
        permissionMode: _ask ? 'ask' : 'auto',
        origin: widget.origin,
        originRef: widget.originRef,
        // 只给待办/AI 来源带上幂等键：同一次弹层重复点击不该产生第二个任务。
        idempotencyKey: 'dispatch-$_nonce',
      );
      if (mounted) Navigator.of(context).pop(task);
    } on ApiException catch (e) {
      // 422 多半是目录不在白名单里，这句话必须在手机上看见。
      if (mounted) {
        setState(() {
          _saving = false;
          _error = e.message;
        });
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _saving = false;
          _error = e.toString();
        });
      }
    }
  }

  @override
  Widget build(BuildContext context) {
    final agents = _agents(_device);
    final workdirs = _workdirs(_device, _agentId);
    final forced = _device.policy['require_approval'] == true;
    return Padding(
      padding: EdgeInsets.only(
        left: 20,
        right: 20,
        top: 20,
        bottom: MediaQuery.of(context).viewInsets.bottom + 20,
      ),
      child: SingleChildScrollView(
        child: Column(
          mainAxisSize: MainAxisSize.min,
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            Row(
              children: [
                const Expanded(
                  child: Text(
                    '指派给桌面 Agent',
                    style: TextStyle(fontSize: 18, fontWeight: FontWeight.bold),
                  ),
                ),
                IconButton(
                  tooltip: '关闭',
                  onPressed: () => Navigator.of(context).pop(),
                  icon: const Icon(Icons.close),
                ),
              ],
            ),
            const SizedBox(height: 6),
            if (widget.originRef != null)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Text(
                  '${originLabel(widget.origin)} · ${_device.name}',
                  style: const TextStyle(fontSize: 12, color: sage),
                ),
              ),
            if (_device.agents.length > agents.length)
              Padding(
                padding: const EdgeInsets.only(bottom: 8),
                child: Text(
                  '这台电脑报告了 ${_device.agents.length} 个 Agent，'
                  '${_device.agents.length - agents.length} 个当前不可用。',
                  style: const TextStyle(fontSize: 12, color: muted),
                ),
              ),
            if (widget.devices.length > 1) ...[
              const FieldLabel('设备'),
              Wrap(
                spacing: 8,
                runSpacing: 8,
                children: [
                  for (final device in widget.devices)
                    ChoiceChip(
                      label: Text(device.name),
                      selected: device.id == _device.id,
                      onSelected: (_) => _selectDevice(device),
                    ),
                ],
              ),
              const SizedBox(height: 12),
            ],
            const FieldLabel('Agent'),
            DropdownButtonFormField<String>(
              initialValue: _agentId,
              isExpanded: true,
              icon: const Icon(Icons.expand_more, size: 20, color: sage),
              dropdownColor: Colors.white,
              borderRadius: BorderRadius.circular(12),
              style: const TextStyle(fontSize: 14, color: ink),
              decoration: const InputDecoration(),
              items: [
                for (final agent in agents)
                  DropdownMenuItem(
                    value: agent.id,
                    child: Text(agentChipLabel(agent)),
                  ),
              ],
              onChanged: agents.isEmpty || _saving
                  ? null
                  : (value) => setState(() {
                      if (value != null) _agentId = value;
                      _workdir = _defaultWorkdir(_device, _agentId);
                    }),
            ),
            const SizedBox(height: 12),
            TextField(
              controller: _title,
              maxLength: 120,
              enabled: !_saving,
              decoration: const InputDecoration(
                labelText: '任务标题',
                counterText: '',
              ),
            ),
            const SizedBox(height: 4),
            TextField(
              controller: _prompt,
              maxLength: 8000,
              minLines: 3,
              maxLines: 6,
              enabled: !_saving,
              decoration: const InputDecoration(
                labelText: '任务要求与验收方式',
                hintText: '说清目标、范围和验收标准，例如：修掉 CI 里偶发的 flaky 用例并给出验证',
                counterText: '',
              ),
            ),
            const SizedBox(height: 4),
            const FieldLabel('在哪里执行'),
            if (workdirs.isEmpty)
              const Text(
                '这台电脑只开放了信风自己的运行目录；'
                '要在真实仓库里改代码，需在桌面配置的 workspaces 里加上该目录。',
                style: TextStyle(fontSize: 12, height: 1.6, color: muted),
              )
            else
              DropdownButtonFormField<String>(
                initialValue: _workdir,
                isExpanded: true,
                icon: const Icon(Icons.expand_more, size: 20, color: sage),
                dropdownColor: Colors.white,
                borderRadius: BorderRadius.circular(12),
                style: const TextStyle(fontSize: 13, color: ink),
                decoration: const InputDecoration(),
                items: [
                  for (final (path, label) in workdirs)
                    DropdownMenuItem(
                      value: path,
                      child: Text(
                        label,
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis,
                      ),
                    ),
                ],
                onChanged: _saving
                    ? null
                    : (value) => setState(() => _workdir = value ?? ''),
              ),
            SwitchListTile(
              contentPadding: EdgeInsets.zero,
              title: const Text('执行前要我批准', style: TextStyle(fontSize: 14)),
              subtitle: Text(
                forced
                    ? '这台电脑要求逐个审批，手机无法绕过'
                    : '打开后 Agent 动手前先等一次审批（执行 shell 命令时桌面一定会问）',
                style: const TextStyle(fontSize: 12),
              ),
              value: forced || _ask,
              onChanged: forced || _saving
                  ? null
                  : (value) => setState(() => _ask = value),
            ),
            if (_error != null) ErrorNotice(_error!),
            const SizedBox(height: 10),
            FilledButton(
              onPressed: _saving || agents.isEmpty ? null : _submit,
              child: Text(_saving ? '下发中…' : '确认并派单'),
            ),
          ],
        ),
      ),
    );
  }
}
