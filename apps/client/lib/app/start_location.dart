/// Read-only entry targets. All navigation continues through the real app shell.
enum AppSection { agent, planning, health, mine }

class AppStartLocation {
  const AppStartLocation({
    this.section,
    this.allTasks = false,
    this.showLogin = false,
    this.registering = false,
  });
  final AppSection? section;
  final bool allTasks;
  final bool showLogin;
  final bool registering;

  factory AppStartLocation.fromUri(Uri uri) {
    final section = switch (uri.queryParameters['page']) {
      'agent' => AppSection.agent,
      'planning' => AppSection.planning,
      'health' => AppSection.health,
      'mine' => AppSection.mine,
      _ => null,
    };
    return AppStartLocation(
      section: section,
      showLogin:
          uri.path == '/app' || uri.path == '/app/' || uri.path == '/app.html',
      registering: uri.queryParameters['auth'] == 'register',
      allTasks:
          section == AppSection.planning &&
          uri.queryParameters['view'] == 'all',
    );
  }

  int get phoneIndex => section?.index ?? 0;
  String get watchPage => switch (section) {
    AppSection.agent => 'agent',
    AppSection.planning => 'plan',
    AppSection.health => 'health',
    AppSection.mine => 'mine',
    null => 'home',
  };
}
