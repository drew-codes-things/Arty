import { withMemoryWarning } from "./live.js";

const SOURCE_WORDS = {
  chat: "Learned in a chat",
  tool: "Arty's memory tool",
  app: "Memory page",
  text: "Edited as text",
  forget: "Forgotten",
  tidy: "Nightly tidy-up",
  restore: "Tidy-up undone",
  found: "As Arty found it",
};
const UNKNOWN_SOURCE = "Changed";

function sourceWords(version) {
  if (version.source === "rollback") return `Rolled back to #${version.rolled_back_to}`;
  return SOURCE_WORDS[version.source] ?? UNKNOWN_SOURCE;
}

function count(value) {
  return Number.isFinite(value) ? value : 0;
}

export function versionSummary(version) {
  return `#${version.id} ${sourceWords(version)}: ${count(version.added)} added, ${count(version.removed)} removed, ${count(version.facts)} facts`;
}

function sureness(answer) {
  const changed = count(answer?.evidence_changed);
  return changed ? `Updated how sure Arty is about ${changed} ${changed === 1 ? "fact" : "facts"}.` : "";
}

export function saveOutcome(answer) {
  const sure = sureness(answer);
  if (!answer?.changed) return withMemoryWarning(sure || "No changes to save.", answer);
  const saved = `Saved as #${answer.saved_version}: ${count(answer.added)} added, ${count(answer.removed)} removed.`;
  return withMemoryWarning(sure ? `${saved} ${sure}` : saved, answer);
}

export function largeDeleteQuestion(removing) {
  return `Remove ${removing} ${removing === 1 ? "fact" : "facts"}? You can roll this back from History.`;
}

export function confirmedSave(counted, current) {
  return counted === current ? { text: counted, confirm: true } : { text: current, confirm: false };
}

export function refusalText(lines) {
  return lines.map((item) => `Line ${item.line}: ${item.problem}`).join("\n");
}
