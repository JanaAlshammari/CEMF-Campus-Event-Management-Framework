// Small fetch wrapper used by every page.
// - adds the JWT ("Authorization: Bearer <token>") when the user is logged in
// - turns error responses into ApiError with the server's "detail" message
// - logs the user out automatically when the token is rejected (401)

class ApiError extends Error {
  constructor(status, message, errors = []) {
    super(message);
    this.status = status;
    this.errors = errors;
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
      throw new ApiError(response.status, message, data?.errors ?? []);
    }
    return data;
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
  };
})();

window.api = api;
window.ApiError = ApiError;
