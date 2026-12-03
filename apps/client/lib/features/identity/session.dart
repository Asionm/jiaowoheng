import '../../shared/api/client.dart';

class IdentityApi {
  IdentityApi(this.client);
  final ApiClient client;
  Future<Profile> me() async => Profile.fromJson(await client.object('/me'));
  Future<Profile> register(
    String username,
    String password,
    String name,
  ) async => LoginResult.fromJson(
    await client.object(
      '/accounts',
      method: 'POST',
      body: RegisterInput(
        username: username,
        password: password,
        display_name: name.trim().isEmpty ? null : name.trim(),
      ).toJson(),
    ),
  ).user;
  Future<Profile> login(String username, String password) async =>
      LoginResult.fromJson(
        await client.object(
          '/session',
          method: 'POST',
          body: {'username': username, 'password': password},
        ),
      ).user;
  Future<void> logout() async {
    await client.request('/session', method: 'DELETE');
    await client.clearSession();
  }

  Future<Profile> update(String name, String timezone) async =>
      Profile.fromJson(
        await client.object(
          '/me',
          method: 'PATCH',
          body: {'display_name': name, 'timezone': timezone},
        ),
      );
  Future<Profile> preferences(Map<String, bool> values) async =>
      Profile.fromJson(
        await client.object('/me/preferences', method: 'PUT', body: values),
      );
}
