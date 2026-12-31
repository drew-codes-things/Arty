import { KEY_REFUSED, SETTINGS_KEY, UNAUTHORISED, ask, h, keyForm, loadSettings, saveSettings } from "../authorise/authorise.js";

const LINK_CODE_VERSION = 2;
const API_PATH = "/v1";
const CLIENT = "web";
const RUNNING = "running";
const ANSWERED = "done";
const WAITING = "waiting";
const LINKED = "linked";
const POLL_MS = 1500;
const MOST_POLLS = 400;
const ENGINE_NOT_ANSWERING = 503;
const QR_BORDER = 4;
const QR_ERROR_CORRECTION = "M";
const PICK_SIZE_TO_FIT = 0;
const SVG_NAMESPACE = "http://www.w3.org/2000/svg";
const THIS_MACHINE = /^(?:localhost|127(?:\.\d{1,3}){3}|\[::1\])$/;

const NEEDS_KEY = "Enter Arty's app key to ask a question and to show the QR code.";
const READY = "Type a question. Arty answers it below.";
const THINKING = "Arty is working on it. The first answer can take a few minutes while the model loads.";
const HERE_IT_IS = "Arty answered:";
const NO_MODEL = "No model is ready to answer. Check that the engine is running and has a model, then ask again.";
const NO_ANSWER_YET = "There's no answer after ten minutes. Check that the engine is running, then ask again.";
const NO_QUESTION = "Type a question first.";
const CODE_NEEDS_KEY = "Enter the app key above first. Then this page can show the code.";
const CODE_READY = "The code holds no key. It works once, for two minutes.";
const SCAN_NOW = "Scan it with the Arty app on the phone. It works once, for two minutes.";
const CODE_ENDED = "That code has run out or was used. Show a new one if you still need it.";
const ONLY_HERE = "A phone can't reach the address you have open: it only works on this computer. Let Arty be reached from your home network, then open this page at that address to get the code.";

const sleep = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

export function isOnlyThisMachine(hostname) {
  return THIS_MACHINE.test(hostname);
}

export function linkText(origin, { offer, code }) {
  return JSON.stringify({ arty: LINK_CODE_VERSION, url: origin, offer, code });
}

export function accessToHandOver(settings, origin) {
  if (!settings.accessId || !origin.startsWith("https:")) return {};
  return { access: { id: settings.accessId, secret: settings.accessSecret } };
}

export function qrPicture(makeQr, text) {
  const qr = makeQr(PICK_SIZE_TO_FIT, QR_ERROR_CORRECTION);
  qr.addData(text, "Byte");
  qr.make();
  const count = qr.getModuleCount();
  const places = Array.from({ length: count }, (_, place) => place);
  const squares = places.flatMap((row) => places.filter((column) => qr.isDark(row, column)).map((column) => `M${column + QR_BORDER} ${row + QR_BORDER}h1v1h-1z`));
  return { size: count + 2 * QR_BORDER, path: squares.join("") };
}

function svg(tag, attributes, ...children) {
  const element = document.createElementNS(SVG_NAMESPACE, tag);
  for (const [name, value] of Object.entries(attributes)) element.setAttribute(name, String(value));
  for (const child of children) element.append(child);
  return element;
}

function qrImage(text) {
  const { size, path } = qrPicture(globalThis.qrcode, text);
  return svg("svg", { viewBox: `0 0 ${size} ${size}`, role: "img", "aria-label": "QR code that links a phone to Arty", class: "qr", "shape-rendering": "crispEdges" },
    svg("rect", { width: size, height: size, fill: "#ffffff" }), svg("path", { d: path, fill: "#000000" }));
}

async function hasNoModel(settings) {
  try {
    const { data } = await ask(settings, "GET", "/v1/models?all=1");
    return !data.some((model) => model.available !== false);
  } catch (error) {
    return error.status === ENGINE_NOT_ANSWERING;
  }
}

async function finishedJob(settings, id, wait) {
  for (let polls = 0; polls < MOST_POLLS; polls += 1) {
    const job = await ask(settings, "GET", `/v1/chat/jobs/${encodeURIComponent(id)}`);
    if (job.status !== RUNNING) return job;
    await wait(POLL_MS);
  }
  throw new Error(NO_ANSWER_YET);
}

export async function answerTo(settings, question, wait = sleep) {
  const { id } = await ask(settings, "POST", "/v1/chat/jobs", { client: CLIENT, messages: [{ role: "user", content: question }] });
  const job = await finishedJob(settings, id, wait);
  if (job.status === ANSWERED) return job.answer;
  throw new Error(await hasNoModel(settings) ? NO_MODEL : job.error);
}

function teller(element) {
  return (text, isProblem = false) => {
    element.textContent = text;
    element.className = isProblem ? "notice problem" : "notice";
  };
}

export function start({ storage, location, wait = sleep }) {
  const [askPlace, codePlace] = ["ask", "code"].map((id) => document.getElementById(id));
  const [tell, tellCode] = ["status", "code-status"].map((id) => teller(document.getElementById(id)));
  const showProblem = (text) => tell(text, true);
  let current = null;

  const showAddresses = () => {
    document.getElementById("address").textContent = location.origin;
    for (const id of ["api-address", "starfire-address"]) document.getElementById(id).textContent = location.origin + API_PATH;
  };

  const forgetButton = () => h("button", { type: "button", onclick: forgetKey }, "Forget the key in this browser");
  const savedKeyButton = () => ((storage?.getItem(SETTINGS_KEY) ?? null) === null ? [] : [forgetButton()]);
  const isSignedInWith = (settings) => settings === current;

  const signOut = (problem = "", movesFocus = true) => {
    current = null;
    const form = keyForm({ onKeys: signIn, showProblem });
    askPlace.replaceChildren(form, ...savedKeyButton());
    if (movesFocus) form.querySelector("input").focus();
    codePlace.replaceChildren();
    tellCode(CODE_NEEDS_KEY);
    if (problem) showProblem(problem);
    else tell(NEEDS_KEY);
  };

  const forgetKey = () => {
    storage?.removeItem(SETTINGS_KEY);
    signOut();
  };

  const saveTyped = (settings) => {
    const { accessId, accessSecret } = settings.accessId ? settings : loadSettings(storage) ?? settings;
    saveSettings(storage, { ...settings, accessId, accessSecret });
  };

  const signIn = async (settings, isTyped = true) => {
    current = settings;
    try {
      await ask(settings, "GET", "/v1/models");
    } catch (error) {
      if (!isSignedInWith(settings)) return undefined;
      return signOut(error.status === UNAUTHORISED ? KEY_REFUSED : error.message, isTyped);
    }
    if (!isSignedInWith(settings)) return undefined;
    if (isTyped) saveTyped(settings);
    const question = showQuestion(settings);
    if (isTyped) question.focus();
    return offerCode(settings);
  };

  const showQuestion = (settings) => {
    const question = h("textarea", { name: "question", rows: 3, maxlength: 2000 });
    const send = h("button", { type: "submit", class: "primary" }, "Ask");
    const answer = h("div", { class: "answer", "aria-live": "polite" });
    const waitWhileSignedIn = async (milliseconds) => {
      await wait(milliseconds);
      if (!isSignedInWith(settings)) throw new Error(NEEDS_KEY);
    };
    const onsubmit = async (event) => {
      event.preventDefault();
      if (send.disabled) return;
      const asked = question.value.trim();
      if (!asked) return showProblem(NO_QUESTION);
      send.disabled = true;
      answer.textContent = "";
      tell(THINKING);
      try {
        const words = await answerTo(settings, asked, waitWhileSignedIn);
        if (!isSignedInWith(settings)) return;
        answer.textContent = words;
        tell(HERE_IT_IS);
      } catch (error) {
        if (!isSignedInWith(settings)) return;
        if (error.status === UNAUTHORISED) return signOut(KEY_REFUSED);
        showProblem(error.message);
      } finally {
        send.disabled = false;
      }
    };
    askPlace.replaceChildren(
      h("form", { onsubmit }, h("label", {}, "Your question", question),
        h("div", { class: "row" }, send, forgetButton())),
      answer);
    tell(READY);
    return question;
  };

  const offerCode = (settings) => {
    if (isOnlyThisMachine(location.hostname)) return tellCode(ONLY_HERE);
    const show = h("button", { type: "button", onclick: () => showCode(settings, show) }, "Show the QR code");
    codePlace.replaceChildren(show);
    return tellCode(CODE_READY);
  };

  const showCode = async (settings, show) => {
    show.disabled = true;
    try {
      const made = await ask(settings, "POST", "/v1/phone-link/offers", accessToHandOver(settings, location.origin));
      if (!isSignedInWith(settings)) return;
      const image = qrImage(linkText(location.origin, made));
      codePlace.replaceChildren(image);
      tellCode(SCAN_NOW);
      const outcome = await outcomeOf(settings, made.offer, () => codePlace.children[0] === image);
      if (!outcome) return;
      offerCode(settings);
      tellCode(outcome.state === LINKED ? `Linked: ${outcome.name}.` : CODE_ENDED);
    } catch (error) {
      if (!isSignedInWith(settings)) return;
      offerCode(settings);
      tellCode(error.message, true);
    }
  };

  const outcomeOf = async (settings, offer, isShown) => {
    while (isShown()) {
      const outcome = await ask(settings, "GET", `/v1/phone-link/offers/${encodeURIComponent(offer)}`);
      if (outcome.state !== WAITING) return isShown() ? outcome : null;
      await wait(POLL_MS);
    }
    return null;
  };

  showAddresses();
  const saved = loadSettings(storage);
  if (!saved) return signOut("", false);
  tell("Checking the saved key...");
  askPlace.replaceChildren(...savedKeyButton());
  return signIn(saved, false);
}

function storageOf(page) {
  try {
    return page.localStorage;
  } catch {
    return null;
  }
}

if (globalThis.document?.getElementById?.("code-status")) start({ storage: storageOf(window), location: window.location });
