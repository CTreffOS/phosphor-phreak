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
const noticeText = document.getElementById("notice-text");
let noticeSource = null;

// A line under the tabs. `source` names who may clear it again.
export function notify(text, source = "page") {
  notice.hidden = false;
  noticeText.textContent = text;
  noticeSource = source;
}

// Hide the notice if `source` showed it, so one part never clears another's.
export function clearNotice(source) {
  if (noticeSource !== source) return;
  notice.hidden = true;
  noticeText.textContent = "";
  noticeSource = null;
}

document.getElementById("notice-dismiss").addEventListener("click", () => clearNotice(noticeSource));
