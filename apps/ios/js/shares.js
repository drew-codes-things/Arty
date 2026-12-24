import { fill, formatMoment, fromUnixSeconds, h, sectionHead, showToast, twoStepButton } from "./dom.js";
import { copyText } from "./savefile.js";

export const SHARE_LENGTHS = [
  { label: "1 day", hours: 24 },
  { label: "1 week", hours: 168 },
  { label: "30 days", hours: 720 },
];
export const DEFAULT_SHARE_HOURS = 168;
const FILE_LINK = /\/arty-files\/([0-9a-f]{16,32})\/[^/\s()<>"']+\/([^\s()<>"']*)/g;
const HOME_NOTE = "Only opens on your home network";
const REACH_NOTES = { anywhere: "Works anywhere", home: HOME_NOTE };
const SHARE_FAILURES = {
  409: "Only a finished result can be shared.",
  429: "Too many share links are live. Revoke some first.",
  413: "That is too big to share.",
  404: "That result or file is gone.",
};
const ONLY_THIS = "Only this result is shared: no chat, memory or other files.";
const SHOWN_ONCE = "Copy it now: Arty keeps only a fingerprint of the link, so it can't show it again.";

function plainName(text) {
  try {
    return decodeURIComponent(text);
  } catch {
    return text;
  }
}

export function linkedFiles(text) {
  const found = new Map();
  for (const [, id, name] of String(text ?? "").matchAll(FILE_LINK)) {
    if (!found.has(id)) found.set(id, plainName(name) || "file");
  }
  return [...found].map(([id, name]) => ({ id, name }));
}

export function reachNote(reach) {
  return REACH_NOTES[reach] ?? HOME_NOTE;
}

export function shareUntil(expires) {
  return `Works until ${formatMoment(fromUnixSeconds(expires))}`;
}

export function shareFailure(error) {
  return SHARE_FAILURES[error?.status] ?? error?.message ?? "Couldn't make the link.";
}

function revokeButton(api, share, afterRevoke) {
  return twoStepButton("Revoke", "Tap again to revoke", async () => {
    try {
      await api.revokeShare(share.id);
      showToast("Link revoked");
      afterRevoke();
    } catch (error) {
      showToast(error.message);
    }
  });
}

async function copyLink(url) {
  try {
    await copyText(url);
    showToast("Copied");
  } catch (error) {
    showToast(`Couldn't copy: ${error.message}`);
  }
}

function madeShare(api, share, onChange) {
  const holder = h("div", { class: "share-made" });
  const revoked = () => {
    fill(holder, h("p", { class: "notice" }, "Link revoked."));
    onChange();
  };
  fill(holder,
    h("input", { type: "text", readonly: true, class: "share-url", value: share.url, "aria-label": "Share link" }),
    h("div", { class: "row" }, h("button", { type: "button", class: "button small", onclick: () => copyLink(share.url) }, "Copy"),
      revokeButton(api, share, revoked)),
    h("p", { class: "notice" }, shareUntil(share.expires)),
    h("p", { class: "notice" }, reachNote(share.reach)),
    h("p", { class: "notice" }, SHOWN_ONCE));
  return holder;
}

function lengthPicker() {
  return h("select", { name: "hours", "aria-label": "How long the link works" },
    SHARE_LENGTHS.map(({ label, hours }) => h("option", { value: String(hours), selected: hours === DEFAULT_SHARE_HOURS }, label)));
}

export function shareBox(api, kind, id, text, onChange) {
  const box = h("div", { class: "share-box" });
  const length = lengthPicker();
  const files = linkedFiles(text).map((file) => ({ file, tick: h("input", { type: "checkbox", value: file.id }) }));
  const make = h("button", { type: "button", class: "button small primary" }, "Make link");
  make.addEventListener("click", async () => {
    make.disabled = true;
    try {
      const chosen = files.filter(({ tick }) => tick.checked).map(({ file }) => file.id);
      const made = await api.createShare(kind, id, { hours: Number(length.value), files: chosen });
      fill(box, madeShare(api, made, onChange));
      onChange();
    } catch (error) {
      showToast(shareFailure(error));
    } finally {
      make.disabled = false;
    }
  });
  fill(box, h("label", {}, "Link works for ", length),
    files.map(({ file, tick }) => h("label", { class: "share-file" }, tick, ` Include ${file.name}`)),
    h("p", { class: "notice" }, ONLY_THIS), make);
  return box;
}

export function shareButton(api, kind, id, text, onChange) {
  const slot = h("div", { class: "share-slot" });
  const toggle = h("button", { type: "button", class: "button small" }, "Share");
  toggle.addEventListener("click", () => {
    const open = slot.children.length > 0;
    if (open) fill(slot);
    else fill(slot, shareBox(api, kind, id, text, onChange));
  });
  return { toggle, slot };
}

function shareCard(api, share, reload) {
  return h("article", { class: "card" },
    h("div", { class: "card-meta" }, h("span", {}, share.kind === "later" ? "Answer later" : "Task"), h("span", {}, shareUntil(share.expires))),
    h("div", { class: "card-title" }, share.title),
    share.files?.length ? h("div", { class: "card-body" }, `Files: ${share.files.join(", ")}`) : null,
    h("div", { class: "row" }, revokeButton(api, share, reload)));
}

export async function renderShares(container, api) {
  const reload = () => renderShares(container, api);
  let shares;
  try {
    shares = await api.shares();
  } catch (error) {
    return fill(container, sectionHead("Shared links"), h("p", { class: "notice error-text" }, error.message));
  }
  return fill(container, sectionHead("Shared links"),
    shares.length ? shares.map((share) => shareCard(api, share, reload)) : h("p", { class: "notice" }, "No live share links."));
}
