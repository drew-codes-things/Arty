const OWN_CACHES = "arty-ios-";

async function clearOwnCaches() {
  const names = await caches.keys();
  await Promise.all(names.filter((name) => name.startsWith(OWN_CACHES)).map((name) => caches.delete(name)));
}

function showTheNewPage(page) {
  page.navigate?.(page.url).catch((error) => console.warn("The page has to be opened again:", error?.message));
}

async function end() {
  await self.registration.unregister();
  await clearOwnCaches();
  const pages = await self.clients.matchAll({ type: "window" });
  pages.forEach(showTheNewPage);
}

self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(end()));
