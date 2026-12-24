const PAGE_SIZE = 200;
const NO_RECORD = "No record of where this came from";

function key(name, fact) {
  return JSON.stringify([name, fact]);
}

async function allOrigins(api) {
  const origins = new Map();
  let offset = 0;
  while (Number.isInteger(offset)) {
    const page = await api.memoryFacts({ offset, limit: PAGE_SIZE });
    for (const item of page.facts ?? []) if (item.fact && "came_from" in item) origins.set(key(item.entity, item.fact), item.came_from);
    offset = page.next_offset > offset ? page.next_offset : null;
  }
  return origins;
}

export async function memoryOrigins(api) {
  const origins = await allOrigins(api).catch(() => new Map());
  return (name, fact) => (origins.has(key(name, fact)) ? sentence(origins.get(key(name, fact))) : "");
}

function sentence(cameFrom) {
  return cameFrom ? cameFrom[0].toUpperCase() + cameFrom.slice(1) : NO_RECORD;
}
