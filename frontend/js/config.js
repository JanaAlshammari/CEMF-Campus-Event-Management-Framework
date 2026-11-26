// Base URLs of the six CEMF services. Change these if you run services on other ports.
// The browser only ever talks to these REST APIs, never to PostgreSQL.
window.CEMF_CONFIG = Object.freeze({
  services: {
    club: "http://localhost:8001",
    event: "http://localhost:8002",
    registration: "http://localhost:8003",
    attendance: "http://localhost:8004",
    feedback: "http://localhost:8005",
    resource: "http://localhost:8006",
  },
  apiPrefix: "/api/v1",
  requestTimeoutMs: 8000,
});
