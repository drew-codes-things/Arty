export const MOST_FILE_BYTES = 500_000;
export const TOO_LARGE = "That file is too large to be a plugin: at most 500 KB.";
export const NOT_A_ZIP = "Choose the plugin's .zip file.";
export const OUTSIDE_WORDS = "Everything below was written by whoever made it, and I have not checked it:";
const DIVIDER = `\n${OUTSIDE_WORDS}\n`;
const ARCHIVE_ENDING = ".zip";
const CHARACTERS_AT_ONCE = 0x8000;
const STILL_AT_IT = new Set(["waiting", "queued", "running"]);
const LOOK_AGAIN_MS = 1500;
const MOST_LOOKS = 20;

const pluginPath = (name) => `/v1/plugins/${encodeURIComponent(name)}`;
const taskOf = (api, id) => api.request("GET", `/v1/tasks/${encodeURIComponent(id)}`);
const realSleep = (milliseconds) => new Promise((resolve) => setTimeout(resolve, milliseconds));

export function cardParts(text) {
  const at = text.indexOf(DIVIDER);
  return at < 0 ? { ours: text, theirs: "" } : { ours: text.slice(0, at), theirs: text.slice(at + DIVIDER.length) };
}

export function answerableCard(asked, task) {
  const { message, card } = task?.waiting ?? {};
  const isWhole = task?.status === "waiting" && message === asked.card && Boolean(cardParts(asked.card).theirs);
  return isWhole && card ? card : null;
}

async function withItsTask(api, asked) {
  try {
    return { ...asked, answers: answerableCard(asked, await taskOf(api, asked.task_id)) };
  } catch {
    return { ...asked, answers: null };
  }
}

export async function readShelf(api) {
  const shelf = await api.request("GET", "/v1/plugins");
  return { ...shelf, waiting: await Promise.all(shelf.waiting.map((asked) => withItsTask(api, asked))) };
}

export const switchAll = (api, on) => api.request("PUT", "/v1/plugins", { on });
export const switchOne = (api, name, on) => api.request("PUT", pluginPath(name), { on });
export const removePlugin = (api, name) => api.request("DELETE", pluginPath(name));
export const askForPlaced = (api, file) => api.request("POST", "/v1/plugins", { file });

function toBase64(bytes) {
  let binary = "";
  for (let start = 0; start < bytes.length; start += CHARACTERS_AT_ONCE) binary += String.fromCharCode(...bytes.subarray(start, start + CHARACTERS_AT_ONCE));
  return btoa(binary);
}

export async function askForFile(api, chosen) {
  if (!chosen?.name.toLowerCase().endsWith(ARCHIVE_ENDING)) throw new Error(NOT_A_ZIP);
  if (chosen.size > MOST_FILE_BYTES) throw new Error(TOO_LARGE);
  const data = toBase64(new Uint8Array(await chosen.arrayBuffer()));
  return api.request("POST", "/v1/plugins", { file: chosen.name, data });
}

export async function answerCard(api, asked, action, { sleep = realSleep, isWanted = () => true } = {}) {
  await api.decideTask(asked.task_id, action, "", asked.answers ?? "");
  for (let look = 0; look < MOST_LOOKS && isWanted(); look += 1) {
    const task = await taskOf(api, asked.task_id).catch(() => null);
    if (task && !STILL_AT_IT.has(task.status)) return task.result ?? "";
    await sleep(LOOK_AGAIN_MS);
  }
  return "";
}
