export async function get<T>(path: string): Promise<T> {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

export function sendJson(path: string, method: "POST" | "PUT", json: string, keepalive = false) {
  return fetch(path, {
    method,
    headers: { "Content-Type": "application/json", "X-Manager": "1" },
    body: json,
    keepalive,
  });
}

export async function post<T = void>(path: string, body: object = {}): Promise<T> {
  const response = await sendJson(path, "POST", JSON.stringify(body));
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(answer.error || `${path}: ${response.status}`);
  return answer;
}

export function message(error: unknown) {
  return error instanceof Error ? error.message : String(error);
}
