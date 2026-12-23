// Cache only public static assets. API responses, HTML forms and applicant data are never cached.
const CACHE='d506-static-v2';
self.addEventListener('install',event=>event.waitUntil(caches.open(CACHE).then(cache=>cache.addAll(['/static/app.css','/static/app.js','/static/manage.js','/static/icon.svg']))));
self.addEventListener('activate',event=>event.waitUntil(caches.keys().then(keys=>Promise.all(keys.filter(key=>key.startsWith('d506-static-')&&key!==CACHE).map(key=>caches.delete(key))))));
self.addEventListener('fetch',event=>{const url=new URL(event.request.url);if(event.request.method==='GET'&&url.origin===location.origin&&url.pathname.startsWith('/static/'))event.respondWith(fetch(event.request).catch(()=>caches.match(event.request)));});
