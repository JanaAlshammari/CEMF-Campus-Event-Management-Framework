// Base URLs of the six CEMF services. Change these if you run services on other ports.
// 127.0.0.1 (not "localhost") avoids a ~2 s IPv6 fallback delay on Windows.
// The browser only ever talks to these REST APIs, never to PostgreSQL.
window.CEMF_CONFIG = Object.freeze({
  services: {
    club: "http://127.0.0.1:8001",
    event: "http://127.0.0.1:8002",
    registration: "http://127.0.0.1:8003",
    attendance: "http://127.0.0.1:8004",
    feedback: "http://127.0.0.1:8005",
    resource: "http://127.0.0.1:8006",
  },
  apiPrefix: "/api/v1",
  requestTimeoutMs: 8000,
});
