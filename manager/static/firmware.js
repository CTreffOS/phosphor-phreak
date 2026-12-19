import { get, post } from "./api.js";

const library = document.getElementById("firmware-library");
const form = document.getElementById("firmware-upload");
const result = document.getElementById("firmware-result");
const list = document.getElementById("firmware-images");
const path = "/api/firmware";

library.addEventListener("toggle", refreshImages);

export async function refreshImages() {
  if (!library.open) return;
  try {
    const images = await get(path);
    list.replaceChildren(...images.map(row));
    if (!images.length) list.textContent = "No firmware images stored.";
  } catch (error) {
    list.textContent = `Can't load images: ${error.message}`;
  }
}

function row({ version, size, sha256 }) {
  const item = document.createElement("li");
  const hash = document.createElement("code");
  hash.textContent = `SHA-256: ${sha256}`;
  const remove = document.createElement("button");
  remove.textContent = "Delete image";
  remove.addEventListener("click", async () => {
    if (!confirm(`Delete firmware ${version} from the library?\nSHA-256: ${sha256}`)) return;
    remove.disabled = true;
    try {
      await post(`${path}/${sha256}/delete`);
      result.textContent = `Deleted firmware ${version}.`;
      await refreshImages();
    } catch (error) {
      result.textContent = `Delete failed: ${error.message}`;
      remove.disabled = false;
    }
  });
  item.append(`Firmware ${version} · ${size.toLocaleString("en-US")} bytes · Signature verified on upload`, hash, remove);
  return item;
}

form.addEventListener("submit", async (event) => {
  event.preventDefault();
  const file = form.querySelector("input").files[0];
  if (file.size > 1966080) {
    result.textContent = "Signed image exceeds the 1,966,080-byte slot.";
    return;
  }
  const button = form.querySelector("button");
  button.disabled = true;
  result.textContent = "Validating…";
  try {
    const image = await new Promise((resolve, reject) => {
      const reader = new FileReader();
      reader.onload = () => resolve(reader.result.split(",")[1]);
      reader.onerror = () => reject(reader.error);
      reader.readAsDataURL(file);
    });
    const { version, sha256 } = await post(path, { image });
    result.textContent = `Verified firmware ${version} in library. SHA-256: ${sha256}`;
    form.reset();
    await refreshImages();
  } catch (error) {
    result.textContent = `Upload failed: ${error.message}`;
  } finally {
    button.disabled = false;
  }
});
