import { fill, h, withBusy } from "./dom.js";
import { inputLine, isSame, linesOf, numberOf, pickLine, problemLine, tellProblem } from "./settingsfields.js";

const STYLE_WORDS = { chat: "Chat completions (most services)", messages: "Messages" };
const DEFAULT_TIMEOUT_SECONDS = 60;
const KEY_KEPT = "saved, leave empty to keep it";
const KEY_NEEDED = "the key this service gave you";
const NEEDS_SHORT_NAME = "Give this connection a short name first.";
const SAME_SHORT_NAME = "Another connection already has this short name.";
const TESTING = "Asking the service one short question...";
const EMPTY_MODEL = { model: "", label: "", input_price: null, output_price: null };

export function headersOf(text) {
  return Object.fromEntries(linesOf(text).map((line) => {
    const colon = line.indexOf(":");
    return colon < 0 ? [line, ""] : [line.slice(0, colon).trim(), line.slice(colon + 1).trim()];
  }));
}

function modelRow(model, onRemove) {
  const name = inputLine("Model name at the service", model.model);
  const label = inputLine("Name you see", model.label);
  const input = inputLine("Price of a million tokens it reads", model.input_price, { inputmode: "decimal" });
  const output = inputLine("Price of a million tokens it writes", model.output_price, { inputmode: "decimal" });
  const row = { read: () => ({ model: name.input.value.trim(), label: label.input.value.trim() || null,
    input_price: numberOf(input.input.value), output_price: numberOf(output.input.value) }) };
  row.element = h("fieldset", { class: "form" }, h("legend", {}, "Model"), name.element, label.element, input.element, output.element,
    h("button", { type: "button", class: "button", onclick: () => onRemove(row) }, "Remove this model"));
  return row;
}

function modelRows(models) {
  const list = h("div", { class: "form" });
  let rows = [];
  const showRows = () => list.replaceChildren(...rows.map((row) => row.element));
  const remove = (gone) => {
    rows = rows.filter((row) => row !== gone);
    showRows();
  };
  const add = (model) => {
    rows = [...rows, modelRow(model, remove)];
    showRows();
  };
  models.forEach(add);
  const more = h("button", { type: "button", class: "button", onclick: () => add(EMPTY_MODEL) }, "Add a model");
  return { element: h("div", {}, list, more), read: () => rows.map((row) => row.read()) };
}

function connectionInputs(saved, view, line) {
  const keptHeaders = saved?.header_names?.length ? ` Saved: ${saved.header_names.join(", ")}. Leave empty to keep them.` : "";
  const headers = h("textarea", { rows: "2", autocapitalize: "none", spellcheck: "false" });
  headers.value = "";
  return {
    name: inputLine("Name", saved?.name, { autocapitalize: "words" }),
    address: inputLine("Address", saved?.address, { inputmode: "url", placeholder: "https://api.example.com/v1" }, line),
    style: pickLine("How it talks", view.styles.map((found) => [found, STYLE_WORDS[found] ?? found]), saved?.style ?? view.styles[0]),
    key: inputLine("Key", "", { type: "password", placeholder: saved?.has_key ? KEY_KEPT : KEY_NEEDED }),
    headers: { input: headers, element: h("label", {}, `Extra headers, one a line, such as X-Team: home.${keptHeaders}`, headers) },
    models: modelRows(saved?.models ?? [EMPTY_MODEL]),
    cap: inputLine("Most it may cost in a month (empty means no limit)", saved?.monthly_cap, { inputmode: "decimal" }),
    timeout: inputLine("Seconds to wait for an answer", saved?.timeout_seconds ?? DEFAULT_TIMEOUT_SECONDS, { inputmode: "decimal" }),
    limit: pickLine("Name of its reply limit", view.reply_limit_fields.map((found) => [found, found]), saved?.reply_limit_field ?? view.reply_limit_fields[0]),
  };
}

function typedIn(inputs) {
  return { name: inputs.name.input.value.trim(), address: inputs.address.input.value.trim(), style: inputs.style.select.value,
    models: inputs.models.read(), monthly_cap: numberOf(inputs.cap.input.value), timeout_seconds: numberOf(inputs.timeout.input.value),
    reply_limit_field: inputs.limit.select.value };
}

function secretsIn(inputs) {
  const key = inputs.key.input.value.trim();
  const headers = headersOf(inputs.headers.input.value);
  return { ...(key ? { key } : {}), ...(Object.keys(headers).length ? { headers } : {}) };
}

function questionFor(sentences, test) {
  const yes = h("button", { type: "button", class: "button" }, "Yes, test it");
  yes.addEventListener("click", () => withBusy(yes, () => test(sentences)));
  return [`${sentences.join(" ")} `, yes];
}

function testButton(api, card, draft) {
  const outcome = h("p", { class: "notice", role: "status" });
  const button = h("button", { type: "button", class: "button" }, "Test this connection");
  const test = async (agreed) => {
    card.tell(card.name ? "" : NEEDS_SHORT_NAME);
    if (!card.name) return;
    fill(outcome, TESTING);
    try {
      fill(outcome, (await api.testConnection(card.name, draft(), agreed)).message);
    } catch (error) {
      const asks = error.answer?.type === "needs_yes" ? error.answer.asks : null;
      fill(outcome, ...(asks ? questionFor(asks.map((ask) => ask.sentence), test) : [error.message]));
    }
  };
  button.addEventListener("click", () => withBusy(button, () => test()));
  return { button, outcome };
}

function connectionCard(id, saved, view, api, onRemove) {
  const line = problemLine();
  const shortName = saved ? null : inputLine("Short name (small letters, digits and -)", "");
  const inputs = connectionInputs(saved, view, line);
  const start = typedIn(inputs);
  const draft = () => ({ ...typedIn(inputs), ...secretsIn(inputs) });
  const card = {
    controls: [shortName?.input, inputs.name.input, inputs.address.input].filter(Boolean),
    get name() { return shortName ? shortName.input.value.trim() : id; },
    read: () => (saved && isSame(draft(), start) ? saved : draft()),
    tell: (message) => {
      if (message) card.element.open = true;
      tellProblem(line, [], message);
    },
  };
  const { button, outcome } = testButton(api, card, draft);
  const { name, address, style, key, headers, models, cap, timeout, limit } = inputs;
  card.element = h("details", { class: "card", open: !saved }, h("summary", {}, saved ? `${saved.name} (${id})` : "New connection"),
    h("div", { class: "form" }, shortName?.element, [name, address, style, key, headers, models, cap, timeout, limit].map(({ element }) => element),
      h("div", { class: "row" }, button, h("button", { type: "button", class: "button", onclick: () => onRemove(card) }, "Remove this connection")), outcome));
  return card;
}

export function connectionsField(setting, view, api) {
  const line = problemLine();
  const list = h("div", { class: "form" });
  const field = { controls: [], line, items: [], read: () => Object.fromEntries(field.items.map((card) => [card.name, card.read()])) };
  const showCards = (cards) => {
    field.items = cards;
    list.replaceChildren(...cards.map((card) => card.element));
  };
  const remove = (gone) => showCards(field.items.filter((card) => card !== gone));
  const add = (id, saved) => {
    const card = connectionCard(id, saved, view, api, remove);
    showCards([...field.items, card]);
    return card;
  };
  Object.entries(setting.value ?? {}).forEach(([id, saved]) => add(id, saved));
  const more = h("button", { type: "button", class: "button", onclick: () => add("", null).controls[0].focus?.() }, "Add a connection");
  field.hasOwnProblem = () => {
    const names = field.items.map((card) => card.name);
    const wrong = field.items.find((card, place) => !card.name || names.indexOf(card.name) !== place);
    wrong?.tell(wrong.name ? SAME_SHORT_NAME : NEEDS_SHORT_NAME);
    wrong?.controls[0].focus?.();
    return Boolean(wrong);
  };
  field.element = h("fieldset", { class: "form" }, h("legend", {}, setting.label), h("p", { class: "notice" }, setting.help), list, more, line);
  return field;
}
