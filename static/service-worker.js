const CACHE_NAME = "knockout-public-v1";
const PUBLIC_SHELL = [
  "/",
  "/manifest.webmanifest",
  "/static/public.js",
  "/static/tournament.css",
  "/static/responsive.css",
  "/static/tournament-splash.css",
  "/static/pwa-public.css",
  "/static/images/football-field-friends.webp",
  "/static/images/young-footballer.webp",
  "/static/icons/tournament-icon-180.png",
  "/static/icons/tournament-icon-192.png",
  "/static/icons/tournament-icon-512.png"
];

self.addEventListener("install", event => {
  event.waitUntil(caches.open(CACHE_NAME).then(cache => cache.addAll(PUBLIC_SHELL)));
});

self.addEventListener("activate", event => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names.filter(name => name.startsWith("knockout-public-") && name !== CACHE_NAME).map(name => caches.delete(name)));
    await self.clients.claim();
  })());
});

self.addEventListener("message", event => {
  if (event.data?.type === "SKIP_WAITING") self.skipWaiting();
});

self.addEventListener("fetch", event => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;
  if (url.pathname === "/service-worker.js" || url.pathname.startsWith("/admin")) return;

  if (url.pathname === "/api/state") {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE_NAME);
      try {
        const response = await fetch(request);
        if (response.ok && response.type === "basic") await cache.put(request, response.clone());
        return response;
      } catch (_error) {
        const saved = await cache.match(request);
        if (!saved) return new Response(JSON.stringify({ error: "offline", teams: [], rounds: [], rankings: [] }), {
          status: 503,
          headers: { "Content-Type": "application/json", "X-KTM-Offline": "1" }
        });
        const headers = new Headers(saved.headers);
        headers.set("X-KTM-Offline", "1");
        headers.set("Cache-Control", "no-store");
        return new Response(await saved.arrayBuffer(), { status: 200, headers });
      }
    })());
    return;
  }

  if (url.pathname === "/" || url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    event.respondWith((async () => {
      const cache = await caches.open(CACHE_NAME);
      try {
        const response = await fetch(request);
        if (response.ok && response.type === "basic") await cache.put(request, response.clone());
        return response;
      } catch (_error) {
        const saved = await cache.match(request);
        return saved || Response.error();
      }
    })());
  }
});
