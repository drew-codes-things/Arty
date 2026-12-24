import { h, withBusy } from "./dom.js";

const OK = "ok";
const TOO_OLD = "tooOld";
const SAVED_CHATS = "Your saved chats are still here.";
const WORDS = {
  unreachable: `Can't reach Arty. ${SAVED_CHATS}`,
  tooOld: `Arty's server is too old for this app. Update it on the server. ${SAVED_CHATS}`,
  notArty: `The server at this address can't prove it's your Arty, so nothing was sent to it. ${SAVED_CHATS}`,
  refused: `Arty refused this iPhone's key. Link the iPhone again in Settings. ${SAVED_CHATS}`,
  accessLapsed: `The access page in front of Arty refused this iPhone. Link it again in Settings. ${SAVED_CHATS}`,
};
const FIXED_IN_SETTINGS = new Set(["notArty", "refused", "accessLapsed"]);

export function createConnectionNotice({ native, banner, onBack }) {
  let shown = OK;

  const show = (reason) => {
    const wasAway = shown !== OK;
    shown = reason;
    banner.hidden = reason === OK;
    if (reason === OK) {
      banner.replaceChildren();
      if (wasAway) onBack();
      return;
    }
    const again = h("button", { type: "button", class: "button small" }, "Try again");
    again.addEventListener("click", () => withBusy(again, probe));
    const settings = h("button", { type: "button", class: "button small", onclick: () => native.post({ kind: "openSettings" }) }, "Settings");
    banner.replaceChildren(h("span", { class: "update-text" }, WORDS[reason] ?? WORDS.unreachable), ...(FIXED_IN_SETTINGS.has(reason) ? [settings] : []), again);
  };

  const hear = ({ reason, probed = false }) => {
    if (reason === shown || (shown === TOO_OLD && reason === OK && !probed)) return;
    show(reason);
  };

  async function probe() {
    const answer = await native.post({ kind: "probe" });
    if (answer?.reason) hear({ reason: answer.reason, probed: true });
  }

  native.on("connection", hear);
  return { probe };
}
