export async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const response = await fetch(`/api/v1${path}`, {
    ...init,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": decodeURIComponent(
        document.cookie
          .split("; ")
          .find((c) => c.startsWith("jwh_csrf="))
          ?.split("=")[1] ?? "",
      ),
      ...init?.headers,
    },
  });
  if (!response.ok) {
    if (response.status === 401 && path !== "/session") {
      window.dispatchEvent(new Event("session-expired"));
    }
    const body = await response.json().catch(() => null);
    throw new Error(body?.error?.message ?? `请求失败 (${response.status})`);
  }
  return response.json() as Promise<T>;
}
