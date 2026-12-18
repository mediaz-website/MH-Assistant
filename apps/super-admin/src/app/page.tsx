"use client";

import React, { useCallback, useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || "http://127.0.0.1:8800";

const NAV_ITEMS = [
  { id: "overview", label: "Overview" },
  { id: "agents", label: "Agents" },
  { id: "training", label: "Training Studio" },
  { id: "manager", label: "AI Manager" },
  { id: "rag", label: "RAG Knowledge" },
  { id: "skills", label: "Skills & Tools" },
  { id: "workflows", label: "Workflows" },
  { id: "features", label: "Features" },
  { id: "models", label: "Models & APIs" },
  { id: "customers", label: "Customers" },
  { id: "releases", label: "Releases & OTA" },
  { id: "security", label: "Security & Audit" },
] as const;

type NavId = (typeof NAV_ITEMS)[number]["id"];

export default function SuperAdminApp() {
  const [token, setToken] = useState<string>("");
  const [email, setEmail] = useState<string>("");
  const [password, setPassword] = useState<string>("");
  const [totp, setTotp] = useState<string>("");
  const [active, setActive] = useState<NavId>("overview");
  const [statusMsg, setStatusMsg] = useState<string>("");
  const [errorMsg, setErrorMsg] = useState<string>("");

  const [overview, setOverview] = useState<Record<string, any> | null>(null);
  const [agents, setAgents] = useState<any[]>([]);
  const [tenants, setTenants] = useState<any[]>([]);
  const [kbs, setKbs] = useState<any[]>([]);
  const [features, setFeatures] = useState<any[]>([]);
  const [providers, setProviders] = useState<any[]>([]);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [newAgentId, setNewAgentId] = useState("");
  const [newAgentName, setNewAgentName] = useState("");
  const [newTenantName, setNewTenantName] = useState("");
  const [newKbName, setNewKbName] = useState("");
  const [ragQuery, setRagQuery] = useState("");
  const [ragResults, setRagResults] = useState<any[]>([]);

  const api = useCallback(
    async (path: string, init?: RequestInit) => {
      const res = await fetch(`${API_BASE}${path}`, {
        ...init,
        headers: {
          "Content-Type": "application/json",
          ...(token ? { Authorization: `Bearer ${token}` } : {}),
          ...(init?.headers || {}),
        },
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({ detail: res.statusText }));
        throw new Error(body.detail || `HTTP ${res.status}`);
      }
      return res.json();
    },
    [token]
  );

  const loadSection = useCallback(
    async (sec: NavId) => {
      if (!token) return;
      setErrorMsg("");
      try {
        if (sec === "overview") setOverview(await api("/api/admin/overview"));
        if (sec === "agents" || sec === "training") setAgents((await api("/api/admin/agents")).agents || []);
        if (sec === "customers") setTenants((await api("/api/admin/tenants")).tenants || []);
        if (sec === "rag") setKbs((await api("/api/admin/rag/kbs")).knowledge_bases || []);
        if (sec === "features") setFeatures((await api("/api/admin/features")).features || []);
        if (sec === "models") setProviders((await api("/api/admin/models")).providers || []);
        if (sec === "security") setAuditLogs((await api("/api/admin/audit-logs")).logs || []);
      } catch (e: any) {
        setErrorMsg(String(e.message || e));
      }
    },
    [api, token]
  );

  useEffect(() => {
    if (token) void loadSection(active);
  }, [active, token, loadSection]);

  async function handleLogin(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg("");
    try {
      const data = await fetch(`${API_BASE}/api/admin/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, totp_code: totp }),
      }).then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Login failed");
        return r.json();
      });
      setToken(data.access_token);
      setStatusMsg(`Signed in as ${data.email} (${data.role_id})`);
    } catch (err: any) {
      setErrorMsg(String(err.message || err));
    }
  }

  if (!token) {
    return (
      <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
        <form onSubmit={handleLogin} className="card" style={{ width: 380, display: "grid", gap: 12 }}>
          <div>
            <h1 style={{ margin: 0, fontSize: 18 }}>MH Assistant</h1>
            <p style={{ margin: "4px 0 0", color: "var(--muted)" }}>Super Admin Control Center</p>
          </div>
          {errorMsg && <div className="badge badge-err" style={{ padding: 8, borderRadius: 8 }}>{errorMsg}</div>}
          <input className="input" placeholder="Admin email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          <input className="input" type="password" placeholder="Password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          <input className="input" placeholder="TOTP MFA code (6 digits, if enabled)" value={totp} onChange={(e) => setTotp(e.target.value)} />
          <button className="btn" type="submit">Sign In</button>
          <p style={{ margin: 0, fontSize: 11, color: "var(--muted)" }}>Control Plane: {API_BASE}</p>
        </form>
      </main>
    );
  }

  return (
    <div style={{ display: "flex", minHeight: "100vh" }}>
      <aside style={{ width: 224, background: "var(--surface)", borderRight: "1px solid var(--border)", padding: 14, display: "flex", flexDirection: "column", gap: 4 }}>
        <div style={{ padding: "6px 8px 14px", fontWeight: 700, fontSize: 14 }}>MH Super Admin</div>
        {NAV_ITEMS.map((item) => (
          <button
            key={item.id}
            onClick={() => setActive(item.id)}
            className="btn-sec"
            style={{
              textAlign: "left",
              background: active === item.id ? "rgba(59,130,246,0.18)" : "transparent",
              borderColor: active === item.id ? "rgba(59,130,246,0.5)" : "transparent",
            }}
          >
            {item.label}
          </button>
        ))}
        <div style={{ flex: 1 }} />
        <button className="btn-danger" onClick={() => setToken("")}>Sign Out</button>
      </aside>

      <main style={{ flex: 1, padding: 24, display: "grid", gap: 16, alignContent: "start" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ margin: 0 }}>{NAV_ITEMS.find((n) => n.id === active)?.label}</h2>
          <span style={{ color: "var(--muted)", fontSize: 12 }}>{statusMsg}</span>
        </div>
        {errorMsg && <div className="badge badge-err" style={{ padding: 10, borderRadius: 8 }}>{errorMsg}</div>}

        {active === "overview" && overview && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(180px, 1fr))", gap: 12 }}>
            {[
              ["Customers", overview.total_customers],
              ["Active Devices", overview.active_installations],
              ["Total Agents", overview.total_agents],
              ["Enabled Agents", overview.enabled_agents],
              ["Knowledge Bases", overview.knowledge_bases],
              ["KB Documents", overview.knowledge_documents],
              ["Active Releases", overview.published_releases],
              ["Pending Deploys", overview.pending_deployments],
              ["Failed Deploys", overview.failed_deployments],
              ["Total Tokens", overview.total_tokens],
              ["Est. Cost (USD)", `$${overview.estimated_cost_usd}`],
              ["Success Rate", overview.task_success_rate === null ? "No data" : `${Math.round(overview.task_success_rate * 100)}%`],
            ].map(([label, val]) => (
              <div key={String(label)} className="card">
                <div style={{ color: "var(--muted)", fontSize: 11 }}>{label}</div>
                <div style={{ fontSize: 22, fontWeight: 700, marginTop: 6 }}>{String(val)}</div>
              </div>
            ))}
          </div>
        )}

        {active === "agents" && (
          <div className="card" style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Agent ID (e.g. SupportAgent)" value={newAgentId} onChange={(e) => setNewAgentId(e.target.value)} />
              <input className="input" placeholder="Display Name" value={newAgentName} onChange={(e) => setNewAgentName(e.target.value)} />
              <button
                className="btn"
                onClick={async () => {
                  await api("/api/admin/agents", {
                    method: "POST",
                    body: JSON.stringify({ agent_id: newAgentId, agent_name: newAgentName }),
                  });
                  setNewAgentId("");
                  setNewAgentName("");
                  await loadSection("agents");
                }}
              >
                Create Agent
              </button>
            </div>
            <table className="table">
              <thead><tr><th>ID</th><th>Name</th><th>Category</th><th>Version</th><th>Status</th><th>Action</th></tr></thead>
              <tbody>
                {agents.map((a) => (
                  <tr key={a.agent_id}>
                    <td>{a.agent_id}</td>
                    <td>{a.agent_name}</td>
                    <td>{a.category}</td>
                    <td>{a.current_version}</td>
                    <td><span className={`badge ${a.enabled ? "badge-ok" : "badge-warn"}`}>{a.enabled ? "Enabled" : "Disabled"}</span></td>
                    <td>
                      <button
                        className="btn-sec"
                        onClick={async () => {
                          await api(`/api/admin/agents/${a.agent_id}/toggle?enabled=${!a.enabled}`, { method: "PATCH" });
                          await loadSection("agents");
                        }}
                      >
                        {a.enabled ? "Disable" : "Enable"}
                      </button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {active === "rag" && (
          <div className="card" style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="New global KB name" value={newKbName} onChange={(e) => setNewKbName(e.target.value)} />
              <button
                className="btn"
                onClick={async () => {
                  await api("/api/admin/rag/kbs", { method: "POST", body: JSON.stringify({ name: newKbName, scope: "global" }) });
                  setNewKbName("");
                  await loadSection("rag");
                }}
              >
                Create KB
              </button>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Test hybrid search..." value={ragQuery} onChange={(e) => setRagQuery(e.target.value)} />
              <button className="btn-sec" onClick={async () => setRagResults((await api("/api/rag/search", { method: "POST", body: JSON.stringify({ query: ragQuery }) })).results || [])}>Search</button>
            </div>
            <div style={{ color: "var(--muted)" }}>Knowledge Bases: {kbs.length} | Search hits: {ragResults.length}</div>
          </div>
        )}

        {active === "customers" && (
          <div className="card" style={{ display: "grid", gap: 12 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Customer name" value={newTenantName} onChange={(e) => setNewTenantName(e.target.value)} />
              <button
                className="btn"
                onClick={async () => {
                  const slug = newTenantName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || `tenant-${Date.now()}`;
                  await api("/api/admin/tenants", { method: "POST", body: JSON.stringify({ slug, name: newTenantName }) });
                  setNewTenantName("");
                  await loadSection("customers");
                }}
              >
                Add Customer
              </button>
            </div>
            <table className="table">
              <thead><tr><th>Name</th><th>Slug</th><th>Plan</th><th>Max Devices</th><th>Status</th></tr></thead>
              <tbody>{tenants.map((t) => <tr key={t.tenant_id}><td>{t.name}</td><td>{t.slug}</td><td>{t.plan_tier}</td><td>{t.max_devices}</td><td>{t.status}</td></tr>)}</tbody>
            </table>
          </div>
        )}

        {active === "security" && (
          <div className="card">
            <table className="table">
              <thead><tr><th>ID</th><th>Actor</th><th>Action</th><th>Resource</th><th>Tenant</th></tr></thead>
              <tbody>{auditLogs.map((l) => <tr key={l.log_id}><td>{l.log_id}</td><td>{l.actor_type}:{l.actor_id}</td><td>{l.action}</td><td>{l.resource_type}</td><td>{l.tenant_id || "global"}</td></tr>)}</tbody>
            </table>
          </div>
        )}

        {["training", "manager", "skills", "workflows", "features", "models", "releases"].includes(active) && (
          <div className="card" style={{ color: "var(--muted)" }}>
            Connected to Control Plane API at <code>{API_BASE}</code>. Features loaded: {features.length} | Model providers: {providers.length} | Agents: {agents.length}. All mutations persist directly to SQLite/PostgreSQL via authenticated RBAC endpoints.
          </div>
        )}
      </main>
    </div>
  );
}
