export const MOST_FILE_BYTES = 900 * 1024;
export const TOO_LARGE = "That file is too large to be a persona file.";
export const NOT_A_PERSONA_FILE = "That isn't a persona file.";

export async function readPersonaFile(chosen) {
  if (chosen.size > MOST_FILE_BYTES) throw new Error(TOO_LARGE);
  let file = null;
  try {
    file = JSON.parse(await chosen.text());
  } catch {
    throw new Error(NOT_A_PERSONA_FILE);
  }
  if (typeof file !== "object" || file === null || Array.isArray(file)) throw new Error(NOT_A_PERSONA_FILE);
  return file;
}

function counted(count, one, many) {
  return `${count} ${count === 1 ? one : many}`;
}

export function exportSummary(answer) {
  const lines = [answer.warning];
  if (answer.hidden) lines.push(`${counted(answer.hidden, "private thing was", "private things were")} hidden or left out.`);
  if (answer.left_out) lines.push(`${counted(answer.left_out, "fact was", "facts were")} left out because the file has no room for them.`);
  if (answer.would_be_refused?.length) lines.push(`Another Arty would refuse this persona. ${answer.would_be_refused.join(" ")}`);
  return lines.join(" ");
}

export function importSummary(item) {
  const parts = [];
  if (item.persona) parts.push("a style");
  if (item.settings.length) parts.push(counted(item.settings.length, "setting", "settings"));
  if (item.facts) parts.push(counted(item.facts, "remembered fact", "remembered facts"));
  return parts.join(", ") || "nothing left in use";
}
