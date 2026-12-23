import { h, showToast } from "./dom.js";

export const PICTURE_POLL_MS = 3000;
export const GONE_NOTE = "This picture is no longer there.";
export const STATUS_UNKNOWN = "Arty can't say right now whether it can make pictures.";
const NOT_FOUND = 404;
const DONE = "done";
const NOTES = { waiting: "Waiting to draw...", drawing: "Drawing..." };
const PNG = "image/png";
const PICTURE_ID = /^[A-Za-z0-9_-]{1,64}$/;

export function isBeingMade(picture) {
  return Object.hasOwn(NOTES, picture?.state ?? "");
}

export function pictureOf(arty) {
  const picture = arty?.picture;
  return picture && PICTURE_ID.test(String(picture.id ?? "")) ? picture : null;
}

export function pictureFileName(picture) {
  const words = String(picture.description ?? "").toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-+|-+$/g, "").slice(0, 40).replace(/-+$/, "");
  return `${words || "picture"}.png`;
}

export class PictureCards {
  constructor({ api, wait = (run) => setTimeout(run, PICTURE_POLL_MS) }) {
    this.api = api;
    this.wait = wait;
    this.cards = new Map();
  }

  card(picture) {
    const known = this.cards.get(picture.id);
    if (known) return known;
    const card = h("div", { class: "picture-card" });
    this.cards.set(picture.id, card);
    this.show(card, isBeingMade(picture) ? picture : { ...picture, state: "waiting" });
    this.follow(card, picture.id);
    return card;
  }

  forget() {
    for (const card of this.cards.values()) if (card.pictureUrl) URL.revokeObjectURL(card.pictureUrl);
    this.cards.clear();
  }

  async follow(card, id) {
    if (this.cards.get(id) !== card) return;
    let picture;
    try {
      picture = await this.api.picture(id);
      if (picture.state === DONE) return this.showDone(card, picture, await this.api.pictureImage(id));
    } catch (error) {
      if (error.status === NOT_FOUND) return this.showNote(card, GONE_NOTE);
      this.wait(() => this.follow(card, id));
      return undefined;
    }
    this.show(card, picture);
    if (isBeingMade(picture)) this.wait(() => this.follow(card, id));
    return undefined;
  }

  show(card, picture) {
    if (!isBeingMade(picture)) return this.showNote(card, picture.note || GONE_NOTE);
    if (card.shownState === picture.state) return undefined;
    card.shownState = picture.state;
    const stop = h("button", { type: "button", class: "link-button", onclick: () => this.stop(card, picture.id, stop) }, "Stop drawing");
    card.replaceChildren(h("p", { class: "notice", role: "status" }, NOTES[picture.state]), stop);
    return undefined;
  }

  showNote(card, note) {
    card.shownState = "";
    card.replaceChildren(h("p", { class: "notice", role: "status" }, note));
  }

  showDone(card, picture, blob) {
    card.shownState = DONE;
    card.pictureUrl = URL.createObjectURL(blob);
    card.replaceChildren(
      h("img", { src: card.pictureUrl, alt: picture.description }),
      h("div", { class: "message-actions" },
        h("button", { type: "button", class: "link-button", onclick: () => this.save(card.pictureUrl, picture, blob) }, "Save picture"),
        h("span", { class: "message-time" }, picture.made_by)));
  }

  async stop(card, id, button) {
    button.disabled = true;
    try {
      await this.api.stopPicture(id);
      this.show(card, await this.api.picture(id));
    } catch (error) {
      button.disabled = false;
      showToast(error.message);
    }
  }

  async save(url, picture, blob) {
    const name = pictureFileName(picture);
    const file = new File([blob], name, { type: PNG });
    try {
      if (navigator.canShare?.({ files: [file] })) return await navigator.share({ files: [file] });
    } catch (error) {
      if (error.name === "AbortError") return undefined;
    }
    h("a", { href: url, download: name }).click();
    return undefined;
  }
}

export function renderPictureStatus(api) {
  const line = h("p", { class: "notice" }, "Making pictures: checking...");
  api.pictureStatus()
    .then(({ reason }) => { line.textContent = `Making pictures: ${reason}`; })
    .catch(() => { line.textContent = STATUS_UNKNOWN; });
  return line;
}
