import { fill, h, withBusy } from "./dom.js";
import { inputLine } from "./settingsfields.js";

export const KEY_HELP = "This needs Arty's own key, the one set on its server. It is used while this page is open and not kept on this iPhone.";
const FORBIDDEN = 403;

export function needsOwnKey(error) {
  return error.status === FORBIDDEN && !error.cloudflare;
}

export function ownKeyForm(api, button, onKey) {
  const typed = inputLine("Arty's own key", "", { type: "password" });
  const send = h("button", { type: "submit", class: "button primary" }, button);
  const form = h("form", { class: "form" }, h("p", { class: "notice" }, KEY_HELP), typed.element, send);
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const key = typed.input.value.trim();
    typed.input.value = "";
    return withBusy(send, () => onKey(api.withKey(key)).catch((error) => typed.tell(error.message)));
  });
  return form;
}

export async function withOwnKey(slot, api, button, work) {
  fill(slot);
  try {
    return await work(api);
  } catch (error) {
    if (!needsOwnKey(error)) throw error;
  }
  fill(slot, ownKeyForm(api, button, async (keyed) => {
    await work(keyed);
    fill(slot);
  }));
  slot.querySelector("input")?.focus();
  return undefined;
}
