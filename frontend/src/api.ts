const TOKEN_KEY = "knowops.session";
export const session = {
  get: () => sessionStorage.getItem(TOKEN_KEY),
  set: (token: string) => sessionStorage.setItem(TOKEN_KEY, token),
  clear: () => sessionStorage.removeItem(TOKEN_KEY),
};
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
    public fields: Record<string, string> = {},
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  method = "GET",
  body?: unknown,
  responseKind: "json" | "blob" = "json",
  timeoutMs = 15000,
): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  try {
    const token = session.get();
    const response = await fetch("/api/v1" + path, {
      method,
      signal: controller.signal,
      cache: "no-store",
      headers: {
        ...(token ? { Authorization: "Bearer " + token } : {}),
        ...(body !== undefined
          ? {
              "Content-Type":
                body instanceof Blob
                  ? body.type || "application/octet-stream"
                  : "application/json",
            }
          : {}),
      },
      ...(body !== undefined
        ? { body: body instanceof Blob ? body : JSON.stringify(body) }
        : {}),
    });
    if (response.ok && responseKind === "blob")
      return (await response.blob()) as T;
    const data =
      response.status === 204 ? null : await response.json().catch(() => null);
    if (!response.ok) {
      const fields: Record<string, string> = {};
      if (Array.isArray(data?.detail))
        for (const item of data.detail) {
          const key = item.loc?.at(-1);
          if (key) fields[key] = item.msg;
        }
      const message =
        typeof data?.detail === "string"
          ? data.detail
          : response.status === 422
            ? "请检查表单字段和填写长度。"
            : response.status >= 500
              ? "服务暂时不可用，请稍后重试。"
              : "操作未成功，请重试。";
      if (response.status === 401 && path !== "/auth/login")
        window.dispatchEvent(new Event("knowops:expired"));
      throw new ApiError(response.status, message, fields);
    }
    return data as T;
  } catch (error) {
    if (error instanceof ApiError) throw error;
    throw new ApiError(0, "连接中断或请求超时。请检查服务状态后重试。");
  } finally {
    clearTimeout(timer);
  }
}
