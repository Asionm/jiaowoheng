import 'package:flutter/foundation.dart';
import 'package:material_ui/material_ui.dart';

import '../../shared/api/client.dart';
import '../../shared/ui/components.dart';
import '../distribution/public.dart';
import '../../shared/ui/watch_layout.dart';
import 'session.dart';

class LoginPage extends StatefulWidget {
  const LoginPage({
    required this.api,
    required this.onLogin,
    this.initialError,
    this.initialRegistering = false,
    super.key,
  });
  final IdentityApi api;
  final ValueChanged<Profile> onLogin;
  final String? initialError;

  /// 着陆页带来的初始态：用户点的是注册入口还是登录入口。
  final bool initialRegistering;
  @override
  State<LoginPage> createState() => _LoginPageState();
}

class _LoginPageState extends State<LoginPage> {
  final _form = GlobalKey<FormState>();
  final _username = TextEditingController();
  final _password = TextEditingController();
  final _name = TextEditingController();
  final _confirmation = TextEditingController();
  late final _server = TextEditingController(text: widget.api.client.baseUrl);
  bool _busy = false, _visible = false;
  bool _registering = false;
  String? _error;
  @override
  void initState() {
    super.initState();
    _error = widget.initialError;
    _registering = widget.initialRegistering;
  }

  @override
  void dispose() {
    _username.dispose();
    _password.dispose();
    _name.dispose();
    _confirmation.dispose();
    _server.dispose();
    super.dispose();
  }

  Future<void> _submit() async {
    if (_busy || !_form.currentState!.validate()) return;
    FocusScope.of(context).unfocus();
    setState(() {
      _busy = true;
      _error = null;
    });
    try {
      if (!kIsWeb && kDebugMode) {
        await widget.api.client.configureServer(_server.text.trim());
      }
      final user = _registering
          ? await widget.api.register(
              _username.text.trim(),
              _password.text,
              _name.text,
            )
          : await widget.api.login(_username.text.trim(), _password.text);
      if (mounted) widget.onLogin(user);
    } catch (e) {
      if (mounted) setState(() => _error = e.toString());
    } finally {
      if (mounted) setState(() => _busy = false);
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
    body: SafeArea(
      child: Center(
        child: SingleChildScrollView(
          padding: EdgeInsets.all(WatchLayout.of(context) ? 12 : 28),
          child: ConstrainedBox(
            constraints: const BoxConstraints(maxWidth: 400),
            child: AutofillGroup(
              child: Form(
                key: _form,
                child: Column(
                  crossAxisAlignment: CrossAxisAlignment.stretch,
                  children: [
                    Center(
                      child: Container(
                        width: WatchLayout.of(context) ? 44 : 104,
                        height: WatchLayout.of(context) ? 44 : 104,
                        decoration: BoxDecoration(
                          color: forest,
                          borderRadius: BorderRadius.circular(32),
                        ),
                        child: Center(
                          child: SizedBox(
                            width: WatchLayout.of(context) ? 32 : 76,
                            height: WatchLayout.of(context) ? 32 : 76,
                            child: const CustomPaint(painter: _BrandMark()),
                          ),
                        ),
                      ),
                    ),
                    SizedBox(height: WatchLayout.of(context) ? 8 : 20),
                    if (!WatchLayout.of(context))
                      const Text(
                        'A LITTLE MORE BALANCE',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                          fontSize: 11,
                          letterSpacing: 2,
                          fontWeight: FontWeight.w800,
                          color: sage,
                        ),
                      ),
                    const SizedBox(height: 8),
                    const Text(
                      '交我衡',
                      textAlign: TextAlign.center,
                      style: TextStyle(
                        fontSize: 30,
                        fontWeight: FontWeight.bold,
                      ),
                    ),
                    if (!WatchLayout.of(context)) ...[
                      const SizedBox(height: 10),
                      const Text(
                        '让生活，找到自己的衡。',
                        textAlign: TextAlign.center,
                        style: TextStyle(
                          height: 1.6,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                      const SizedBox(height: 6),
                      const Text(
                        '比你多想一步，却不打扰你。',
                        textAlign: TextAlign.center,
                        style: TextStyle(color: sage, height: 1.7),
                      ),
                    ],
                    const SizedBox(height: 32),
                    TextFormField(
                      controller: _username,
                      enabled: !_busy,
                      decoration: const InputDecoration(
                        labelText: '账号',
                        prefixIcon: Icon(Icons.person_outline),
                      ),
                      autofillHints: const [AutofillHints.username],
                      textInputAction: TextInputAction.next,
                      maxLength: 64,
                      validator: (v) {
                        final value = v?.trim() ?? '';
                        if (value.isEmpty) return '请输入账号';
                        if (_registering &&
                            !RegExp(r'^[a-zA-Z0-9_][a-zA-Z0-9_.-]{2,63}$')
                                .hasMatch(value)) {
                          return '账号需为 3–64 位字母、数字或 _ . -';
                        }
                        return null;
                      },
                    ),
                    if (_registering) ...[
                      const SizedBox(height: 12),
                      TextFormField(
                        key: const ValueKey('register-name'),
                        controller: _name,
                        enabled: !_busy,
                        decoration: const InputDecoration(
                          labelText: '昵称（选填）',
                          prefixIcon: Icon(Icons.badge_outlined),
                        ),
                        maxLength: 100,
                        textInputAction: TextInputAction.next,
                      ),
                    ],
                    const SizedBox(height: 12),
                    TextFormField(
                      key: const ValueKey('account-password'),
                      controller: _password,
                      enabled: !_busy,
                      obscureText: !_visible,
                      decoration: InputDecoration(
                        labelText: '密码',
                        prefixIcon: const Icon(Icons.lock_outline),
                        suffixIcon: IconButton(
                          tooltip: _visible ? '隐藏密码' : '显示密码',
                          onPressed: () => setState(() => _visible = !_visible),
                          icon: Icon(
                            _visible
                                ? Icons.visibility_off_outlined
                                : Icons.visibility_outlined,
                          ),
                        ),
                      ),
                      autofillHints: [
                        _registering
                            ? AutofillHints.newPassword
                            : AutofillHints.password,
                      ],
                      textInputAction: _registering
                          ? TextInputAction.next
                          : TextInputAction.done,
                      maxLength: 256,
                      onFieldSubmitted: (_) {
                        if (!_registering) _submit();
                      },
                      validator: (v) {
                        if (v == null || v.isEmpty) return '请输入密码';
                        if (_registering &&
                            (v.length < 8 || v.trim().isEmpty)) {
                          return '密码至少 8 位，不能全为空格';
                        }
                        return null;
                      },
                    ),
                    if (_registering) ...[
                      const SizedBox(height: 12),
                      TextFormField(
                        key: const ValueKey('register-confirmation'),
                        controller: _confirmation,
                        enabled: !_busy,
                        obscureText: !_visible,
                        decoration: const InputDecoration(
                          labelText: '确认密码',
                          prefixIcon: Icon(Icons.lock_outline),
                        ),
                        maxLength: 256,
                        textInputAction: TextInputAction.done,
                        onFieldSubmitted: (_) => _submit(),
                        validator: (v) =>
                            v != _password.text ? '两次输入的密码不一致' : null,
                      ),
                    ],
                    if (!kIsWeb && kDebugMode)
                      ExpansionTile(
                        title: const Text('开发服务器'),
                        tilePadding: EdgeInsets.zero,
                        children: [
                          TextFormField(
                            controller: _server,
                            enabled: !_busy,
                            decoration: const InputDecoration(
                              labelText: '服务器地址',
                              hintText: 'http://电脑局域网地址:5174',
                            ),
                            keyboardType: TextInputType.url,
                          ),
                        ],
                      ),
                    if (_error != null) ErrorNotice(_error!),
                    const SizedBox(height: 12),
                    FilledButton(
                      onPressed: _busy ? null : _submit,
                      child: Padding(
                        padding: const EdgeInsets.symmetric(vertical: 14),
                        child: Text(
                          _busy
                              ? (_registering ? '正在注册…' : '正在登录…')
                              : (_registering ? '注册并进入' : '进入交我衡'),
                        ),
                      ),
                    ),
                    const SizedBox(height: 12),
                    TextButton(
                      onPressed: _busy
                          ? null
                          : () => setState(() {
                              _registering = !_registering;
                              _error = null;
                              _password.clear();
                              _confirmation.clear();
                              _form.currentState?.reset();
                            }),
                      child: Text(_registering ? '已有账号？登录' : '没有账号？注册'),
                    ),
                    if (_registering)
                      const Text(
                        '无需手机号、邮箱或验证码',
                        textAlign: TextAlign.center,
                        style: TextStyle(fontSize: 12, color: muted),
                      ),
                    const AndroidDownload(),
                  ],
                ),
              ),
            ),
          ),
        ),
      ),
    ),
  );
}

/// 与启动图标 / web/brand.svg 完全一致的品牌标记：
/// 深绿圆角方块上画一条米白折线，折线末端一颗橙点。
class _BrandMark extends CustomPainter {
  const _BrandMark();

  @override
  void paint(Canvas canvas, Size size) {
    final scale = size.width / 96;
    // brand.svg: path M24 62 L38 34 L52 60 L67 36, stroke #f2ece2 width 7.
    final path = Path()
      ..moveTo(24 * scale, 62 * scale)
      ..lineTo(38 * scale, 34 * scale)
      ..lineTo(52 * scale, 60 * scale)
      ..lineTo(67 * scale, 36 * scale);
    canvas.drawPath(
      path,
      Paint()
        ..color = const Color(0xfff2ece2)
        ..style = PaintingStyle.stroke
        ..strokeWidth = 7 * scale
        ..strokeCap = StrokeCap.round
        ..strokeJoin = StrokeJoin.round,
    );
    // brand.svg: circle (67, 36) r 6, fill #f09a5a.
    canvas.drawCircle(
      Offset(67 * scale, 36 * scale),
      6 * scale,
      Paint()..color = const Color(0xfff09a5a),
    );
  }

  @override
  bool shouldRepaint(covariant CustomPainter oldDelegate) => false;
}
