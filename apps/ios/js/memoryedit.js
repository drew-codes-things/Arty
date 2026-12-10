import { h, showToast, withBusy } from "./dom.js";
import { MAX_FACT_CHARS } from "./memory.js";
import { withMemoryWarning } from "./live.js";

export async function changeMemory(work, done, reload) {
  try {
    const answer = await work();
    showToast(withMemoryWarning(done, answer));
  } catch (error) {
    showToast(error.message);
  }
  reload();
}

export function factEditor(entity, fact, api, reload) {
  const box = h("textarea", { rows: "2", maxlength: String(MAX_FACT_CHARS), "aria-label": `Edit what Arty remembers about ${entity.name}` });
  box.value = fact;
  const save = h("button", { type: "submit", class: "button small primary" }, "Save");
  const cancel = h("button", { type: "button", class: "button small", onclick: reload }, "Cancel");
  const form = h("form", { class: "memory-edit" }, box, h("div", { class: "row" }, save, cancel));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    withBusy(save, () => changeMemory(() => api.editMemory(entity.name, fact, box.value.trim()), "Saved", reload));
  });
  return form;
}
