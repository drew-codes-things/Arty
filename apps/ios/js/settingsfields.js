import { h } from "./dom.js";

const NOT_PICKED = "Nothing picked";
const USUAL = "usual";
const ONLINE_PREFIX = "remote/online/";
const FIELD_WORDS = { temperature: "Variety (temperature)", top_k: "Words to pick from (top_k)", top_p: "Likely words only (top_p)",
  min_p: "Least likely word (min_p)", presence_penalty: "New subjects (presence_penalty)" };
let made = 0;

export function newId(what) {
  made += 1;
  return `settings-${what}-${made}`;
}

export function linesOf(text) {
  return String(text ?? "").split("\n").map((line) => line.trim()).filter(Boolean);
}

export function numberOf(text) {
  const typed = String(text ?? "").trim();
  if (!typed) return null;
  const found = Number(typed.replace(",", "."));
  return Number.isFinite(found) ? found : typed;
}

function inNameOrder(value) {
  if (!value || typeof value !== "object" || Array.isArray(value)) return value;
  return Object.fromEntries(Object.keys(value).sort().map((name) => [name, inNameOrder(value[name])]));
}

export function isSame(first, second) {
  return JSON.stringify(inNameOrder(first)) === JSON.stringify(inNameOrder(second));
}

export function problemLine() {
  return h("p", { id: newId("problem"), class: "error-text", role: "alert", hidden: true });
}

export function tellProblem(line, controls, message) {
  line.textContent = message;
  line.hidden = !message;
  for (const control of controls) control.setAttribute("aria-invalid", message ? "true" : "false");
}

export function described(props, ...lines) {
  return { ...props, "aria-describedby": lines.filter(Boolean).map((line) => line.id).join(" ") };
}

export function inputLine(label, value, props = {}, line = problemLine()) {
  const input = h("input", described({ type: "text", autocapitalize: "none", autocomplete: "off", spellcheck: "false", ...props }, line));
  input.value = String(value ?? "");
  const labelled = h("label", {}, label, input);
  return { input, line, labelled, element: h("div", {}, labelled, line), tell: (message) => tellProblem(line, [input], message) };
}

export function pickLine(label, options, value, ...lines) {
  const select = h("select", lines.length ? described({}, ...lines) : {},
    options.map(([key, words]) => h("option", { value: key, selected: key === value }, words)));
  select.value = value;
  return { select, element: h("label", {}, label, select) };
}

export function tick(label, isOn, props = {}, ...lines) {
  const box = h("input", described({ type: "checkbox", checked: isOn, ...props }, ...lines));
  box.checked = isOn;
  return { box, element: h("label", { class: "toggle" }, h("span", {}, label), box) };
}

function helpLine(setting) {
  return setting.help ? h("p", { id: newId("help"), class: "notice" }, setting.help) : null;
}

function namesOf(models, extra) {
  const known = models.map(({ name, label, tier_label: tier }) => [name, `${label && label !== name ? `${label} (${name})` : name}${tier ? `. ${tier}` : ""}`]);
  return [...known, ...extra.filter((name) => name && !models.some((model) => model.name === name)).map((name) => [name, name])];
}

function switchField(setting) {
  const line = problemLine();
  const help = helpLine(setting);
  const { box, element } = tick(setting.label, setting.value === true, { disabled: setting.fixed.length > 0 }, help, line);
  return { element: h("div", {}, element, help, line), controls: [box], line, read: () => box.checked };
}

function numberField(setting) {
  const help = helpLine(setting);
  const { low, high, unit } = setting.limits;
  const { input, element, line } = inputLine(`${setting.label} (${low} to ${high}${unit ? ` ${unit}` : ""})`, setting.value, { inputmode: "numeric" });
  return { element: h("div", {}, element, help), controls: [input], line, read: () => numberOf(input.value) };
}

function pickField(setting, options) {
  const line = problemLine();
  const help = helpLine(setting);
  const { select, element } = pickLine(setting.label, options, setting.value ?? "", help, line);
  return { element: h("div", {}, element, help, line), controls: [select], line, read: () => select.value };
}

function modelField(setting, view) {
  const none = setting.limits.required ? [] : [["", NOT_PICKED]];
  return pickField(setting, [...none, ...namesOf(view.models, [setting.value])]);
}

function onlineModelField(setting, view) {
  const providers = view.settings.find((found) => found.name === "providers")?.value ?? {};
  const options = Object.entries(providers).flatMap(([id, provider]) =>
    provider.models.map((model) => [`${ONLINE_PREFIX}${id}/${model.model}`, `${model.label || model.model} (${provider.name})`]));
  const isGone = setting.value && !options.some(([name]) => name === setting.value);
  return pickField(setting, [["", NOT_PICKED], ...options, ...(isGone ? [[setting.value, setting.value]] : [])]);
}

function ticksField(setting, options) {
  const line = problemLine();
  const help = helpLine(setting);
  const value = setting.value ?? [];
  const ticks = options.map(([name, words]) => ({ name, ...tick(words, value.includes(name), {}, line) }));
  return { element: h("fieldset", { class: "form" }, h("legend", {}, setting.label), help, ticks.map(({ element }) => element), line),
    controls: ticks.map(({ box }) => box), line,
    read: () => {
      const ticked = ticks.filter(({ box }) => box.checked).map(({ name }) => name);
      return [...value.filter((name) => ticked.includes(name)), ...ticked.filter((name) => !value.includes(name))];
    } };
}

function linesField(setting) {
  const value = setting.value ?? [];
  const fixed = value.filter((entry) => setting.fixed.includes(entry));
  const line = problemLine();
  const help = helpLine(setting);
  const area = h("textarea", described({ rows: "5", autocapitalize: "none", spellcheck: "false" }, help, line));
  area.value = value.filter((entry) => !fixed.includes(entry)).join("\n");
  return { element: h("div", {}, h("label", {}, `${setting.label} (one a line)`, area), help,
    fixed.length ? h("p", { class: "notice" }, `Always on this list: ${fixed.join(", ")}.`) : null,
    setting.readings?.length ? h("p", { class: "notice" }, `Arty reads these as: ${setting.readings.join("; ")}.`) : null, line),
  controls: [area], line, read: () => [...fixed, ...linesOf(area.value).filter((entry) => !fixed.includes(entry))] };
}

function tableField(setting, view, itemOf) {
  const value = setting.value ?? {};
  const line = problemLine();
  const help = helpLine(setting);
  const items = namesOf(view.models, Object.keys(value)).map(([name, words]) => ({ name, ...itemOf(words, value[name]) }));
  return { element: h("fieldset", { class: "form" }, h("legend", {}, setting.label), help, items.map((item) => item.element), line),
    controls: items.flatMap((item) => item.controls), line, items,
    read: () => Object.fromEntries(items.map((item) => [item.name, item.read()]).filter(([, found]) => found !== null)) };
}

function labelItem(words, value) {
  const { input, element, tell } = inputLine(words, value);
  return { element, controls: [input], tell, read: () => input.value.trim() || null };
}

function numberItem(words, value) {
  const { input, element, tell } = inputLine(words, value, { inputmode: "numeric", placeholder: USUAL });
  return { element, controls: [input], tell, read: () => numberOf(input.value) };
}

function samplingItem(fields) {
  return (words, value) => {
    const line = problemLine();
    const inputs = Object.entries(fields).map(([name, [low, high]]) => ({ name,
      ...inputLine(`${FIELD_WORDS[name] ?? name}, ${low} to ${high}`, value?.[name], { inputmode: "decimal", placeholder: USUAL }, line) }));
    const controls = inputs.map(({ input }) => input);
    const element = h("details", {}, h("summary", {}, words), h("div", { class: "form" }, inputs.map(({ labelled }) => labelled), line));
    const others = Object.fromEntries(Object.entries(value ?? {}).filter(([name]) => !(name in fields)));
    return { element, controls,
      tell: (message) => {
        if (message) element.open = true;
        tellProblem(line, controls, message);
      },
      read: () => {
        const typed = Object.fromEntries(inputs.map(({ name, input }) => [name, numberOf(input.value)]).filter(([, found]) => found !== null));
        return Object.keys({ ...typed, ...others }).length ? { ...typed, ...others } : null;
      } };
  };
}

const KINDS = {
  switch: switchField,
  number: numberField,
  model: modelField,
  online_model: onlineModelField,
  models: (setting, view) => ticksField(setting, namesOf(view.models, setting.value ?? [])),
  choices: (setting) => ticksField(setting, setting.limits.choices.map((name) => [name, name])),
  names: linesField,
  rules: linesField,
  model_labels: (setting, view) => tableField(setting, view, labelItem),
  model_numbers: (setting, view) => tableField(setting, view, numberItem),
  model_sampling: (setting, view) => tableField(setting, view, samplingItem(setting.limits.fields)),
};

export function settingField(setting, view, kinds = {}) {
  const build = kinds[setting.kind] ?? KINDS[setting.kind];
  if (!build) return null;
  const field = build(setting, view);
  const start = field.read();
  return Object.assign(field, { name: setting.name, hasChanged: () => !isSame(field.read(), start) });
}

export function clearProblems(fields) {
  for (const field of fields) {
    tellProblem(field.line, field.items ? [] : field.controls, "");
    for (const item of field.items ?? []) item.tell("");
  }
}

function placedProblem(fields, key, message) {
  const field = fields.find((found) => key === found.name || key.startsWith(`${found.name}/`));
  if (!field) return null;
  const about = key.slice(field.name.length + 1);
  const item = field.items?.find((found) => found.name === about);
  if (item) item.tell(message);
  else tellProblem(field.line, field.items ? [] : field.controls, about ? `${about}: ${message}` : message);
  return (item ?? field).controls[0] ?? field.line;
}

export function placeProblems(fields, problems) {
  const places = Object.entries(problems).map(([key, message]) => ({ message, control: placedProblem(fields, key, message) }));
  places.find(({ control }) => control)?.control.focus?.();
  return places.filter(({ control }) => !control).map(({ message }) => message);
}
