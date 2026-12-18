import { fill, formatMoment, fromUnixSeconds, h, sectionHead, showToast, twoStepButton } from "./dom.js";
import { cancelLaterFailure, laterCanCancel, laterStatus } from "./live.js";
import { renderMarkdown } from "./markdown.js";
import { renderShares, shareButton } from "./shares.js";

const LATER_REFRESH_MS = 15000;
const IN_PROGRESS = new Set(["waiting", "answering"]);
const refreshTimers = new WeakMap();
const latestRound = new WeakMap();
const missedRefresh = new WeakMap();
const watchedForVisibility = new WeakSet();

function isOnScreen(container) {
  return container.isConnected && !container.closest?.("[hidden]") && globalThis.document?.visibilityState !== "hidden";
}

function watchVisibility() {
  return (listener) => globalThis.document.addEventListener("visibilitychange", listener);
}

function answerBlock(answer) {
  const block = h("div", { class: "card-body markdown" });
  block.innerHTML = renderMarkdown(answer);
  return block;
}

function laterCard(item, api, reload, sharesChanged) {
  const created = fromUnixSeconds(item.created);
  const cancel = laterCanCancel(item) ? twoStepButton("Cancel", "Tap again to cancel", async () => {
    try {
      await api.cancelLater(item.id);
      showToast("Cancelled");
    } catch (error) {
      showToast(cancelLaterFailure(error));
    }
    reload();
  }) : null;
  const share = item.status === "done" && item.answer ? shareButton(api, "later", item.id, item.answer, sharesChanged) : null;
  const buttons = [cancel, share?.toggle].filter(Boolean);
  return h("article", { class: `card later-item status-${item.status}` },
    h("div", { class: "card-meta" }, h("span", {}, laterStatus(item.status)), h("span", {}, created ? formatMoment(created) : "")),
    h("div", { class: "card-title" }, item.message),
    item.answer ? answerBlock(item.answer) : null,
    buttons.length ? h("div", { class: "row" }, buttons) : null,
    share?.slot);
}

export async function renderLater(container, api, { schedule = setTimeout, cancel = clearTimeout, isShowing = isOnScreen, onVisibility = watchVisibility() } = {}) {
  const options = { schedule, cancel, isShowing, onVisibility };
  const reload = () => renderLater(container, api, options);
  cancel(refreshTimers.get(container));
  refreshTimers.delete(container);
  missedRefresh.delete(container);
  const round = (latestRound.get(container) ?? 0) + 1;
  latestRound.set(container, round);
  fill(container, sectionHead("Answer later"), h("p", { class: "notice" }, "Loading..."));
  let items;
  try {
    items = await api.later();
  } catch (error) {
    if (latestRound.get(container) !== round) return undefined;
    return fill(container, sectionHead("Answer later"), h("p", { class: "notice error-text" }, error.message),
      h("button", { type: "button", class: "button", onclick: reload }, "Try again"));
  }
  if (latestRound.get(container) !== round) return undefined;
  const shared = h("section", { class: "shared-links" });
  const sharesChanged = () => renderShares(shared, api);
  fill(container, sectionHead("Answer later", h("button", { type: "button", class: "button small", onclick: reload }, "Refresh")),
    h("p", { class: "notice" }, "When Arty is busy, it can offer to answer a question once it's free. Say yes in the chat and it appears here, and in Updates when it's ready."),
    items.length ? items.map((item) => laterCard(item, api, reload, sharesChanged)) : h("p", { class: "notice" }, "Nothing is waiting and nothing has been answered later yet."),
    shared);
  sharesChanged();
  if (items.some((item) => IN_PROGRESS.has(item.status))) {
    keepRefreshing(container, options, reload);
  }
  return undefined;
}

function keepRefreshing(container, options, reload) {
  const { schedule, isShowing, onVisibility } = options;
  if (!watchedForVisibility.has(container)) {
    watchedForVisibility.add(container);
    onVisibility(() => {
      const missed = missedRefresh.get(container);
      if (missed && isShowing(container)) missed();
    });
  }
  const tick = () => {
    if (!container.isConnected) return;
    if (isShowing(container)) return reload();
    missedRefresh.set(container, reload);
    refreshTimers.set(container, schedule(tick, LATER_REFRESH_MS));
    return undefined;
  };
  refreshTimers.set(container, schedule(tick, LATER_REFRESH_MS));
}
