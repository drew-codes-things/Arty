import { AUTHORISE_PARAM, readAuthoriseCode, renderAuthorise } from "./authorise.js";
import { fill, h, sectionHead, showToast } from "./dom.js";

const HELP = "When a computer asks to join Arty it shows a code. Type that code here. Only do this if you started it yourself.";
const WRONG_SHAPE = "A code has eight letters and numbers, like ABCD-EFGH.";

export function renderApproveComputer(container, api, sheet) {
  const input = h("input", { type: "text", autocomplete: "off", autocapitalize: "characters", spellcheck: "false", placeholder: "ABCD-EFGH", "aria-label": "Code from the computer" });
  const ask = () => {
    const typed = new URLSearchParams({ [AUTHORISE_PARAM]: input.value.trim().replace(/\s+/g, "-") }).toString();
    const code = readAuthoriseCode(typed);
    if (!code) return showToast(WRONG_SHAPE);
    return renderAuthorise(sheet, api, code, () => { input.value = ""; }, { isTyped: true });
  };
  fill(container, sectionHead("Approve a computer"), h("p", { class: "notice" }, HELP),
    h("div", { class: "form" }, input, h("button", { type: "button", class: "button primary", onclick: ask }, "Continue")));
}
