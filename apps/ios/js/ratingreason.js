import { h, withBusy } from "./dom.js";

const MAX_REASON_CHARS = 500;
const QUESTIONS = { up: "What was good about it? (optional)", down: "What was wrong with it? (optional)" };

export function reasonForm(rating, { send, skip }) {
  const box = h("textarea", { rows: "2", maxlength: String(MAX_REASON_CHARS) });
  const submit = h("button", { type: "submit", class: "button small primary" }, "Send");
  const form = h("form", { class: "rating-reason" }, h("label", {}, QUESTIONS[rating], box),
    h("div", { class: "row" }, submit, h("button", { type: "button", class: "button small", onclick: skip }, "Skip")));
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    const reason = box.value.trim();
    return reason ? withBusy(submit, () => send(reason)) : skip();
  });
  return form;
}
