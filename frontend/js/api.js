// Small fetch wrapper used by every page.
// - adds the JWT ("Authorization: Bearer <token>") when the user is logged in
// - turns error responses into ApiError with the server's "detail" message
// - logs the user out automatically when the token is rejected (401)

class ApiError extends Error {
  // `reason` is the machine-readable code some endpoints add (e.g. "already_checked_in").
  constructor(status, message, errors = [], reason = null) {
    super(message);
    this.status = status;
    this.errors = errors;
    this.reason = reason;
  }
}

const api = (() => {
  const { services, apiPrefix, requestTimeoutMs } = window.CEMF_CONFIG;

  function url(service, path) {
    if (!services[service]) throw new Error(`Unknown service: ${service}`);
    return `${services[service]}${apiPrefix}${path}`;
  }

  async function request(service, path, { method = "GET", body, form, auth = true } = {}) {
    const headers = {};
    const token = auth ? window.cemfAuth.getToken() : null;
    if (token) headers.Authorization = `Bearer ${token}`;
    if (body !== undefined) headers["Content-Type"] = "application/json";

    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), requestTimeoutMs);
    let response;
    try {
      response = await fetch(url(service, path), {
        method,
        headers,
        body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
        signal: controller.signal,
      });
    } catch (err) {
      throw new ApiError(0, "Cannot reach the server. Check that the service is running.");
    } finally {
      clearTimeout(timer);
    }

    const data = response.status === 204 ? null : await response.json().catch(() => null);
    if (!response.ok) {
      if (response.status === 401 && token) window.cemfAuth.logout({ redirect: false });
      const detail = data?.detail;
      const message = typeof detail === "string" ? detail : `Request failed (${response.status})`;
      throw new ApiError(response.status, message, data?.errors ?? [], data?.reason ?? null);
    }
    return data;
  }

  // Fetch a protected file with the user's token (e.g. a certificate PDF) as a Blob.
  async function blob(service, path) {
    const token = window.cemfAuth.getToken();
    let response;
    try {
      response = await fetch(url(service, path), { headers: token ? { Authorization: `Bearer ${token}` } : {} });
    } catch {
      throw new ApiError(0, "Cannot reach the server. Check that the service is running.");
    }
    if (!response.ok) {
      const data = await response.json().catch(() => null);
      throw new ApiError(response.status, data?.detail ?? `Download failed (${response.status})`);
    }
    return response.blob();
  }

  // Fetch a protected file and save it.
  async function download(service, path, filename) {
    const blobUrl = URL.createObjectURL(await blob(service, path));
    const link = Object.assign(document.createElement("a"), { href: blobUrl, download: filename });
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(blobUrl), 10000);
  }

  return {
    url,
    get: (service, path, opts) => request(service, path, { ...opts, method: "GET" }),
    post: (service, path, body, opts) => request(service, path, { ...opts, method: "POST", body }),
    patch: (service, path, body, opts) => request(service, path, { ...opts, method: "PATCH", body }),
    put: (service, path, body, opts) => request(service, path, { ...opts, method: "PUT", body }),
    del: (service, path, opts) => request(service, path, { ...opts, method: "DELETE" }),
    upload: (service, path, formData, opts) =>
      request(service, path, { ...opts, method: "PUT", form: formData }),
    download,
    blob,
  };
})();

window.api = api;
window.ApiError = ApiError;
