// @vitest-environment node
import { EventEmitter } from "node:events";
import http from "node:http";
import { describe, expect, it, vi } from "vitest";
import {
  buildUpstreamHeaders,
  createDataStackProxyMiddleware,
  evaluateProxyRoute,
  isAllowedHostHeader,
  isAllowedOriginHeader,
  isValidServerApiKey,
  validateBackendUrl,
} from "../../server/proxy";

const VALID_SERVER_KEY = "test_server_only_api_key_at_least_32_characters_long_99";

function createMockReqRes(opts: {
  url: string;
  method: string;
  headers?: http.IncomingHttpHeaders;
}) {
  const req = new EventEmitter() as http.IncomingMessage;
  req.url = opts.url;
  req.method = opts.method;
  req.headers = opts.headers ?? { host: "127.0.0.1:5173" };
  req.resume = () => req;

  let responseBody = "";
  const headers = new Map<string, string | number>();
  const mockRes = {
    statusCode: 200,
    headersSent: false,
    setHeader(name: string, value: string | number) {
      headers.set(name.toLowerCase(), value);
    },
    end(chunk?: string | Buffer) {
      if (chunk) responseBody += chunk.toString();
      mockRes.headersSent = true;
    },
  };
  const res = mockRes as unknown as http.ServerResponse;

  return {
    req,
    res,
    getBody: () => responseBody,
    getHeader: (k: string) => headers.get(k.toLowerCase()),
  };
}

describe("DataStack secure local Vite proxy", () => {
  it("allows only approved endpoints and methods", () => {
    expect(evaluateProxyRoute("/health", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/ready", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/transactions?page=1&page_size=25", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute(`/api/v1/transactions/${"a".repeat(64)}`, "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/predict", "POST").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/explain", "POST").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/models/champion", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/models/metrics", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/drift", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/risk/policy", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/operations/summary", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/system/status", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/replay/status", "GET").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/replay/start", "POST").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/replay/pause", "POST").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/replay/resume", "POST").allowed).toBe(true);
    expect(evaluateProxyRoute("/api/v1/replay/stop", "POST").allowed).toBe(true);

    // Disallowed methods
    expect(evaluateProxyRoute("/api/v1/predict", "GET").status).toBe(405);
    expect(evaluateProxyRoute("/api/v1/replay/start", "GET").status).toBe(405);
    expect(evaluateProxyRoute("/api/v1/replay/status", "POST").status).toBe(405);
    expect(evaluateProxyRoute("/api/v1/transactions", "DELETE").status).toBe(405);
    expect(evaluateProxyRoute(`/api/v1/transactions/${"a".repeat(64)}`, "POST").status).toBe(405);

    // Disallowed paths, traversal, and query params
    expect(evaluateProxyRoute("/api/v1/admin/promote", "POST").status).toBe(403);
    expect(evaluateProxyRoute("/api/v1/transactions/not-a-sha", "GET").status).toBe(403);
    expect(evaluateProxyRoute("/api/v1/../health", "GET").status).toBe(403);
    expect(evaluateProxyRoute("/api/v1/%2e%2e/secret", "GET").status).toBe(403);
    expect(evaluateProxyRoute("/api/v1/transactions?page=1&sql=drop", "GET").status).toBe(403);
    expect(evaluateProxyRoute("/api/v1/models/champion?foo=bar", "GET").status).toBe(403);
  });

  it("restricts backend URL to loopback without credentials", () => {
    expect(validateBackendUrl("http://127.0.0.1:8000").hostname).toBe("127.0.0.1");
    expect(validateBackendUrl("http://localhost:8000").hostname).toBe("localhost");
    expect(() => validateBackendUrl("http://example.com:8000")).toThrow(/loopback/);
    expect(() => validateBackendUrl("http://user:pass@127.0.0.1:8000")).toThrow(/credentials/);
    expect(() => validateBackendUrl("ftp://127.0.0.1:8000")).toThrow(/http/);
  });

  it("validates Host and Origin headers strictly", () => {
    expect(isAllowedHostHeader("127.0.0.1:5173", 5173)).toBe(true);
    expect(isAllowedHostHeader("localhost:5173", 5173)).toBe(true);
    expect(isAllowedHostHeader("evil.example:5173", 5173)).toBe(false);
    expect(isAllowedOriginHeader("http://127.0.0.1:5173", 5173)).toBe(true);
    expect(isAllowedOriginHeader("https://evil.example", 5173)).toBe(false);
    expect(isAllowedOriginHeader(undefined, 5173)).toBe(true);
  });

  it("strips client-supplied secrets and injects server key only for protected endpoints", () => {
    const incoming: http.IncomingHttpHeaders = {
      "x-api-key": "client_spoofed_key",
      authorization: "Bearer client_token",
      cookie: "session=abc",
      "content-type": "application/json",
    };

    const protectedHeaders = buildUpstreamHeaders(incoming, VALID_SERVER_KEY, true, 12);
    expect(protectedHeaders["X-API-Key"]).toBe(VALID_SERVER_KEY);
    expect(protectedHeaders["Authorization"]).toBeUndefined();
    expect(protectedHeaders["Cookie"]).toBeUndefined();
    expect(protectedHeaders["Content-Length"]).toBe("12");

    const publicHeaders = buildUpstreamHeaders(incoming, VALID_SERVER_KEY, false);
    expect(publicHeaders["X-API-Key"]).toBeUndefined();
    expect(publicHeaders["Authorization"]).toBeUndefined();
    expect(publicHeaders["Cookie"]).toBeUndefined();
  });

  it("fails closed with 503 when server-side key is missing or weak without leaking secrets", async () => {
    expect(isValidServerApiKey(undefined)).toBe(false);
    expect(isValidServerApiKey("short")).toBe(false);
    expect(isValidServerApiKey("replace_with_same_32_plus_char_api_key_as_backend")).toBe(false);
    expect(isValidServerApiKey(VALID_SERVER_KEY)).toBe(true);

    const mw = createDataStackProxyMiddleware({
      backendUrl: "http://127.0.0.1:8000",
      apiKey: "too_short_secret",
      frontendHost: "127.0.0.1",
      frontendPort: 5173,
    });

    const { req, res, getBody } = createMockReqRes({
      url: "/api/v1/models/champion",
      method: "GET",
    });
    const next = vi.fn();
    await mw(req, res, next);
    expect(next).not.toHaveBeenCalled();
    expect(res.statusCode).toBe(503);
    expect(getBody()).toContain("PROXY_AUTH_UNCONFIGURED");
    expect(getBody()).not.toContain("too_short_secret");
  });

  it("blocks disallowed Host, Origin, and arbitrary paths before contacting upstream", async () => {
    const mw = createDataStackProxyMiddleware({
      backendUrl: "http://127.0.0.1:8000",
      apiKey: VALID_SERVER_KEY,
      frontendHost: "127.0.0.1",
      frontendPort: 5173,
    });

    const badHost = createMockReqRes({
      url: "/api/v1/models/champion",
      method: "GET",
      headers: { host: "attacker.example" },
    });
    await mw(badHost.req, badHost.res, vi.fn());
    expect(badHost.res.statusCode).toBe(403);
    expect(badHost.getBody()).not.toContain(VALID_SERVER_KEY);

    const badOrigin = createMockReqRes({
      url: "/api/v1/models/champion",
      method: "GET",
      headers: { host: "127.0.0.1:5173", origin: "https://attacker.example" },
    });
    await mw(badOrigin.req, badOrigin.res, vi.fn());
    expect(badOrigin.res.statusCode).toBe(403);

    const badPath = createMockReqRes({
      url: "/api/v1/admin/retrain",
      method: "POST",
      headers: { host: "127.0.0.1:5173" },
    });
    await mw(badPath.req, badPath.res, vi.fn());
    expect(badPath.res.statusCode).toBe(403);
  });
});
