import { request } from "../../shared/api/client";
import type { Preferences, Profile } from "../../shared/lib/types";

export const getMe = () => request<Profile>("/me");
export const login = (username: string, password: string) =>
  request<{ user: Profile }>("/session", {
    method: "POST",
    body: JSON.stringify({ username, password }),
  });
export const logout = () =>
  request<{ ok: boolean }>("/session", { method: "DELETE" });
export const updateProfile = (display_name: string, timezone: string) =>
  request<Profile>("/me", {
    method: "PATCH",
    body: JSON.stringify({ display_name, timezone }),
  });
export const savePreferences = (data: Preferences) =>
  request<Profile>("/me/preferences", {
    method: "PUT",
    body: JSON.stringify(data),
  });
