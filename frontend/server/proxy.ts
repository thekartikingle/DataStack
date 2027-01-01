import http from "node:http";
import https from "node:https";
import type { IncomingMessage, ServerResponse } from "node:http";

export const DEFAULT_BACKEND_URL = "http://127.0.0.1:8000";
export const DEFAULT_FRONTEND_HOST = "127.0.0.1";
export const DEFAULT_FRONTEND_PORT = 5173;
export const MIN_API_KEY_LENGTH = 32;
export const MAX_PROXY_BODY_BYTES = 65536;

export interface ProxyConfig {
  backendUrl: string;
  apiKey: string | undefined;
  frontendHost: string;
  frontendPort: number;
  maxBodyBytes?: number;
}

export interface RouteDecision {
  allowed: boolean;
  status: number;
  errorCode?: string;
  detail?: string;
  protected: boolean;
  upstreamPath?: string;
}

const LOOPBACK_HOSTS = new Set(["127.0.0.1", "localhost", "::1", "[::1]"]);
const TX_ITEM_RE = /^\/api\/v1\/transactions\/[0-9a-fA-F]{64}$/;
const ALLOWED_QUERY_KEYS_TX = new Set(["page", "page_size"]);

const EXACT_ROUTES: ReadonlyArray<{ path: string; method: string; protected: boolean }> = [
  { path: "/health", method: "GET", protected: false },
  { path: "/ready", method: "GET", protected: false },
  { path: "/api/v1/transactions", method: "GET", protected: true },
  { path: "/api/v1/predict", method: "POST", protected: true },
  { path: "/api/v1/explain", method: "POST", protected: true },
  { path: "/api/v1/models/champion", method: "GET", protected: true },
  { path: "/api/v1/models/metrics", method: "GET", protected: true },
  { path: "/api/v1/drift", method: "GET", protected: true },
  { path: "/api/v1/risk/policy", method: "GET", protected: true },
  { path: "/api/v1/operations/summary", method: "GET", protected: true },
  { path: "/api/v1/system/status", method: "GET", protected: true },
  { path: "/api/v1/replay/status", method: "GET", protected: true },
  { path: "/api/v1/replay/start", method: "POST", protected: true },
  { path: "/api/v1/replay/pause", method: "POST", protected: true },
  { path: "/api/v1/replay/resume", method: "POST", protected: true },
  { path: "/api/v1/replay/stop", method: "POST", protected: true },
];

export function isValidServerApiKey(key: unknown): key is string {
  if (typeof key !== "string" || key.length < MIN_API_KEY_LENGTH) {
    return false;
  }
  if (/\s/.test(key)) {
    return false;
  }
  if (key.startsWith("replace_with_")) {
    return false;
  }
  return true;
}

export function validateBackendUrl(rawUrl: string): URL {
  let parsed: URL;
  try {
    parsed = new URL(rawUrl);
  } catch {
    throw new Error("DATASTACK_BACKEND_URL must be a valid URL.");
  }
  if (parsed.protocol !== "http:" && parsed.protocol !== "https:") {
    throw new Error("DATASTACK_BACKEND_URL must use http:// or https://.");
  }
  if (!LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase())) {
    throw new Error("DATASTACK_BACKEND_URL must target a loopback host (127.0.0.1, localhost, or ::1).");
  }
  if (parsed.username || parsed.password) {
    throw new Error("DATASTACK_BACKEND_URL must not embed credentials.");
  }
  return parsed;
}

export function isManagedProxyPath(rawUrl: string): boolean {
  const pathname = rawUrl.split("?")[0] ?? "";
  return pathname === "/health" || pathname === "/ready" || pathname === "/api" || pathname.startsWith("/api/");
}

function hasUnsafePathSequence(pathname: string): boolean {
  if (!pathname.startsWith("/")) return true;
  if (pathname.includes("//") || pathname.includes("\\") || pathname.includes("..")) return true;
  const lower = pathname.toLowerCase();
  if (lower.includes("%2e") || lower.includes("%2f") || lower.includes("%5c") || lower.includes("%00")) {
    return true;
  }
  return false;
}

export function evaluateProxyRoute(rawUrl: string | undefined, rawMethod: string | undefined): RouteDecision {
  const method = (rawMethod ?? "").toUpperCase();
  if (!rawUrl || !rawUrl.startsWith("/") || rawUrl.includes("\r") || rawUrl.includes("\n")) {
    return { allowed: false, status: 400, errorCode: "INVALID_PATH", detail: "Malformed request path.", protected: false };
  }

  const qIndex = rawUrl.indexOf("?");
  const pathname = qIndex === -1 ? rawUrl : rawUrl.slice(0, qIndex);
  const rawQuery = qIndex === -1 ? "" : rawUrl.slice(qIndex + 1);

  if (hasUnsafePathSequence(pathname)) {
    return { allowed: false, status: 403, errorCode: "PATH_FORBIDDEN", detail: "Disallowed proxy path sequence.", protected: false };
  }

  const exactMatches = EXACT_ROUTES.filter((r) => r.path === pathname);
  if (exactMatches.length > 0) {
    const match = exactMatches.find((r) => r.method === method);
    if (!match) {
      return {
        allowed: false,
        status: 405,
        errorCode: "METHOD_NOT_ALLOWED",
        detail: "HTTP method not permitted for this endpoint.",
        protected: exactMatches[0]!.protected,
      };
    }

    let upstreamPath = pathname;
    if (pathname === "/api/v1/transactions" && rawQuery) {
      const params = new URLSearchParams(rawQuery);
      const filtered = new URLSearchParams();
      for (const [k, v] of params.entries()) {
        if (!ALLOWED_QUERY_KEYS_TX.has(k)) {
          return {
            allowed: false,
            status: 403,
            errorCode: "QUERY_PARAM_FORBIDDEN",
            detail: "Unexpected query parameter for transactions endpoint.",
            protected: true,
          };
        }
        filtered.append(k, v);
      }
      const qs = filtered.toString();
      if (qs) upstreamPath = `${pathname}?${qs}`;
    } else if (rawQuery) {
      return {
        allowed: false,
        status: 403,
        errorCode: "QUERY_PARAM_FORBIDDEN",
        detail: "Query parameters are not permitted for this endpoint.",
        protected: match.protected,
      };
    }

    return { allowed: true, status: 200, protected: match.protected, upstreamPath };
  }

  if (TX_ITEM_RE.test(pathname)) {
    if (method !== "GET") {
      return {
        allowed: false,
        status: 405,
        errorCode: "METHOD_NOT_ALLOWED",
        detail: "Only GET is permitted for transaction detail lookup.",
        protected: true,
      };
    }
    if (rawQuery) {
      return {
        allowed: false,
        status: 403,
        errorCode: "QUERY_PARAM_FORBIDDEN",
        detail: "Query parameters are not permitted for transaction detail lookup.",
        protected: true,
      };
    }
    return { allowed: true, status: 200, protected: true, upstreamPath: pathname };
  }

  return {
    allowed: false,
    status: 403,
    errorCode: "PATH_FORBIDDEN",
    detail: "Endpoint is not in the local proxy allowlist.",
    protected: false,
  };
}

export function isAllowedHostHeader(hostHeader: string | undefined, expectedPort: number): boolean {
  if (!hostHeader) return false;
  const trimmed = hostHeader.trim().toLowerCase();
  const allowedHosts = new Set([
    `127.0.0.1:${expectedPort}`,
    `localhost:${expectedPort}`,
    `[::1]:${expectedPort}`,
    "127.0.0.1",
    "localhost",
    "[::1]",
  ]);
  return allowedHosts.has(trimmed);
}

export function isAllowedOriginHeader(originHeader: string | undefined, expectedPort: number): boolean {
  if (!originHeader) return true; // Non-browser local health checks omit Origin.
  try {
    const parsed = new URL(originHeader);
    if (parsed.protocol !== "http:" && parsed.protocol !== "https:") return false;
    if (!LOOPBACK_HOSTS.has(parsed.hostname.toLowerCase())) return false;
    if (parsed.port && Number(parsed.port) !== expectedPort) return false;
    return true;
  } catch {
    return false;
  }
}

export function buildUpstreamHeaders(
  incomingHeaders: http.IncomingHttpHeaders,
  apiKey: string | undefined,
  isProtected: boolean,
  contentLength?: number,
): Record<string, string> {
  const out: Record<string, string> = {
    Accept: "application/json",
  };
  // Deliberately strip client-supplied X-API-Key, Authorization, and Cookie headers.
  const rawContentType = incomingHeaders["content-type"];
  if (typeof rawContentType === "string" && rawContentType.trim()) {
    out["Content-Type"] = rawContentType;
  }
  if (typeof contentLength === "number" && contentLength >= 0) {
    out["Content-Length"] = String(contentLength);
  }
  if (isProtected && isValidServerApiKey(apiKey)) {
    out["X-API-Key"] = apiKey;
  }
  return out;
}

function sendJson(res: ServerResponse, statusCode: number, detail: string, errorCode: string): void {
  const body = JSON.stringify({ detail, error_code: errorCode });
  res.statusCode = statusCode;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.setHeader("Content-Length", Buffer.byteLength(body));
  res.end(body);
}

function readBoundedBody(req: IncomingMessage, maxBytes: number): Promise<Buffer> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let total = 0;
    let settled = false;

    req.on("data", (chunk: Buffer | string) => {
      if (settled) return;
      const buf = Buffer.isBuffer(chunk) ? chunk : Buffer.from(chunk);
      total += buf.length;
      if (total > maxBytes) {
        settled = true;
        reject(new Error("BODY_TOO_LARGE"));
        req.resume();
        return;
      }
      chunks.push(buf);
    });
    req.on("end", () => {
      if (!settled) {
        settled = true;
        resolve(Buffer.concat(chunks));
      }
    });
    req.on("error", (err) => {
      if (!settled) {
        settled = true;
        reject(err);
      }
    });
  });
}

export function createDataStackProxyMiddleware(config: ProxyConfig) {
  const backendUrl = validateBackendUrl(config.backendUrl);
  const maxBodyBytes = config.maxBodyBytes ?? MAX_PROXY_BODY_BYTES;
  const transport = backendUrl.protocol === "https:" ? https : http;

  return async function datastackProxy(
    req: IncomingMessage,
    res: ServerResponse,
    next: () => void,
  ): Promise<void> {
    const rawUrl = req.url ?? "";
    if (!isManagedProxyPath(rawUrl)) {
      next();
      return;
    }

    const hostHeader = typeof req.headers.host === "string" ? req.headers.host : undefined;
    if (!isAllowedHostHeader(hostHeader, config.frontendPort)) {
      sendJson(res, 403, "Disallowed Host header for local proxy.", "HOST_FORBIDDEN");
      return;
    }

    const originHeader = typeof req.headers.origin === "string" ? req.headers.origin : undefined;
    if (!isAllowedOriginHeader(originHeader, config.frontendPort)) {
      sendJson(res, 403, "Disallowed Origin header for local proxy.", "ORIGIN_FORBIDDEN");
      return;
    }

    const decision = evaluateProxyRoute(rawUrl, req.method);
    if (!decision.allowed || !decision.upstreamPath) {
      sendJson(res, decision.status, decision.detail ?? "Forbidden.", decision.errorCode ?? "FORBIDDEN");
      return;
    }

    if (decision.protected && !isValidServerApiKey(config.apiKey)) {
      sendJson(
        res,
        503,
        "Local frontend proxy is not configured with a valid server-side DATASTACK_API_KEY.",
        "PROXY_AUTH_UNCONFIGURED",
      );
      return;
    }

    let bodyBuffer: Buffer | undefined;
    if (req.method === "POST") {
      try {
        bodyBuffer = await readBoundedBody(req, maxBodyBytes);
      } catch (err) {
        if (err instanceof Error && err.message === "BODY_TOO_LARGE") {
          sendJson(res, 413, "Request body exceeds maximum allowed size.", "PAYLOAD_TOO_LARGE");
          return;
        }
        sendJson(res, 400, "Failed to read request body.", "BAD_REQUEST");
        return;
      }
    }

    const upstreamHeaders = buildUpstreamHeaders(
      req.headers,
      config.apiKey,
      decision.protected,
      bodyBuffer?.length,
    );

    const upstreamReq = transport.request(
      {
        protocol: backendUrl.protocol,
        hostname: backendUrl.hostname,
        port: backendUrl.port || (backendUrl.protocol === "https:" ? 443 : 80),
        path: decision.upstreamPath,
        method: req.method,
        headers: upstreamHeaders,
        timeout: 15000,
      },
      (upstreamRes) => {
        res.statusCode = upstreamRes.statusCode ?? 502;
        const ct = upstreamRes.headers["content-type"];
        res.setHeader("Content-Type", typeof ct === "string" ? ct : "application/json; charset=utf-8");
        res.setHeader("Cache-Control", "no-store");
        res.setHeader("X-Content-Type-Options", "nosniff");
        // Never leak upstream X-API-Key or Set-Cookie headers back to browser.
        upstreamRes.pipe(res);
      },
    );

    upstreamReq.on("timeout", () => {
      upstreamReq.destroy();
      if (!res.headersSent) {
        sendJson(res, 504, "Local backend request timed out.", "BACKEND_TIMEOUT");
      }
    });

    upstreamReq.on("error", () => {
      if (!res.headersSent) {
        sendJson(res, 503, "Local DataStack backend is unreachable.", "BACKEND_UNAVAILABLE");
      }
    });

    if (bodyBuffer && bodyBuffer.length > 0) {
      upstreamReq.write(bodyBuffer);
    }
    upstreamReq.end();
  };
}
