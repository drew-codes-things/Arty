import { showToast } from "./dom.js";

const SHARED_FOLDER = "/shared/";

async function readSharedFile({ id, name, mime }) {
  const response = await globalThis.fetch(`${SHARED_FOLDER}${encodeURIComponent(id)}`);
  if (!response.ok) throw new Error(`${name} can't be read any more. Share it again.`);
  return new File([await response.blob()], name, { type: mime });
}

export class NativeInbox {
  constructor({ native, chat, showView, checkIns, readShared = readSharedFile }) {
    this.native = native;
    this.chat = chat;
    this.showView = showView;
    this.checkIns = checkIns;
    this.readShared = readShared;
    this.opening = Promise.resolve();
    native.on("inbox", () => this.open());
  }

  open() {
    this.opening = this.opening.then(() => this.openAll()).catch((error) => console.warn("The app's inbox can't be read:", error.message));
    return this.opening;
  }

  async openAll() {
    const { items = [] } = await this.native.post({ kind: "inbox" }) ?? {};
    for (const item of items) {
      try {
        await this.openItem(item);
      } catch (error) {
        showToast(error.message);
      }
      await this.native.post({ kind: "inboxDone", ids: [item.id] });
    }
  }

  async openItem(item) {
    if (item.type === "callTurn") return this.chat.keepCallTurn(item);
    if (item.type === "file") {
      const file = await this.readShared(item);
      this.showView("chat");
      return this.chat.attach([file]);
    }
    if (item.type === "text") {
      this.showView("chat");
      return this.chat.addText(item.text);
    }
    if (item.type === "open") return this.openPlace(item);
    return undefined;
  }

  async openPlace({ what, checkIn, due }) {
    if (what === "checkIns") return this.checkIns.show();
    if (what === "checkIn") return this.checkIns.start({ id: checkIn, due });
    if (what === "updates") return this.showView("updates");
    this.showView("chat");
    if (what === "talk") return this.chat.listen();
    if (what === "call") return this.chat.startCall();
    return undefined;
  }
}
