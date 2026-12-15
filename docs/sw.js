// Garde l'application installable et utilisable hors connexion (dernières données vues).
const CACHE = "jc-pilote-v10";
const COQUILLE = ["./", "index.html", "manifest.webmanifest", "icone-192.png", "icone-512.png"];

self.addEventListener("install", e => {
  e.waitUntil(caches.open(CACHE).then(c => c.addAll(COQUILLE)));
  self.skipWaiting();
});

self.addEventListener("activate", e => {
  e.waitUntil(caches.keys().then(ks => Promise.all(ks.filter(k => k !== CACHE).map(k => caches.delete(k)))));
  self.clients.claim();
});

// Réseau d'abord (données toujours fraîches), copie en cache en secours.
self.addEventListener("fetch", e => {
  if (e.request.method !== "GET") return;
  // Vidéos et demandes « par morceaux » (Range) : on laisse le navigateur faire seul. Les intercepter empêchait
  // la lecture sur téléphone (15/12). On ne garde en secours que les pages de l'appli elle-même.
  const url = new URL(e.request.url);
  if (e.request.headers.has("range") || /\.(mp4|mov|webm)$/i.test(url.pathname) || e.request.destination === "video") return;
  e.respondWith(
    fetch(e.request).then(r => {
      const copie = r.clone();
      caches.open(CACHE).then(c => c.put(e.request, copie));
      return r;
    }).catch(() => caches.match(e.request))
  );
});

// Notifications envoyées par le système (publication faite, erreur, action à faire).
self.addEventListener("push", e => {
  let d = {};
  try { d = e.data.json(); } catch (x) { d = {titre: "Jeune Chrétien", corps: e.data ? e.data.text() : ""}; }
  e.waitUntil(self.registration.showNotification(d.titre || "Jeune Chrétien", {
    body: d.corps || "", icon: "icone-192.png", badge: "icone-192.png", data: {url: d.url || "./"}, tag: d.tag
  }));
});

self.addEventListener("notificationclick", e => {
  e.notification.close();
  e.waitUntil(clients.openWindow(e.notification.data.url));
});
