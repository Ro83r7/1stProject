// API-Client. Mandant wird pro Gerät gemerkt und als X-Tenant-Header gesendet
// (bzw. als ?tenant= bei <img>/<video>-URLs). Phase 2: Bearer-Token statt Dev-Modus.
const TENANT_KEY = 'swinglab.tenant';

export const tenant = {
  get: () => localStorage.getItem(TENANT_KEY) || 'default',
  set: (slug) => localStorage.setItem(TENANT_KEY, slug),
};

async function request(method, path, body) {
  const opts = { method, headers: { 'X-Tenant': tenant.get() } };
  if (body !== undefined) {
    opts.headers['Content-Type'] = 'application/json';
    opts.body = JSON.stringify(body);
  }
  const res = await fetch(`/api${path}`, opts);
  if (!res.ok) {
    let msg = res.statusText;
    try { const j = await res.json(); msg = typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail); } catch { /* */ }
    if (res.status === 404 && path === '/meta') { tenant.set('default'); }
    throw new Error(msg);
  }
  return res.json();
}

export const api = {
  get: (p) => request('GET', p),
  post: (p, b = {}) => request('POST', p, b),
  put: (p, b) => request('PUT', p, b),
  del: (p) => request('DELETE', p),
  url: (p) => `/api${p}${p.includes('?') ? '&' : '?'}tenant=${encodeURIComponent(tenant.get())}`,
  upload(path, formData, onProgress) {
    return new Promise((resolve, reject) => {
      const xhr = new XMLHttpRequest();
      xhr.open('POST', `/api${path}`);
      xhr.setRequestHeader('X-Tenant', tenant.get());
      xhr.upload.onprogress = (e) => e.lengthComputable && onProgress(e.loaded / e.total);
      xhr.onload = () => {
        let data = null;
        try { data = JSON.parse(xhr.responseText); } catch { /* */ }
        if (xhr.status >= 200 && xhr.status < 300) resolve(data);
        else reject(new Error((data && data.detail) || `Upload fehlgeschlagen (${xhr.status})`));
      };
      xhr.onerror = () => reject(new Error('Netzwerkfehler beim Upload'));
      xhr.send(formData);
    });
  },
};
