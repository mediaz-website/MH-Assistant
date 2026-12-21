import { DurableObject } from "cloudflare:workers";
import { WEB_CONSOLE_HTML } from "./web_console_html.js";

const SAFE_ID_RE = /^[a-z0-9][a-z0-9._:-]{0,63}$/;

function toBase64Url(bytes) {
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function fromBase64Url(str) {
  const padded = str.replace(/-/g, "+").replace(/_/g, "/") + "===".slice((str.length + 3) % 4);
  const bin = atob(padded);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function timingSafeEqual(a, b) {
  if (typeof a !== "string" || typeof b !== "string" || a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function signDeviceToken(claims, secret) {
  const payloadB64 = toBase64Url(new TextEncoder().encode(JSON.stringify(claims)));
  const key = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(payloadB64));
  const sigB64 = toBase64Url(new Uint8Array(mac));
  return `${payloadB64}.${sigB64}`;
}

async function verifyDeviceToken(token, secret, expectedPeerId, expectedTenantId, nowSec) {
  if (!secret || typeof secret !== "string" || secret.length < 16) {
    return { ok: false, reason: "Relay authentication secret is not configured." };
  }
  if (!token || typeof token !== "string") {
    return { ok: false, reason: "Missing authentication token." };
  }
  // Explicitly reject legacy unsigned prefix tokens
  if (token.startsWith("paired-")) {
    return { ok: false, reason: "Legacy unsigned paired-* tokens are rejected." };
  }
  const parts = token.split(".");
  if (parts.length !== 2) {
    return { ok: false, reason: "Invalid token format." };
  }
  const [payloadB64, sigB64] = parts;
  let sigValid = false;
  try {
    const key = await crypto.subtle.importKey(
      "raw",
      new TextEncoder().encode(secret),
      { name: "HMAC", hash: "SHA-256" },
      false,
      ["sign"]
    );
    const mac = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(payloadB64));
    const expectedSig = toBase64Url(new Uint8Array(mac));
    sigValid = timingSafeEqual(sigB64, expectedSig);
  } catch (_) {
    return { ok: false, reason: "Token signature verification failed." };
  }
  if (!sigValid) {
    return { ok: false, reason: "Invalid token signature." };
  }
  let claims;
  try {
    claims = JSON.parse(new TextDecoder().decode(fromBase64Url(payloadB64)));
  } catch (_) {
    return { ok: false, reason: "Malformed token payload." };
  }
  const sub = String(claims?.sub ?? "").toLowerCase();
  const tenantId = String(claims?.tenant_id ?? "").toLowerCase();
  const exp = Number(claims?.exp ?? 0);
  const jti = String(claims?.jti ?? "").trim();

  if (!SAFE_ID_RE.test(sub) || !SAFE_ID_RE.test(tenantId)) {
    return { ok: false, reason: "Invalid identity claims." };
  }
  if (sub !== expectedPeerId) {
    return { ok: false, reason: "Token subject does not match peer identity." };
  }
  if (tenantId !== expectedTenantId) {
    return { ok: false, reason: "Cross-tenant access denied." };
  }
  if (!Number.isFinite(exp) || exp <= nowSec) {
    return { ok: false, reason: "Token expired." };
  }
  if (!jti) {
    return { ok: false, reason: "Missing token jti." };
  }
  return { ok: true, claims: { sub, tenant_id: tenantId, exp, jti } };
}

export class RelayRoom extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.env = env;
  }

  async isRevoked(jti) {
    if (!jti) return true;
    const stored = await this.ctx.storage.get(`revoked:${jti}`);
    if (stored) return true;
    if (this.env?.REVOKED_JTIS && typeof this.env.REVOKED_JTIS.get === "function") {
      const kvVal = await this.env.REVOKED_JTIS.get(`revoked:${jti}`);
      if (kvVal) return true;
    }
    return false;
  }

  async fetch(request) {
    const url = new URL(request.url);
    if (url.pathname === "/internal/revoke" && request.method === "POST") {
      const expected = String(this.env?.RELEASE_UPLOAD_TOKEN || "").trim();
      const auth = request.headers.get("Authorization") || "";
      if (!expected || !timingSafeEqual(auth, `Bearer ${expected}`)) {
        return new Response("Unauthorized", { status: 401 });
      }
      const body = await request.json().catch(() => ({}));
      const jti = String(body?.jti ?? "").trim();
      if (!jti) return new Response("Missing jti", { status: 400 });
      await this.ctx.storage.put(`revoked:${jti}`, Date.now());
      return Response.json({ ok: true, revoked: jti });
    }

    if (url.pathname === "/internal/pairing/register" && request.method === "POST") {
      const body = await request.json().catch(() => ({}));
      const code = String(body?.pairing_code ?? "").trim().toUpperCase();
      const hostId = String(body?.host_id ?? "").trim().toLowerCase();
      const hostName = String(body?.host_name ?? hostId).trim();
      const tenantId = String(body?.tenant_id ?? "default").trim().toLowerCase();
      if (!code || !SAFE_ID_RE.test(hostId) || !SAFE_ID_RE.test(tenantId)) {
        return Response.json({ ok: false, detail: "Invalid pairing_code or host_id." }, { status: 400 });
      }
      await this.ctx.storage.put(`paircode:${code}`, {
        host_id: hostId,
        host_name: hostName,
        tenant_id: tenantId,
        updated_at: Date.now(),
      });
      return Response.json({ ok: true, pairing_code: code, host_id: hostId, host_name: hostName, tenant_id: tenantId });
    }

    if (url.pathname === "/internal/pairing/request" && request.method === "POST") {
      const secret = String(this.env?.RELAY_AUTH_SECRET || "").trim();
      if (secret.length < 16) {
        return Response.json({ ok: false, detail: "Relay authentication not configured" }, { status: 503 });
      }
      const body = await request.json().catch(() => ({}));
      const code = String(body?.pairing_code ?? "").trim().toUpperCase();
      const deviceId = String(body?.device_id ?? "").trim().toLowerCase();
      const deviceName = String(body?.device_name ?? deviceId).trim();
      if (!code || !SAFE_ID_RE.test(deviceId)) {
        return Response.json({ ok: false, detail: "pairing_code and valid device_id are required." }, { status: 400 });
      }
      const record = await this.ctx.storage.get(`paircode:${code}`);
      if (!record || !record.host_id) {
        return Response.json({ ok: false, detail: "Invalid or offline pairing code." }, { status: 401 });
      }
      const tenantId = String(record.tenant_id || "default").toLowerCase();
      const nowSec = Math.floor(Date.now() / 1000);
      const jti = crypto.randomUUID();
      const token = await signDeviceToken(
        { sub: deviceId, tenant_id: tenantId, exp: nowSec + 365 * 24 * 3600, jti, dev_name: deviceName },
        secret
      );
      return Response.json({
        ok: true,
        status: "approved",
        host_id: record.host_id,
        host_name: record.host_name || record.host_id,
        tenant_id: tenantId,
        relay_url: `wss://${url.host}/ws/${tenantId}`,
        device_id: deviceId,
        token,
      });
    }

    if (url.pathname === "/internal/pairing/verify" && request.method === "POST") {
      const secret = String(this.env?.RELAY_AUTH_SECRET || "").trim();
      if (secret.length < 16) {
        return Response.json({ ok: false, detail: "Relay authentication not configured" }, { status: 503 });
      }
      const body = await request.json().catch(() => ({}));
      const deviceId = String(body?.device_id ?? "").trim().toLowerCase();
      const token = String(body?.token ?? "").trim();
      const tenantId = String(body?.tenant_id ?? "default").trim().toLowerCase();
      const check = await verifyDeviceToken(token, secret, deviceId, tenantId, Math.floor(Date.now() / 1000));
      if (!check.ok || (await this.isRevoked(check.claims.jti))) {
        return Response.json({ ok: false, detail: check.ok ? "Token revoked." : check.reason }, { status: 401 });
      }
      return Response.json({ ok: true, status: "authenticated", device_id: deviceId, tenant_id: tenantId });
    }

    // Tenant-scoped path: /ws/{tenant_id}/{peer_id}
    const tenantMatch = url.pathname.match(/^\/ws\/([^/]+)\/([^/]+)$/);
    if (!tenantMatch) {
      return new Response("Expected /ws/{tenant_id}/{peer_id}", { status: 400 });
    }
    const tenantId = decodeURIComponent(tenantMatch[1]).toLowerCase();
    const peerId = decodeURIComponent(tenantMatch[2]).toLowerCase();
    if (!SAFE_ID_RE.test(tenantId) || !SAFE_ID_RE.test(peerId)) {
      return new Response("Invalid tenant_id or peer_id", { status: 400 });
    }

    const upgrade = request.headers.get("Upgrade");
    if (!upgrade || upgrade.toLowerCase() !== "websocket") {
      return new Response("Expected WebSocket Upgrade", { status: 426 });
    }

    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);

    // Tag socket by tenant-scoped key so rooms cannot cross tenants
    this.ctx.acceptWebSocket(server, [`${tenantId}:${peerId}`]);
    server.serializeAttachment({ tenantId, peerId, authenticated: false });

    return new Response(null, { status: 101, webSocket: client });
  }

  async webSocketMessage(ws, rawMessage) {
    const att = ws.deserializeAttachment() || {};
    const { tenantId, peerId } = att;
    if (!tenantId || !peerId) return;

    let env;
    try {
      env = JSON.parse(typeof rawMessage === "string" ? rawMessage : new TextDecoder().decode(rawMessage));
    } catch (_) {
      return;
    }

    if (!att.authenticated) {
      const token = String(env?.payload?.token ?? "").trim();
      const expectedSecret = String(this.env?.RELAY_AUTH_SECRET || "").trim();
      const nowSec = Math.floor(Date.now() / 1000);
      if (env?.msg_type !== "auth" || String(env?.sender_id ?? "").toLowerCase() !== peerId) {
        ws.send(JSON.stringify({ msg_type: "auth_error", sender_id: "relay", target_id: peerId, payload: { reason: "Invalid auth envelope." } }));
        ws.close(4001, "Unauthorized");
        return;
      }
      const check = await verifyDeviceToken(token, expectedSecret, peerId, tenantId, nowSec);
      if (!check.ok || (await this.isRevoked(check.claims.jti))) {
        ws.send(
          JSON.stringify({
            msg_type: "auth_error",
            sender_id: "relay",
            target_id: peerId,
            payload: { reason: check.ok ? "Token revoked." : check.reason },
          })
        );
        ws.close(4001, "Unauthorized");
        return;
      }

      const tag = `${tenantId}:${peerId}`;
      for (const existing of this.ctx.getWebSockets(tag)) {
        if (existing !== ws) {
          try {
            existing.close(1000, "Replaced by new authenticated connection");
          } catch (_) {}
        }
      }
      ws.serializeAttachment({ tenantId, peerId, jti: check.claims.jti, authenticated: true });
      ws.send(
        JSON.stringify({
          msg_type: "auth_ok",
          sender_id: "relay",
          target_id: peerId,
          payload: { peer_id: peerId, tenant_id: tenantId },
        })
      );
      return;
    }

    // Prevent sender spoofing and cross-tenant envelope injection
    if (String(env.sender_id ?? "").toLowerCase() !== peerId) return;
    if (env.tenant_id && String(env.tenant_id).toLowerCase() !== tenantId) return;

    if (env.msg_type === "disconnect") {
      ws.close(1000, "Client disconnected");
      return;
    }

    if (env.msg_type === "heartbeat") {
      ws.send(
        JSON.stringify({
          msg_type: "heartbeat",
          sender_id: "relay",
          target_id: peerId,
          payload: { ack: true, tenant_id: tenantId },
        })
      );
      return;
    }

    if (env.target_id) {
      const targetKey = String(env.target_id).toLowerCase();
      if (!SAFE_ID_RE.test(targetKey)) return;
      const serialized = JSON.stringify({ ...env, tenant_id: tenantId });
      for (const targetWs of this.ctx.getWebSockets(`${tenantId}:${targetKey}`)) {
        const targetAtt = targetWs.deserializeAttachment() || {};
        if (targetAtt.authenticated && targetAtt.tenantId === tenantId) {
          try {
            targetWs.send(serialized);
          } catch (_) {}
        }
      }
    }
  }

  async webSocketClose(ws, code, reason) {
    try {
      ws.close(code, reason);
    } catch (_) {}
  }
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    if (url.pathname === "/" || url.pathname === "/web") {
      return new Response(WEB_CONSOLE_HTML, {
        status: 200,
        headers: { "content-type": "text/html; charset=utf-8" },
      });
    }
    if (url.pathname === "/health") {
      return Response.json({
        status: "ok",
        service: "mh-relay-cloudflare",
        auth_configured: Boolean(String(env.RELAY_AUTH_SECRET || "").trim().length >= 16),
        tenant_isolation: true,
      });
    }
    if (url.pathname === "/api/app-version" || url.pathname === "/api/desktop-version") {
      try {
        const metaObj = env.RELEASES_BUCKET ? await env.RELEASES_BUCKET.get("latest.json") : null;
        if (!metaObj) {
          return Response.json({ version: "", available: false, size_bytes: 0 });
        }
        const meta = await metaObj.json();
        const isApk = url.pathname === "/api/app-version";
        const sizeBytes = isApk ? Number(meta.apk_size || 0) : Number(meta.exe_size || 0);
        const sha256 = isApk ? String(meta.apk_sha256 || "") : String(meta.exe_sha256 || "");
        const signature = isApk ? String(meta.apk_signature || "") : String(meta.exe_signature || "");
        return Response.json({
          version: String(meta.version || ""),
          available: sizeBytes > 0 && Boolean(sha256) && Boolean(signature),
          size_bytes: sizeBytes,
          sha256,
          signature,
          signed: Boolean(signature),
          apk_url: `${url.origin}/api/app-update.apk`,
          exe_url: `${url.origin}/api/desktop-update.exe`,
          notes: String(meta.notes || ""),
        });
      } catch (e) {
        return Response.json({ version: "", available: false, error: String(e) }, { status: 500 });
      }
    }
    if (url.pathname === "/api/app-update.apk" || url.pathname === "/api/desktop-update.exe") {
      const key = url.pathname === "/api/app-update.apk" ? "app-release.apk" : "MH-Assistant-Setup.exe";
      const obj = env.RELEASES_BUCKET ? await env.RELEASES_BUCKET.get(key) : null;
      if (!obj) {
        return new Response("Release artifact not uploaded yet.", { status: 404 });
      }
      const headers = new Headers();
      obj.writeHttpMetadata(headers);
      headers.set("etag", obj.httpEtag);
      headers.set("content-disposition", `attachment; filename="${key}"`);
      return new Response(obj.body, { headers });
    }
    if (url.pathname.startsWith("/api/admin/release")) {
      const expected = String(env.RELEASE_UPLOAD_TOKEN || "").trim();
      const auth = request.headers.get("Authorization") || "";
      if (!expected || !timingSafeEqual(auth, `Bearer ${expected}`)) {
        return new Response("Unauthorized", { status: 401 });
      }
      if (!env.RELEASES_BUCKET) {
        return new Response("R2 bucket not bound", { status: 500 });
      }
      const allowedKeys = new Set(["latest.json", "app-release.apk", "MH-Assistant-Setup.exe"]);
      if (request.method === "PUT" && url.pathname.startsWith("/api/admin/release/")) {
        const key = decodeURIComponent(url.pathname.slice("/api/admin/release/".length));
        if (!allowedKeys.has(key)) return new Response("Invalid key", { status: 400 });
        await env.RELEASES_BUCKET.put(key, request.body);
        return Response.json({ ok: true, key });
      }
      if (request.method === "POST" && url.pathname.startsWith("/api/admin/release-multipart/create/")) {
        const key = decodeURIComponent(url.pathname.slice("/api/admin/release-multipart/create/".length));
        if (!allowedKeys.has(key)) return new Response("Invalid key", { status: 400 });
        const mp = await env.RELEASES_BUCKET.createMultipartUpload(key);
        return Response.json({ ok: true, key, uploadId: mp.uploadId });
      }
      if (request.method === "PUT" && url.pathname.startsWith("/api/admin/release-multipart/part/")) {
        const key = decodeURIComponent(url.pathname.slice("/api/admin/release-multipart/part/".length));
        const uploadId = url.searchParams.get("uploadId") || "";
        const partNumber = Number(url.searchParams.get("partNumber") || 0);
        if (!allowedKeys.has(key) || !uploadId || partNumber < 1) {
          return new Response("Invalid multipart parameters", { status: 400 });
        }
        const mp = env.RELEASES_BUCKET.resumeMultipartUpload(key, uploadId);
        const uploaded = await mp.uploadPart(partNumber, request.body);
        return Response.json({ ok: true, partNumber: uploaded.partNumber, etag: uploaded.etag });
      }
      if (request.method === "POST" && url.pathname.startsWith("/api/admin/release-multipart/complete/")) {
        const key = decodeURIComponent(url.pathname.slice("/api/admin/release-multipart/complete/".length));
        const uploadId = url.searchParams.get("uploadId") || "";
        if (!allowedKeys.has(key) || !uploadId) {
          return new Response("Invalid multipart parameters", { status: 400 });
        }
        const body = await request.json();
        const mp = env.RELEASES_BUCKET.resumeMultipartUpload(key, uploadId);
        const obj = await mp.complete(body.parts || []);
        return Response.json({ ok: true, key, size: obj.size, etag: obj.httpEtag });
      }
      return new Response("Method Not Allowed", { status: 405 });
    }
    if (
      request.method === "POST" &&
      (url.pathname === "/api/pairing/register" ||
        url.pathname === "/api/pairing/request" ||
        url.pathname === "/api/pairing/verify")
    ) {
      if (!String(env.RELAY_AUTH_SECRET || "").trim() || String(env.RELAY_AUTH_SECRET).trim().length < 16) {
        return new Response("Relay authentication not configured", { status: 503 });
      }
      const cloned = await request.clone().json().catch(() => ({}));
      const tenantId = String(cloned?.tenant_id || "default").trim().toLowerCase();
      if (!SAFE_ID_RE.test(tenantId)) {
        return Response.json({ ok: false, detail: "Invalid tenant_id" }, { status: 400 });
      }
      const id = env.RELAY_ROOM.idFromName(`tenant:${tenantId}`);
      const stub = env.RELAY_ROOM.get(id);
      const internalPath = url.pathname.replace("/api/pairing/", "/internal/pairing/");
      return stub.fetch(new Request(`${url.origin}${internalPath}`, request));
    }
    if (url.pathname.startsWith("/ws/")) {
      // Fail closed if relay secret is unset
      if (!String(env.RELAY_AUTH_SECRET || "").trim() || String(env.RELAY_AUTH_SECRET).trim().length < 16) {
        return new Response("Relay authentication not configured", { status: 503 });
      }
      const match = url.pathname.match(/^\/ws\/([^/]+)\/([^/]+)$/);
      if (!match) {
        return new Response("Tenant-scoped WebSocket path required: /ws/{tenant_id}/{peer_id}", { status: 400 });
      }
      const tenantId = decodeURIComponent(match[1]).toLowerCase();
      if (!SAFE_ID_RE.test(tenantId)) {
        return new Response("Invalid tenant_id", { status: 400 });
      }
      const id = env.RELAY_ROOM.idFromName(`tenant:${tenantId}`);
      const stub = env.RELAY_ROOM.get(id);
      return stub.fetch(request);
    }
    return new Response("Not Found", { status: 404 });
  },
};

export { verifyDeviceToken };
