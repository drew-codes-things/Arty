import { fill, formatMoment, fromUnixSeconds, h, sectionHead, showToast, twoStepButton, withBusy } from "./dom.js";
import { cancelLaterFailure, laterCanCancel, laterStatus } from "./live.js";
import { renderMarkdown } from "./markdown.js";
import { renderShares, shareButton } from "./shares.js";

const LATER_REFRESH_MS = 15000;
const IN_PROGRESS = new Set(["waiting", "answering"]);
const JOB_IN_PROGRESS = new Set(["queued", "running", "waiting"]);
const JOB_CAN_CANCEL = new Set(["queued", "running"]);
const openAnswers = new Set();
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

function answerBlock(key, answer) {
  const block = h("div", { class: "card-body markdown" });
  block.innerHTML = renderMarkdown(answer);
  const remember = () => (details.open ? openAnswers.add(key) : openAnswers.delete(key));
  const details = h("details", { class: "later-answer", open: openAnswers.has(key), ontoggle: remember }, h("summary", {}, "Open the answer"), block);
  return details;
}

function cancelButton(work, failure, reload) {
  return twoStepButton("Cancel", "Tap again to cancel", async () => {
    try {
      await work();
      showToast("Cancelled");
    } catch (error) {
      showToast(failure(error));
    }
    reload();
  });
}

function answerNextButton(item, api, reload) {
  const button = h("button", { type: "button", class: "link-button", "aria-label": `Answer next: ${item.message}`, onclick: () => withBusy(button, async () => {
    await api.answerNext(item.id);
    showToast("Moved to the front");
    await reload();
  }) }, "Answer next");
  return button;
}

function jobCard(job, api, reload) {
  const created = fromUnixSeconds(job.created);
  return h("article", { class: `card later-item status-${job.status}` },
    h("div", { class: "card-meta" }, h("span", {}, job.state_words || job.status), h("span", {}, created ? formatMoment(created) : "")),
    h("div", { class: "card-title" }, job.title),
    job.answer ? answerBlock(`job-${job.id}`, job.answer) : null,
    JOB_CAN_CANCEL.has(job.status) ? h("div", { class: "row" }, cancelButton(() => api.decideTask(job.id, "cancel"), (error) => error.message, reload)) : null);
}

function jobsSection(jobs, api, reload) {
  if (!jobs.length) return null;
  return h("section", { class: "later-jobs" }, h("h3", { class: "kicker" }, "Jobs"), jobs.map((job) => jobCard(job, api, reload)));
}

function laterCard(item, api, reload, sharesChanged) {
  const created = fromUnixSeconds(item.created);
  const next = laterCanCancel(item) && item.place > 1 ? answerNextButton(item, api, reload) : null;
  const cancel = laterCanCancel(item) ? cancelButton(() => api.cancelLater(item.id), cancelLaterFailure, reload) : null;
  const share = item.status === "done" && item.answer ? shareButton(api, "later", item.id, item.answer, sharesChanged) : null;
  const buttons = [next, cancel, share?.toggle].filter(Boolean);
  return h("article", { class: `card later-item status-${item.status}` },
    h("div", { class: "card-meta" }, h("span", {}, item.state_words || laterStatus(item.status)), h("span", {}, created ? formatMoment(created) : "")),
    h("div", { class: "card-title" }, item.message),
    item.answer ? answerBlock(`question-${item.id}`, item.answer) : null,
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
  let jobs;
  try {
    ({ items, jobs } = await api.later());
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
    jobsSection(jobs, api, reload),
    shared);
  sharesChanged();
  if (items.some((item) => IN_PROGRESS.has(item.status)) || jobs.some((job) => JOB_IN_PROGRESS.has(job.status))) {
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
