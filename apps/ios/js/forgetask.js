import { h, withBusy } from "./dom.js";
import { hiddenNote, marked } from "./hiddentext.js";

const FOR_GOOD = "It goes from every chat and from the history, and can't be brought back.";

export function forgetFactQuestion(name, fact) {
  return `Forget "${fact}" about ${name}? ${FOR_GOOD}`;
}

export function forgetNameQuestion(name, count) {
  if (count === 0) return `Forget the name ${name}? ${FOR_GOOD}`;
  return `Forget ${name} and ${count === 1 ? "the 1 fact" : `all ${count} facts`} Arty has under that name? ${FOR_GOOD}`;
}

export function forgetButton(label, name, question, forget, { yes: yesWords = "Forget it", no: noWords = "Keep it" } = {}) {
  const slot = h("div", { class: "forget-ask" });
  const open = h("button", { type: "button", class: "link-button", "aria-label": marked(name), onclick: () => ask() }, label);
  const close = () => {
    slot.replaceChildren();
    open.hidden = false;
    open.focus();
  };
  const ask = () => {
    const yes = h("button", { type: "button", class: "button small confirm", onclick: () => withBusy(yes, forget) }, yesWords);
    const no = h("button", { type: "button", class: "button small", onclick: close }, noWords);
    slot.replaceChildren(h("div", { class: "forget-confirm", role: "group", "aria-label": marked(question) },
      h("p", { class: "notice" }, marked(question)), hiddenNote(question), h("div", { class: "row" }, yes, no)));
    open.hidden = true;
    no.focus();
  };
  return { open, slot };
}
