const CACHE = "arty-ios-v57";
const SHELL = [
  "./", "index.html", "app.css", "manifest.webmanifest",
  "js/answerguard.js", "js/api.js", "js/app.js", "js/approvecomputer.js", "js/appupdate.js", "js/artybox.js", "js/authorise.js", "js/branches.js", "js/cardpager.js", "js/chat.js", "js/checkins.js", "js/computers.js", "js/confidence.js", "js/confidencesetting.js", "js/connection.js", "js/connectionfields.js", "js/conversations.js", "js/dom.js", "js/extraruntimes.js", "js/forgetask.js", "js/heldwatch.js", "js/hiddentext.js", "js/homedevices.js", "js/homevoicepage.js", "js/jobanswers.js", "js/laterpage.js", "js/links.js", "js/live.js", "js/livecamera.js", "js/manage.js", "js/markdown.js", "js/memory.js", "js/memoryedit.js", "js/memorylive.js", "js/memoryorigin.js", "js/memorytext.js", "js/memorytextpage.js", "js/messagestamp.js",
  "js/modelshelf.js", "js/modeltier.js", "js/native.js", "js/nativecall.js", "js/nativeinbox.js", "js/nativelectures.js", "js/notifications.js", "js/outbox.js", "js/ownkey.js", "js/ownpc.js", "js/ownpcpage.js", "js/personafile.js", "js/personafilepage.js", "js/phone.js", "js/phonelink.js", "js/pictures.js", "js/plugins.js", "js/pluginspage.js", "js/qr.js", "js/quiethours.js", "js/ratingreason.js", "js/remote.js", "js/replymode.js", "js/savefile.js", "js/scanner.js", "js/seentext.js", "js/servervoice.js", "js/settings.js", "js/settingsfields.js", "js/settingspages.js", "js/setup.js", "js/setupcode.js", "js/shares.js", "js/snooze.js", "js/spokenreply.js", "js/steps.js", "js/stepsheet.js", "js/stopping.js", "js/tasks.js", "js/turnstatus.js", "js/undopage.js",
  "js/updates.js", "js/version.js", "js/voicechoice.js", "js/wakewords.js", "js/watchersettings.js",
  "fonts/plex_sans_regular.ttf", "fonts/plex_sans_medium.ttf", "fonts/plex_sans_semibold.ttf", "fonts/plex_mono_regular.ttf",
  "icons/icon-180.png", "icons/icon-192.png", "icons/icon-512.png",
];

self.addEventListener("install", (event) => {
  event.waitUntil(caches.open(CACHE).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (event) => {
  event.waitUntil(caches.keys()
    .then((names) => Promise.all(names.filter((name) => name !== CACHE).map((name) => caches.delete(name))))
    .then(() => self.clients.claim()));
});

function isAppFile(request) {
  const url = new URL(request.url);
  return request.method === "GET" && url.origin === self.location.origin && url.pathname.startsWith(new URL("./", self.location).pathname);
}

function withoutQuery(request) {
  const url = new URL(request.url);
  url.search = "";
  return url.href;
}

async function networkFirst(request) {
  const cache = await caches.open(CACHE);
  try {
    const response = await fetch(request);
    if (response.ok) cache.put(withoutQuery(request), response.clone());
    return response;
  } catch (error) {
    const cached = await cache.match(request, { ignoreSearch: true });
    if (cached) return cached;
    throw error;
  }
}

self.addEventListener("fetch", (event) => {
  if (isAppFile(event.request)) event.respondWith(networkFirst(event.request));
});
