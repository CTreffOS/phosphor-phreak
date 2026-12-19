// The Manager's operator API. Changes go as JSON with X-Manager: 1.

export async function get(path) {
  const response = await fetch(path, { cache: "no-store" });
  if (!response.ok) throw new Error(`${path}: ${response.status}`);
  return response.json();
}

export async function post(path, body = {}) {
  const response = await fetch(path, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Manager": "1" },
    body: JSON.stringify(body),
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(answer.error || `${path}: ${response.status}`);
  return answer;
}

const notice = document.getElementById("notice");

// A line under the tabs; null hides it.
export function notify(text) {
  notice.hidden = text === null;
  notice.textContent = text ?? "";
}
