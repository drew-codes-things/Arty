export const MAX_BRANCHES = 10;
export const MAX_TURN_IDS = 20;
export const MAX_TOOL_NAMES = 50;
export const MAX_HEARD_CHARS = 2000;
export const HEARD_LABEL = "Heard as";
export const SENT_LABEL = "First sent as";
export const TOO_MANY_BRANCHES = `This chat already has ${MAX_BRANCHES} branches. Start a new chat to fix more.`;
export const NOTHING_CHANGED = "Change the words first, then send the fix.";
export const QUANT_UNKNOWN = "quantisation not reported";
export const COMPARE_STATES_RUNNING = new Set(["running", "waiting"]);

const unique = (items) => [...new Set(items)];

export function branchCount(conversation) {
  return (conversation?.branches?.length ?? 0) + 1;
}

export function canFixTurn(conversation, index) {
  const message = conversation?.messages?.[index];
  if (message?.role !== "user" || message.failed || message.delivery || !String(message.content ?? "").trim()) return false;
  return conversation.messages.slice(index + 1).some((later) => later.role === "assistant");
}

export function heardLine(message) {
  if (typeof message?.heardAs !== "string" || !message.heardAs) return "";
  return `${message.voice ? HEARD_LABEL : SENT_LABEL}: ${message.heardAs}`;
}

export function turnIdsFrom(messages, index) {
  return unique(messages.slice(index).filter((message) => message.role === "user" && typeof message.turnId === "string" && message.turnId)
    .map((message) => message.turnId)).slice(0, MAX_TURN_IDS);
}

export function toolsFrom(messages, index) {
  return unique(messages.slice(index).filter((message) => message.role === "assistant").flatMap((message) => message.tools ?? [])
    .filter((name) => typeof name === "string" && name)).slice(0, MAX_TOOL_NAMES);
}

export function fixedBranch(conversation, index, corrected, { now = Date.now, newId } = {}) {
  const original = conversation.messages[index];
  const words = String(corrected ?? "").trim();
  if (!canFixTurn(conversation, index)) throw new RangeError("Only a user message that was answered can be fixed.");
  if (!words || words === original.content.trim()) throw new RangeError(NOTHING_CHANGED);
  if (branchCount(conversation) >= MAX_BRANCHES) throw new RangeError(TOO_MANY_BRANCHES);
  const kept = { id: conversation.branchId ?? newId(), messages: conversation.messages, created: conversation.branchCreated ?? 0 };
  const voice = original.voice === true;
  const fix = { heard: original.content.trim().slice(0, MAX_HEARD_CHARS), voice, turn_ids: turnIdsFrom(conversation.messages, index), tools: toolsFrom(conversation.messages, index) };
  const asked = {
    role: "user", content: words, attachments: original.attachments ?? [], sent: now(), turnId: newId(), heardAs: original.heardAs ?? original.content, voice, fix,
  };
  return {
    ...conversation, branchId: newId(), branchCreated: asked.sent, branches: [...(conversation.branches ?? []), kept],
    messages: [...conversation.messages.slice(0, index), asked],
  };
}

export function branchChoices(conversation) {
  const others = (conversation?.branches ?? []).map((branch) => ({ id: branch.id, created: branch.created, active: false }));
  const active = { id: conversation?.branchId, created: conversation?.branchCreated ?? 0, active: true };
  return [...others, active].sort((a, b) => a.created - b.created).map((branch, index) => ({ ...branch, label: String(index + 1) }));
}

export function switchedBranch(conversation, branchId) {
  const target = (conversation.branches ?? []).find((branch) => branch.id === branchId);
  if (!target) return conversation;
  const current = { id: conversation.branchId, messages: conversation.messages, created: conversation.branchCreated ?? 0 };
  return {
    ...conversation, branchId: target.id, branchCreated: target.created, messages: target.messages,
    branches: [...conversation.branches.filter((branch) => branch.id !== branchId), current],
  };
}

const STOPPED_BY_THE_FIX = "cancelled";

function receiptOutcome(state) {
  return state === STOPPED_BY_THE_FIX ? "stopped by the fix, never happened" : `${state}, not run again`;
}

export function receiptLines(arty) {
  const receipts = arty?.fix?.receipts;
  if (!Array.isArray(receipts)) return [];
  return receipts.map((receipt) => `${receipt.tool}${receipt.summary ? `: ${receipt.summary}` : ""} (${receiptOutcome(receipt.state)})`);
}

export function fixNote(arty) {
  return typeof arty?.fix?.note === "string" ? arty.fix.note : "";
}

export function compareMessages(messages, index) {
  const asked = messages[index];
  return messages.slice(0, index + 1).filter((message) => !message.failed && (message.role === "user" || message.role === "assistant"))
    .map((message) => ({ role: message.role, content: message.content, ...(message === asked && asked.fix ? { fix: asked.fix } : {}) }));
}

export function defaultPair(listing) {
  return (listing?.models ?? []).slice(0, 2).map((model) => model.model);
}

export function modelLine(result) {
  return `${result.model} · ${result.quantization ?? QUANT_UNKNOWN}`;
}

export function heldLines(result) {
  return (result.held ?? []).map((call) => `Held, not run: ${call.name}`);
}

export function contextSummary(context) {
  if (!context) return "";
  const count = context.messages?.length ?? 0;
  const left = context.left_out ? `, ${context.left_out} older left out` : "";
  return `Shared context: ${count} messages${left}, personal details hidden`;
}

export function contextLines(context) {
  return (context?.messages ?? []).map((message) => `${message.role}: ${message.content}${message.cut ? "..." : ""}`);
}

export function sameContext(report) {
  const sha = report?.context?.sha256;
  return Boolean(sha) && (report.results ?? []).every((result) => result.context_sha256 === sha);
}
