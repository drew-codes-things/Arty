import { chatFile, counted, losses, messagesNotSent, readOldChats } from "./oldchats.js";

const OLD_ADDRESS = "/ios/";
const OWN_CACHES = "arty-ios-";
const FILE_TYPE = "text/plain";
const DAY_AS_IN_FILE_NAMES = "sv-SE";
const GAVE_UP = "AbortError";
const NO_ACCESS = "This browser doesn't let this page look at what it keeps, so the page can't tell whether there are chats.";
const NOTHING_KEPT = "No chats are kept in this browser. If you opened Arty from an icon on the Home Screen, open that icon: its chats are kept apart.";
const SAVE = "Save my chats as a file";
const ONLY_WORDS = "Pictures, files and cards to call or text somebody aren't in the file: it has a line for each.";
const STAYS_HERE = "The file is made on this device and sent nowhere. Nothing here is deleted.";
const SAVED = "The file was given to this device. Open it to check it before you clear this browser's data.";
const NOT_SAVED = "No file was saved.";

export function heldNotice(count) {
  const [messages, them] = count === 1 ? ["1 message on this device was", "it"] : [`${count} messages on this device were`, "them"];
  return `${messages} still waiting to be sent, or may not have arrived. Arty won't send ${them} from here any more, so copy what you need:`;
}

function element(tag, text, attributes = {}) {
  const made = document.createElement(tag);
  made.textContent = text;
  for (const [name, value] of Object.entries(attributes)) made.setAttribute(name, value);
  return made;
}

async function giveToDevice(file) {
  const isHomeScreenIcon = globalThis.navigator?.standalone === true;
  if (isHomeScreenIcon && navigator.canShare?.({ files: [file] })) {
    try {
      await navigator.share({ files: [file] });
      return SAVED;
    } catch (error) {
      if (error.name === GAVE_UP) return NOT_SAVED;
    }
  }
  element("a", "", { href: URL.createObjectURL(file), download: file.name }).click();
  return SAVED;
}

async function saveChats(storage) {
  const now = new Date();
  try {
    return await giveToDevice(new File(chatFile(readOldChats(storage), now), `arty-chats-${now.toLocaleDateString(DAY_AS_IN_FILE_NAMES)}.txt`, { type: FILE_TYPE }));
  } catch (error) {
    return `The file couldn't be made (${error?.message}). Your chats are still in this browser.`;
  }
}

function showChats(place, storage) {
  if (!storage) return place.replaceChildren(element("p", NO_ACCESS));
  const old = readOldChats(storage);
  const lost = losses(old);
  const canSave = old.chats.length + old.waiting.length > 0;
  if (!canSave) return place.replaceChildren(element("p", lost.join(" ") || NOTHING_KEPT));
  const told = [...(old.chats.length ? [`${counted(old.chats.length, "chat")} can be saved.`] : []), ...lost, ONLY_WORDS, STAYS_HERE];
  const status = element("p", "", { class: "notice", role: "status" });
  const save = element("button", SAVE, { type: "button", class: "primary" });
  save.addEventListener("click", async () => {
    status.textContent = await saveChats(storage);
  });
  return place.replaceChildren(element("p", told.join(" ")), save, status);
}

function showHeld(place, messages) {
  if (!messages.length) return;
  const list = document.createElement("ul");
  for (const message of messages) list.append(element("li", message));
  place.replaceChildren(element("p", heldNotice(messages.length)), list);
}

function showSignIn(place, search) {
  const code = new URLSearchParams(search).get("authorise");
  if (code) place.replaceChildren(element("a", "Approve the waiting sign-in", { href: `/authorise?code=${encodeURIComponent(code)}` }));
}

export async function endOldWorker({ workers, stores, origin }) {
  const registrations = (await workers?.getRegistrations()) ?? [];
  await Promise.all(registrations.filter(({ scope }) => scope === origin + OLD_ADDRESS).map((registration) => registration.unregister()));
  const names = (await stores?.keys()) ?? [];
  await Promise.all(names.filter((name) => name.startsWith(OWN_CACHES)).map((name) => stores.delete(name)));
}

export function start({ storage, location, workers, stores }) {
  showChats(document.getElementById("chats"), storage);
  showSignIn(document.getElementById("signin"), location.search);
  if (storage) showHeld(document.getElementById("held"), messagesNotSent(storage));
  return endOldWorker({ workers, stores, origin: location.origin });
}

function storageOf(page) {
  try {
    return page.localStorage;
  } catch {
    return null;
  }
}

if (globalThis.document?.getElementById?.("held")) {
  start({ storage: storageOf(window), location: window.location, workers: navigator.serviceWorker, stores: globalThis.caches })
    .catch((error) => console.warn("The old page's files couldn't be cleared:", error?.message));
}
