import 'dart:async';

import 'package:flutter/foundation.dart' show kIsWeb;
import 'package:material_ui/material_ui.dart';

import '../features/identity/public.dart';
import '../features/life_capture/public.dart';
import '../features/wearable/public.dart';
import '../shared/api/client.dart';
import '../shared/ui/sound.dart';
import '../shared/ui/theme.dart';
import 'shell.dart';
import 'start_location.dart';
import 'client_factory.dart';

class JiawohengApp extends StatefulWidget {
  const JiawohengApp({this.api, this.startLocation, super.key});
  final ApiClient? api;
  final AppStartLocation? startLocation;
  @override
  State<JiawohengApp> createState() => _JiawohengAppState();
}

class _JiawohengAppState extends State<JiawohengApp>
    with WidgetsBindingObserver {
  late final _client = widget.api ?? createAppClient(kIsWeb ? Uri.base : null);
  late final _identity = IdentityApi(_client);
  late final _start =
      widget.startLocation ??
      (kIsWeb ? AppStartLocation.fromUri(Uri.base) : const AppStartLocation());
  final _navigator = GlobalKey<NavigatorState>();
  Profile? _user;
  bool _loading = true;
  String? _error;
  // 公开官网独立托管；应用入口未登录时统一进入账号表单。
  late bool _registerMode = _start.registering;
  bool _watchDevice = false;
  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addObserver(this);
    _client.onUnauthorized = () {
      unawaited(_stopCapture());
      if (mounted) {
        setState(() {
          if (_user != null) _registerMode = false;
          _user = null;
        });
        _closePrivateRoutes();
      }
    };
    unawaited(SoundFx.preload());
    unawaited(_detectDevice());
    _restore();
  }

  Future<void> _detectDevice() async {
    final watch = await readWatchDevice();
    if (mounted && watch != _watchDevice) setState(() => _watchDevice = watch);
  }

  Future<void> _restore() async {
    try {
      await _client.initialize();
      final user = await _identity.me();
      if (mounted) setState(() => _user = user);
    } catch (e) {
      if (mounted && !(e is ApiException && e.status == 401)) {
        setState(() => _error = e.toString());
      }
    } finally {
      if (mounted) setState(() => _loading = false);
    }
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    if (state == AppLifecycleState.resumed && _user != null) _restore();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    unawaited(SoundFx.dispose());
    _client.onUnauthorized = null;
    if (widget.api == null) _client.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) => MaterialApp(
    navigatorKey: _navigator,
    title: '交我衡',
    initialRoute: '/',
    debugShowCheckedModeBanner: false,
    locale: const Locale('zh', 'CN'),
    supportedLocales: const [Locale('zh', 'CN'), Locale('en')],
    localizationsDelegates: GlobalMaterialLocalizations.delegates,
    theme: appTheme(),
    builder: (context, child) {
      final watch = useWatchLayout(
        MediaQuery.sizeOf(context),
        watchDevice: _watchDevice,
      );
      return WatchLayout(
        enabled: watch,
        child: watch
            ? Theme(
                data: Theme.of(context).copyWith(
                  visualDensity: VisualDensity.standard,
                  appBarTheme: const AppBarTheme(
                    toolbarHeight: 48,
                    titleTextStyle: TextStyle(
                      fontSize: 18,
                      color: Color(0xff204638),
                    ),
                  ),
                  dialogTheme: const DialogThemeData(
                    insetPadding: EdgeInsets.all(8),
                  ),
                ),
                child: child!,
              )
            : child!,
      );
    },
    home: Builder(
      builder: (context) => _loading
          ? const Scaffold(body: Center(child: CircularProgressIndicator()))
          : _user == null
          ? LoginPage(
              api: _identity,
              initialError: _error,
              initialRegistering: _registerMode,
              onLogin: (user) => setState(() {
                _user = user;
                _error = null;
              }),
            )
          : WatchLayout.of(context)
          ? WatchShell(
              initialPage: _start.watchPage,
              key: ValueKey('watch-${_user!.id}'),
              api: _client,
              user: _user!,
              onUpdate: (user) => setState(() => _user = user),
              onLogout: _logout,
            )
          : AppShell(
              startLocation: _start,
              key: ValueKey(_user!.id),
              api: _client,
              user: _user!,
              onUpdate: (user) => setState(() => _user = user),
              onLogout: _logout,
            ),
    ),
  );

  Future<void> _logout() async {
    await _stopCapture();
    await _identity.logout();
    if (mounted) {
      setState(() {
        _user = null;
        _registerMode = false;
      });
      _closePrivateRoutes();
    }
  }

  Future<void> _stopCapture() async {
    final user = _user;
    if (user == null) return;
    try {
      await CapturePlatform.forAccount(_client.baseUrl, user.id).stop();
    } catch (_) {
      /* Logout remains available if the native bridge is unavailable. */
    }
  }

  void _closePrivateRoutes() {
    WidgetsBinding.instance.addPostFrameCallback((_) {
      if (mounted && _user == null) {
        _navigator.currentState?.popUntil((route) => route.isFirst);
      }
    });
  }
}
