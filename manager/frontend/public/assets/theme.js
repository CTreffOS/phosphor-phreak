function readTheme() {
  let choice;
  try { choice = localStorage.getItem("manager.theme"); } catch {}
  document.documentElement.dataset.theme = choice === "light" || choice === "dark" ? choice : "system";
}

readTheme();
const dark = matchMedia("(prefers-color-scheme: dark)");
function updateSystemTheme() {
  document.documentElement.toggleAttribute("data-system-dark", dark.matches);
}
updateSystemTheme();
dark.addEventListener("change", updateSystemTheme);
if (document.currentScript.hasAttribute("data-follow-storage")) {
  window.addEventListener("storage", readTheme);
}
