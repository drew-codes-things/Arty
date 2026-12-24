import { fill, h, showToast, twoStepButton, withBusy } from "./dom.js";

const SECONDS_PER_MINUTE = 60;
const RECORDING_NOTE = "Recording. You can lock the phone or use another app: it goes on until you tap Stop.";
const PAUSED_NOTE = "Paused, because something else on the iPhone is using the microphone. It goes on by itself afterwards. What was recorded is safe.";
const NOTHING_KEPT = { recording: false, saved: [] };

function lengthOf(seconds) {
  return `${Math.max(1, Math.round(seconds / SECONDS_PER_MINUTE))} min`;
}

export function nativeLectureRecorder(native, readTitle, onSent) {
  const holder = h("div", { class: "form" });

  const ask = async (action, details = {}) => show(await native.post({ kind: "lecture", action, ...details }));

  const actionButton = (label, work, className = "button") => {
    const made = h("button", { type: "button", class: className }, label);
    made.addEventListener("click", () => withBusy(made, work));
    return made;
  };

  const savedRow = ({ id, title, seconds }) => h("div", { class: "card" },
    h("div", { class: "card-title" }, `${title}, ${lengthOf(seconds)}`),
    h("div", { class: "row" },
      actionButton("Send", async () => {
        await ask("send", { id });
        showToast("Sent to Arty");
        onSent();
      }, "button primary"),
      twoStepButton("Delete", "Tap again to delete it", () => ask("delete", { id }), "button")));

  function show(state) {
    const { recording, paused, saved } = state ?? NOTHING_KEPT;
    const main = recording ? actionButton("Stop", () => ask("stop"), "button primary")
      : actionButton("Record", () => ask("start", { title: readTitle() }), "button primary");
    fill(holder, main, recording ? h("p", { class: "notice" }, paused ? PAUSED_NOTE : RECORDING_NOTE) : null, saved.map(savedRow));
  }

  const leave = native.on("lecture", (state) => (holder.isConnected ? show(state) : leave()));
  show(NOTHING_KEPT);
  ask("list").catch((error) => showToast(error.message));
  return holder;
}
