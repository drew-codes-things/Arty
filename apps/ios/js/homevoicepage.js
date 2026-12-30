import { fill, formatMoment, fromUnixSeconds, h, sectionHead, withBusy } from "./dom.js";
import { forgetButton } from "./forgetask.js";
import { deviceUse } from "./manage.js";
import { withOwnKey } from "./ownkey.js";
import { copyText } from "./savefile.js";
import { inputLine } from "./settingsfields.js";

const TITLE = "Home Assistant";
const HOME_KIND = "home_voice";
const HOME_KEY_START = "arty_home_";
const USUAL_NAME = "Home Assistant";
const MOST_NAME_CHARS = "80";
const HELP = "A Home Assistant voice device can ask Arty things with a key of its own. That key may only chat: no tools, memories, files or devices. Which devices Arty itself may use is under Arty's settings > Home devices.";
const NONE = "This is off: there is no key, so no voice device can ask Arty anything. Make a key above to switch it on.";
const ONCE = "This is the only time the key is shown, so put it in Home Assistant now: Settings > Devices & services > Add integration > Arty.";
const COPIED = "Copied. Paste it in Home Assistant.";
const NOT_COPIED = "It couldn't be copied. Hold a finger on the key to select it.";
const MAYBE_MADE = "If a key you never saw is in the list below, take it back.";
const TAKEN_BACK = "The key was taken back and stopped working.";
const TOO_OLD = "This Arty can't make a key that may only chat, so the key it made was taken back. Update Arty's server first.";
const TOO_OLD_AND_LEFT = "This Arty can't make a key that may only chat, and the key it made is still on. Turn it off under Approved devices.";
const NOT_FOUND = 404;
const NO_ANSWER = 0;

const devicePath = (id) => `/v1/devices/${encodeURIComponent(id)}`;

async function takeBack(api, id) {
  try {
    await api.request("DELETE", devicePath(id));
  } catch (error) {
    if (error.status !== NOT_FOUND) throw error;
  }
}

async function newKey(api, name) {
  const made = await api.request("POST", "/v1/devices", { name, kind: HOME_KIND });
  if (String(made.api_key).startsWith(HOME_KEY_START)) return made;
  const isGone = await takeBack(api, made.id).then(() => true, () => false);
  throw new Error(isGone ? TOO_OLD : TOO_OLD_AND_LEFT);
}

function keyCard(made, onDone) {
  const status = h("p", { class: "notice", role: "status" });
  const shown = h("p", { class: "key-once" }, made.api_key);
  const copy = h("button", { type: "button", class: "button primary" }, "Copy the key");
  copy.addEventListener("click", () => copyText(made.api_key).then(() => { status.textContent = COPIED; }, () => { status.textContent = NOT_COPIED; }));
  return h("div", { class: "card", role: "group", tabindex: "-1", "aria-label": "The new key" },
    h("h3", { class: "card-title" }, `Key for ${made.name}`), h("p", { class: "notice" }, ONCE), shown,
    h("div", { class: "row" }, copy, h("button", { type: "button", class: "button", onclick: onDone }, "Done, hide it")), status);
}

export async function renderHomeVoice(container, api) {
  let main = api;
  const [keySlot, askSlot, list] = [h("div"), h("div"), h("div")];
  const status = h("p", { class: "notice", role: "status", tabindex: "-1" });
  const name = inputLine("Name of the key", USUAL_NAME, { maxlength: MOST_NAME_CHARS });
  const make = h("button", { type: "submit", class: "button primary" }, "Make a key");
  const form = h("form", { class: "form" }, name.element, make);

  const say = (text) => {
    status.textContent = text;
    status.focus();
  };
  const deviceCard = (device) => {
    const ownKey = h("div");
    const back = forgetButton("Take back", `Take back ${device.name}`, `Take back the key "${device.name}"? Home Assistant can't ask Arty anything with it from then on.`,
      () => withOwnKey(ownKey, main, "Take it back", async (keyed) => {
        await takeBack(keyed, device.id);
        main = keyed;
        await showList();
        say(TAKEN_BACK);
      }), { yes: "Take it back", no: "Keep it" });
    return h("article", { class: "card" }, h("h4", { class: "card-title" }, device.name),
      h("div", { class: "card-meta" }, `Made ${formatMoment(fromUnixSeconds(device.created))}`), h("div", { class: "card-meta" }, deviceUse(device)),
      h("div", { class: "row" }, back.open), back.slot, ownKey);
  };
  const showList = async () => {
    try {
      const { devices = [] } = await api.request("GET", "/v1/devices");
      const keys = devices.filter((device) => device.kind === HOME_KIND);
      fill(list, h("h3", { class: "kicker" }, `Keys (${keys.length})`), keys.length ? keys.map(deviceCard) : h("p", { class: "notice" }, NONE));
    } catch (error) {
      fill(list, h("p", { class: "notice error-text", role: "alert" }, error.message), h("button", { type: "button", class: "button", onclick: showList }, "Try again"));
    }
  };
  const hideKey = () => {
    fill(keySlot);
    form.hidden = false;
    make.focus();
  };
  const makeKey = async (keyed) => {
    let made;
    try {
      made = await newKey(keyed, name.input.value.trim() || USUAL_NAME);
    } catch (error) {
      if (error.status === NO_ANSWER && !error.neverSent) {
        await showList();
        throw Object.assign(new Error(`${error.message} ${MAYBE_MADE}`), { status: error.status });
      }
      throw error;
    }
    main = keyed;
    form.hidden = true;
    const card = keyCard(made, hideKey);
    fill(keySlot, card);
    card.focus();
    await showList();
  };
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    name.tell("");
    status.textContent = "";
    return withBusy(make, () => withOwnKey(askSlot, main, "Make the key", makeKey).catch((error) => name.tell(error.message)));
  });

  fill(container, sectionHead(TITLE, h("button", { type: "button", class: "button small", onclick: showList }, "Refresh")),
    h("p", { class: "notice" }, HELP), form, askSlot, keySlot, status, list);
  fill(list, h("p", { class: "notice" }, "Loading..."));
  await showList();
}
