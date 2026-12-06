import { DurableObject } from "cloudflare:workers";
import { WEB_CONSOLE_HTML } from "./web_console_html.js";

export class RelayRoom extends DurableObject {
  constructor(ctx, env) {
    super(ctx, env);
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

    // Close any stale socket for the same peerId
    for (const existing of this.ctx.getWebSockets(peerId)) {
      try {
        existing.close(1000, "Replaced by new connection");
      } catch (_) {}
    }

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
      const token = String(env?.payload?.token ?? "");
      if (env?.msg_type !== "auth" || String(env?.sender_id ?? "").toLowerCase() !== peerId || !token) {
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
    if (url.pathname.startsWith("/ws/")) {
      const id = env.RELAY_ROOM.idFromName("global");
      const stub = env.RELAY_ROOM.get(id);
      return stub.fetch(request);
    }
    return new Response("Not Found", { status: 404 });
  },
};
