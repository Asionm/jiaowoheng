import 'dart:convert';
import 'dart:typed_data';

import '../../shared/api/client.dart';

/// 信风的手机侧接口：设备、任务指派与进度。
/// 绑定走信风界面里的账号密码登录，这里不再有配对码。
///
/// 响应类型全部来自 shared/api 的生成契约，字段不在这里手写第二套。
class DesktopApi {
  DesktopApi(this.client);
  final ApiClient client;

  /// 桌面回传的图片按产物 id 缓存：详情每次刷新都会重建卡片，同一张图不回读第二遍。
  final _artifactImages = <String, Uint8List>{};

  Future<BridgeStatus> status() async =>
      BridgeStatus.fromJson(await client.object('/bridge/status'));

  Future<List<DeviceInfo>> devices() async =>
      (await client.list('/bridge/devices'))
          .map((v) => DeviceInfo.fromJson(v as Map<String, dynamic>))
          .toList();

  Future<DeviceInfo> renameDevice(String deviceId, String name) async =>
      DeviceInfo.fromJson(
        await client.object(
          '/bridge/devices/$deviceId',
          method: 'PATCH',
          body: {'name': name},
        ),
      );

  Future<void> revokeDevice(String deviceId) =>
      client.request('/bridge/devices/$deviceId', method: 'DELETE');

  /// state 传 'active' 取未结束任务，传具体状态取该状态，null 取全部历史。
  Future<List<TaskRun>> tasks({
    String? state,
    String? deviceId,
    String? origin,
    int limit = 30,
    int offset = 0,
    String? todoId,
  }) async {
    final query = [
      if (state != null) 'state=$state',
      if (deviceId != null) 'device_id=$deviceId',
      if (origin != null) 'origin=$origin',
      'limit=$limit',
      'offset=$offset',
      if (todoId != null) 'todo_id=${Uri.encodeQueryComponent(todoId)}',
    ].join('&');
    return (await client.list('/bridge/tasks?$query'))
        .map((v) => TaskRun.fromJson(v as Map<String, dynamic>))
        .toList();
  }

  /// 详情带事件分页；cursor 用上一次返回的 next_cursor 续读。
  Future<BridgeTaskDetail> detail(String taskId, {int cursor = 0}) async =>
      BridgeTaskDetail.fromJson({
        // 旧服务没有关联待办的展示字段，读取历史报告仍可用。
        'todos': const <dynamic>[],
        ...await client.object('/bridge/tasks/$taskId?cursor=$cursor'),
      });

  /// 产物图片的字节：桌面把截图直传上云，这里取回来内联显示。
  /// 取不到（旧服务端、图已被删除）返回 null，由界面如实提示，不显示假图。
  Future<Uint8List?> artifactImage(String taskId, String artifactId) async {
    final cached = _artifactImages[artifactId];
    if (cached != null) return cached;
    try {
      final image = ArtifactImage.fromJson(
        await client.object('/bridge/tasks/$taskId/artifacts/$artifactId/image'),
      );
      final bytes = base64Decode(image.data_base64);
      _artifactImages[artifactId] = bytes;
      return bytes;
    } catch (_) {
      return null;
    }
  }

  Future<TaskRun> assign({
    required String deviceId,
    required String agent,
    required String title,
    required String prompt,
    String workdir = '',
    String permissionMode = 'auto',
    String origin = 'manual',
    String? originRef,
    String? idempotencyKey,
  }) async => TaskRun.fromJson(
    await client.object(
      '/bridge/tasks',
      method: 'POST',
      body: {
        'device_id': deviceId,
        'agent': agent,
        'title': title,
        'prompt': prompt,
        // 空串 = 「Agent 默认目录」：不发 workdir，落点由桌面决定
        // （默认工作区下按任务建子文件夹）。
        if (workdir.isNotEmpty) 'workdir': workdir,
        'permission_mode': permissionMode,
        'origin': origin,
        'origin_ref': originRef,
        'idempotency_key': idempotencyKey,
      },
      timeout: const Duration(seconds: 20),
    ),
  );

  Future<TaskRun> cancel(String taskId) async => TaskRun.fromJson(
    await client.object('/bridge/tasks/$taskId/cancel', method: 'POST'),
  );

  /// 删除一个已结束任务（含过程事件与产物记录）；运行中的任务服务端回 409，先取消。
  Future<void> deleteTask(String taskId) =>
      client.request('/bridge/tasks/$taskId', method: 'DELETE');

  Future<void> bindTodo(String taskId, String todoId) => client.request(
    '/bridge/tasks/$taskId/todo',
    method: 'POST',
    body: {'todo_id': todoId},
  );

  Future<void> acceptResult(String taskId, BridgeLinkedTodo todo) =>
      client.request(
        '/bridge/tasks/$taskId/accept',
        method: 'POST',
        body: {'todo_id': todo.id, 'version': todo.version},
      );

  /// 远程表态：云端只记录决定并推给桌面，闸门与执行仍在那台机器上。
  Future<TaskRun> decide(
    String taskId, {
    required bool approved,
    String reason = '',
  }) async => TaskRun.fromJson(
    await client.object(
      '/bridge/tasks/$taskId/${approved ? 'approve' : 'deny'}',
      method: 'POST',
      body: {'reason': reason},
    ),
  );

  /// 运行中追加指令；任务已结束时服务端返回 409，界面应改为重新指派。
  Future<TaskEvent> sendInput(String taskId, String text) async =>
      TaskEvent.fromJson(
        await client.object(
          '/bridge/tasks/$taskId/input',
          method: 'POST',
          body: {'text': text},
        ),
      );

  /// NDJSON 进度流：meta → delta* → done | waiting。传输层不支持时调用方回退轮询。
  Stream<AgentStreamEvent> progress(String taskId, int cursor) =>
      client.streamEvents(
        '/bridge/tasks/$taskId/stream',
        body: {'cursor': cursor, 'wait_seconds': 45},
        timeout: const Duration(minutes: 10),
      );
}
