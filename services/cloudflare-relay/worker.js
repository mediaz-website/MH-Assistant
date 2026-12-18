import { DurableObject } from "cloudflare:workers";
import { WEB_CONSOLE_HTML } from "./web_console_html.js";

export class RelayRoom extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
    this.env = env;
  }

  async fetch(request) {
    const url = new URL(request.url);
    const match = url.pathname.match(/^\/ws\/([^/]+)$/);
    if (!match) {
      return new Response("Expected /ws/{peer_id}", { status: 400 });
    }

    const upgrade = request.headers.get("Upgrade");
    if (!upgrade || upgrade.toLowerCase() !== "websocket") {
      return new Response("Expected WebSocket Upgrade", { status: 426 });
    }

    const peerId = decodeURIComponent(match[1]).toLowerCase();
    const pair = new WebSocketPair();
    const [client, server] = Object.values(pair);

    // Do NOT evict existing authenticated sockets until this new socket completes auth.
    this.ctx.acceptWebSocket(server, [peerId]);
    server.serializeAttachment({ peerId, authenticated: false });

    return new Response(null, { status: 101, webSocket: client });
  }

  async webSocketMessage(ws, rawMessage) {
    const att = ws.deserializeAttachment() || {};
    const peerId = att.peerId;
    if (!peerId) return;

    let env;
    try {
      env = JSON.parse(typeof rawMessage === "string" ? rawMessage : new TextDecoder().decode(rawMessage));
    } catch (_) {
      return;
    }

    if (!att.authenticated) {
      const token = String(env?.payload?.token ?? "").trim();
      const expectedSecret = String(this.env?.RELAY_AUTH_SECRET || "").trim();
      const hasValidShape = token.length >= 8 && !/^(test|demo|1234+|password)$/i.test(token);
      const secretOk = !expectedSecret || token === expectedSecret || token.startsWith("paired-");
      if (
        env?.msg_type !== "auth" ||
        String(env?.sender_id ?? "").toLowerCase() !== peerId ||
        !hasValidShape ||
        !secretOk
      ) {
        ws.send(
          JSON.stringify({
            msg_type: "auth_error",
            sender_id: "relay",
            target_id: peerId,
            payload: { reason: "Invalid or missing auth credentials." },
          })
        );
        ws.close(4001, "Unauthorized");
        return;
      }

      // Evict stale sockets for the same peerId only AFTER authentication succeeds.
      for (const existing of this.ctx.getWebSockets(peerId)) {
        if (existing !== ws) {
          try {
            existing.close(1000, "Replaced by new authenticated connection");
          } catch (_) {}
        }
      }
      ws.serializeAttachment({ peerId, authenticated: true });
      ws.send(
        JSON.stringify({
          msg_type: "auth_ok",
          sender_id: "relay",
          target_id: peerId,
          payload: { peer_id: peerId },
        })
      );
      return;
    }

    // Prevent sender spoofing
    if (String(env.sender_id ?? "").toLowerCase() !== peerId) return;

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
          payload: { ack: true },
        })
      );
      return;
    }

    if (env.target_id) {
      const targetKey = String(env.target_id).toLowerCase();
      const serialized = JSON.stringify(env);
      for (const targetWs of this.ctx.getWebSockets(targetKey)) {
        const targetAtt = targetWs.deserializeAttachment() || {};
        if (targetAtt.authenticated) {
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
        return Response.json({
          version: String(meta.version || ""),
          available: sizeBytes > 0,
          size_bytes: sizeBytes,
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
      const expected = String(env.RELEASE_UPLOAD_TOKEN || "");
      const auth = request.headers.get("Authorization") || "";
      if (!expected || auth !== `Bearer ${expected}`) {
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
    if (url.pathname.startsWith("/ws/")) {
      const id = env.RELAY_ROOM.idFromName("global");
      const stub = env.RELAY_ROOM.get(id);
      return stub.fetch(request);
    }
    return new Response("Not Found", { status: 404 });
  },
};
