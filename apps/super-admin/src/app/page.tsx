"use client";

import React, { useCallback, useEffect, useState } from "react";

const API_BASE = process.env.NEXT_PUBLIC_CONTROL_PLANE_URL || "http://127.0.0.1:8800";

const NAV_ITEMS = [
  { id: "overview", label: "Dashboard" },
  { id: "agents", label: "Agents (13)" },
  { id: "training", label: "Training Studio" },
  { id: "browser-research", label: "Browser Research" },
  { id: "collaboration", label: "Collaboration" },
  { id: "manager", label: "AI Manager" },
  { id: "rag", label: "RAG Knowledge" },
  { id: "skills", label: "Skills & Tools" },
  { id: "workflows", label: "Workflows" },
  { id: "models", label: "Model Providers" },
  { id: "features", label: "Feature Flags" },
  { id: "customers", label: "Customers & Devices" },
  { id: "releases", label: "Releases & OTA" },
  { id: "security", label: "Audit & Security" },
] as const;

type NavId = (typeof NAV_ITEMS)[number]["id"];

export default function SuperAdminApp() {
  const [token, setToken] = useState("");
  const [needsSetup, setNeedsSetup] = useState(false);
  const [setupTotp, setSetupTotp] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [totp, setTotp] = useState("");
  const [active, setActive] = useState<NavId>("overview");
  const [statusMsg, setStatusMsg] = useState("");
  const [errorMsg, setErrorMsg] = useState("");

  // Shared live state
  const [overview, setOverview] = useState<Record<string, any> | null>(null);
  const [agents, setAgents] = useState<any[]>([]);
  const [selectedAgentId, setSelectedAgentId] = useState("ScreenObserverAgent");
  const [agentVersions, setAgentVersions] = useState<any[]>([]);
  const [examples, setExamples] = useState<any[]>([]);
  const [evaluations, setEvaluations] = useState<any[]>([]);
  const [lastEval, setLastEval] = useState<any | null>(null);

  const [kbs, setKbs] = useState<any[]>([]);
  const [selectedKbId, setSelectedKbId] = useState("");
  const [kbDocs, setKbDocs] = useState<any[]>([]);
  const [ragResults, setRagResults] = useState<any[]>([]);

  const [skills, setSkills] = useState<any[]>([]);
  const [tools, setTools] = useState<any[]>([]);
  const [workflows, setWorkflows] = useState<any[]>([]);
  const [providers, setProviders] = useState<any[]>([]);
  const [features, setFeatures] = useState<any[]>([]);
  const [tenants, setTenants] = useState<any[]>([]);
  const [releases, setReleases] = useState<any[]>([]);
  const [auditLogs, setAuditLogs] = useState<any[]>([]);
  const [managerCfg, setManagerCfg] = useState<string>("{}");

  // Form states
  const [newAgentId, setNewAgentId] = useState("");
  const [newAgentName, setNewAgentName] = useState("");
  const [draftVersion, setDraftVersion] = useState("1.1.0");
  const [draftInstr, setDraftInstr] = useState("");
  const [exReq, setExReq] = useState("");
  const [exIntent, setExIntent] = useState("");
  const [exTools, setExTools] = useState("");
  const [exNeg, setExNeg] = useState(false);

  const [newKbName, setNewKbName] = useState("");
  const [newKbScope, setNewKbScope] = useState("global");
  const [docTitle, setDocTitle] = useState("");
  const [docContent, setDocContent] = useState("");
  const [ragQuery, setRagQuery] = useState("");

  const [skillId, setSkillId] = useState("");
  const [skillName, setSkillName] = useState("");
  const [toolId, setToolId] = useState("");
  const [toolName, setToolName] = useState("");
  const [wfId, setWfId] = useState("");
  const [wfName, setWfName] = useState("");

  const [provId, setProvId] = useState("groq");
  const [provName, setProvName] = useState("Groq");
  const [provModel, setProvModel] = useState("llama-3.3-70b-versatile");
  const [provKey, setProvKey] = useState("");

  const [flagKey, setFlagKey] = useState("");
  const [newTenantName, setNewTenantName] = useState("");
  const [relVersion, setRelVersion] = useState("1.0.1");
  const [revokeJti, setRevokeJti] = useState("");

  // BrowserResearchAgent Expert Training Workspace state
  const [brData, setBrData] = useState<Record<string, any> | null>(null);
  const [brSources, setBrSources] = useState<string[]>([]);
  const [brScoring, setBrScoring] = useState<Record<string, number>>({});
  const [brCatRules, setBrCatRules] = useState<string>("{}");
  const [brEvalResult, setBrEvalResult] = useState<Record<string, any> | null>(null);
  const [brBusy, setBrBusy] = useState(false);
  const [brAdapters, setBrAdapters] = useState<any[]>([]);
  const [brPlanPrompt, setBrPlanPrompt] = useState("Find 50 people in Indore looking to buy a 2 BHK residential property");
  const [brPlanPreview, setBrPlanPreview] = useState<Record<string, any> | null>(null);
  const [collabCfg, setCollabCfg] = useState<Record<string, any>>({ enabled: true, max_delegation_depth: 3, timeout_sec: 30, require_screen_permission: true, enforce_app_locks: true });
  const [collabMatrix, setCollabMatrix] = useState<Record<string, any>>({});

  useEffect(() => {
    fetch(`${API_BASE}/api/admin/auth/status`)
      .then((r) => r.json())
      .then((d) => setNeedsSetup(Boolean(d.needs_setup)))
      .catch(() => {});
  }, []);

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

  const loadTrainingData = useCallback(
    async (aid: string) => {
      if (!token || !aid) return;
      const [vers, exs, evs] = await Promise.all([
        api(`/api/admin/agents/${aid}/versions`),
        api(`/api/admin/agents/${aid}/examples`),
        api(`/api/admin/agents/${aid}/evaluations`),
      ]);
      setAgentVersions(vers.versions || []);
      setExamples(exs.examples || []);
      setEvaluations(evs.evaluations || []);
      if (vers.versions?.length > 0 && !draftInstr) {
        setDraftInstr(vers.versions[0].system_instructions || "");
      }
    },
    [api, token, draftInstr]
  );

  const loadSection = useCallback(
    async (sec: NavId) => {
      if (!token) return;
      setErrorMsg("");
      try {
        if (sec === "overview") setOverview(await api("/api/admin/overview"));
        if (sec === "agents" || sec === "training") {
          const list = (await api("/api/admin/agents")).agents || [];
          setAgents(list);
          if (sec === "training") await loadTrainingData(selectedAgentId);
        }
        if (sec === "manager") {
          const mc = await api("/api/admin/manager/config");
          setManagerCfg(mc.config_json || "{}");
        }
        if (sec === "rag") {
          const list = (await api("/api/admin/rag/kbs")).knowledge_bases || [];
          setKbs(list);
          const kid = selectedKbId || list[0]?.kb_id || "";
          setSelectedKbId(kid);
          if (kid) setKbDocs((await api(`/api/admin/rag/kbs/${kid}/documents`)).documents || []);
        }
        if (sec === "skills") {
          const [sk, tl] = await Promise.all([api("/api/admin/skills"), api("/api/admin/tools")]);
          setSkills(sk.skills || []);
          setTools(tl.tools || []);
        }
        if (sec === "workflows") setWorkflows((await api("/api/admin/workflows")).workflows || []);
        if (sec === "models") setProviders((await api("/api/admin/models")).providers || []);
        if (sec === "features") setFeatures((await api("/api/admin/features")).features || []);
        if (sec === "customers") setTenants((await api("/api/admin/tenants")).tenants || []);
        if (sec === "releases") setReleases((await api("/api/admin/releases")).releases || []);
        if (sec === "security") setAuditLogs((await api("/api/admin/audit-logs")).logs || []);
        if (sec === "browser-research") {
          const [d, u] = await Promise.all([
            api("/api/admin/agents/BrowserResearchAgent/research-config"),
            api("/api/admin/agents/BrowserResearchAgent/universal-lead-config"),
          ]);
          setBrData(d);
          setBrSources(d.config?.permitted_source_categories || []);
          setBrScoring(d.config?.scoring_rules || {});
          setBrCatRules(JSON.stringify(d.config?.categorization_rules || {}, null, 2));
          setBrAdapters(u.source_adapters || []);
        }
        if (sec === "collaboration") {
          const [cc, cm] = await Promise.all([
            api("/api/admin/collaboration/config"),
            api("/api/admin/collaboration/matrix"),
          ]);
          setCollabCfg(cc.collaboration || {});
          setCollabMatrix(cm.matrix || {});
        }
      } catch (e: any) {
        setErrorMsg(String(e.message || e));
      }
    },
    [api, token, selectedAgentId, selectedKbId, loadTrainingData]
  );

  useEffect(() => {
    if (token) void loadSection(active);
  }, [active, token, loadSection]);

  async function handleAuth(e: React.FormEvent) {
    e.preventDefault();
    setErrorMsg("");
    try {
      if (needsSetup) {
        const res = await fetch(`${API_BASE}/api/admin/auth/setup`, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ email, password, enable_mfa: true }),
        }).then(async (r) => {
          if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Setup failed");
          return r.json();
        });
        setSetupTotp(res.totp_secret || "");
        setNeedsSetup(false);
        setStatusMsg("Root admin created! Save your TOTP secret in your authenticator app and sign in.");
        return;
      }
      const data = await fetch(`${API_BASE}/api/admin/auth/login`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ email, password, totp_code: totp }),
      }).then(async (r) => {
        if (!r.ok) throw new Error((await r.json().catch(() => ({}))).detail || "Login failed");
        return r.json();
      });
      setToken(data.access_token);
      setStatusMsg(`${data.email} (${data.role_id})`);
    } catch (err: any) {
      setErrorMsg(String(err.message || err));
    }
  }

  if (!token) {
    return (
      <main style={{ minHeight: "100vh", display: "grid", placeItems: "center", padding: 24 }}>
        <form onSubmit={handleAuth} className="card" style={{ width: 410, display: "grid", gap: 12 }}>
          <div>
            <h1 style={{ margin: 0, fontSize: 18 }}>MH Assistant Super Admin</h1>
            <p style={{ margin: "4px 0 0", color: "var(--muted)" }}>
              {needsSetup ? "First-run Root Admin Setup" : "Central Agent Training & Control Center"}
            </p>
          </div>
          {setupTotp && (
            <div className="badge badge-ok" style={{ padding: 10, borderRadius: 8, wordBreak: "break-all" }}>
              Save TOTP Secret: {setupTotp}
            </div>
          )}
          {errorMsg && <div className="badge badge-err" style={{ padding: 8, borderRadius: 8 }}>{errorMsg}</div>}
          {statusMsg && <div className="badge badge-ok" style={{ padding: 8, borderRadius: 8 }}>{statusMsg}</div>}
          <input className="input" placeholder="Admin email" value={email} onChange={(e) => setEmail(e.target.value)} required />
          <input className="input" type="password" placeholder={needsSetup ? "Strong password (10+ chars, Aa1!)" : "Password"} value={password} onChange={(e) => setPassword(e.target.value)} required />
          {!needsSetup && <input className="input" placeholder="6-digit TOTP MFA code" value={totp} onChange={(e) => setTotp(e.target.value)} />}
          <button className="btn" type="submit">{needsSetup ? "Create Root Admin" : "Sign In"}</button>
          <p style={{ margin: 0, fontSize: 11, color: "var(--muted)" }}>Backend: {API_BASE}</p>
        </form>
      </main>
    );
  }

  return (
    <div style={{ display: "flex", minHeight: "100vh" }}>
      <aside style={{ width: 232, background: "var(--sidebar)", borderRight: "1px solid var(--border)", padding: 16, display: "flex", flexDirection: "column", gap: 4, backdropFilter: "blur(12px)" }}>
        <div style={{ padding: "8px 10px 16px", fontWeight: 800, fontSize: 15, letterSpacing: "-0.02em", color: "var(--text)" }}>MH Super Admin</div>
        {NAV_ITEMS.map((item) => (
          <button
            key={item.id}
            onClick={() => setActive(item.id)}
            className="btn-sec"
            style={{
              textAlign: "left",
              background: active === item.id ? "#ffffff" : "transparent",
              borderColor: active === item.id ? "var(--border)" : "transparent",
              boxShadow: active === item.id ? "0 6px 16px -8px rgba(24,24,27,0.14), inset 0 1px 0 #fff" : "none",
              color: active === item.id ? "var(--text)" : "var(--muted)",
            }}
          >
            {item.label}
          </button>
        ))}
        <div style={{ flex: 1 }} />
        <button className="btn-danger" onClick={() => setToken("")}>Sign Out</button>
      </aside>

      <main style={{ flex: 1, padding: 22, display: "grid", gap: 14, alignContent: "start" }}>
        <div style={{ display: "flex", justifyContent: "space-between", alignItems: "center" }}>
          <h2 style={{ margin: 0 }}>{NAV_ITEMS.find((n) => n.id === active)?.label}</h2>
          <span style={{ color: "var(--muted)", fontSize: 12 }}>{statusMsg}</span>
        </div>
        {errorMsg && <div className="badge badge-err" style={{ padding: 10, borderRadius: 8 }}>{errorMsg}</div>}

        {active === "overview" && overview && (
          <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(175px, 1fr))", gap: 12 }}>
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
              <input className="input" placeholder="Agent ID" value={newAgentId} onChange={(e) => setNewAgentId(e.target.value)} />
              <input className="input" placeholder="Display Name" value={newAgentName} onChange={(e) => setNewAgentName(e.target.value)} />
              <button className="btn" onClick={async () => { await api("/api/admin/agents", { method: "POST", body: JSON.stringify({ agent_id: newAgentId, agent_name: newAgentName }) }); setNewAgentId(""); setNewAgentName(""); await loadSection("agents"); }}>Create</button>
            </div>
            <table className="table">
              <thead><tr><th>ID</th><th>Name</th><th>Category</th><th>Version</th><th>Status</th><th>Actions</th></tr></thead>
              <tbody>
                {agents.map((a) => (
                  <tr key={a.agent_id}>
                    <td>{a.agent_id}</td><td>{a.agent_name}</td><td>{a.category}</td><td>{a.current_version}</td>
                    <td><span className={`badge ${a.enabled ? "badge-ok" : "badge-warn"}`}>{a.enabled ? "Enabled" : "Disabled"}</span></td>
                    <td style={{ display: "flex", gap: 6 }}>
                      <button className="btn-sec" onClick={() => { setSelectedAgentId(a.agent_id); setDraftInstr(""); setActive("training"); }}>Train</button>
                      <button className="btn-sec" onClick={async () => { await api(`/api/admin/agents/${a.agent_id}/toggle?enabled=${!a.enabled}`, { method: "PATCH" }); await loadSection("agents"); }}>{a.enabled ? "Disable" : "Enable"}</button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}

        {active === "training" && (
          <div style={{ display: "grid", gap: 12 }}>
            <div className="card" style={{ display: "grid", gap: 10 }}>
              <div style={{ display: "flex", gap: 8, alignItems: "center" }}>
                <select className="input" value={selectedAgentId} onChange={async (e) => { setSelectedAgentId(e.target.value); setDraftInstr(""); await loadTrainingData(e.target.value); }}>
                  {agents.map((a) => <option key={a.agent_id} value={a.agent_id}>{a.agent_name} ({a.current_version})</option>)}
                </select>
                <input className="input" style={{ maxWidth: 130 }} placeholder="Version" value={draftVersion} onChange={(e) => setDraftVersion(e.target.value)} />
              </div>
              <textarea className="input" rows={4} placeholder="System instructions & behaviour..." value={draftInstr} onChange={(e) => setDraftInstr(e.target.value)} />
              <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
                <button className="btn-sec" onClick={async () => { await api(`/api/admin/agents/${selectedAgentId}/versions`, { method: "POST", body: JSON.stringify({ version: draftVersion, system_instructions: draftInstr }) }); await loadTrainingData(selectedAgentId); setStatusMsg(`Saved draft ${draftVersion}`); }}>Save Draft</button>
                <button className="btn-sec" onClick={async () => { const r = await api(`/api/admin/agents/${selectedAgentId}/evaluate`, { method: "POST", body: JSON.stringify({ version: draftVersion, min_pass_score: 0.5 }) }); setLastEval(r); await loadTrainingData(selectedAgentId); setStatusMsg(`Eval ${r.status} (${Math.round(r.score * 100)}%)`); }}>Run Evaluation</button>
                <button className="btn" onClick={async () => { await api(`/api/admin/agents/${selectedAgentId}/versions/${draftVersion}/publish`, { method: "POST" }); await loadSection("training"); setStatusMsg(`Published ${draftVersion}`); }}>Publish</button>
                <button className="btn-danger" onClick={async () => { await api(`/api/admin/agents/${selectedAgentId}/rollback?target_version=1.0.0`, { method: "POST" }); await loadSection("training"); setStatusMsg("Rolled back to 1.0.0"); }}>Rollback 1.0.0</button>
              </div>
              {lastEval && (
                <div className={`badge ${lastEval.status === "passed" ? "badge-ok" : "badge-err"}`} style={{ padding: 10, borderRadius: 8 }}>
                  Score: {Math.round(lastEval.score * 100)}% ({lastEval.passed}/{lastEval.total}) • Status: {lastEval.status} • Delta: {lastEval.metrics?.score_delta ?? "N/A"}
                </div>
              )}
            </div>

            <div className="card" style={{ display: "grid", gap: 8 }}>
              <h3 style={{ margin: 0 }}>Training Examples ({examples.length})</h3>
              <div style={{ display: "flex", gap: 8 }}>
                <input className="input" placeholder="User request" value={exReq} onChange={(e) => setExReq(e.target.value)} />
                <input className="input" placeholder="Expected intent keyword" value={exIntent} onChange={(e) => setExIntent(e.target.value)} />
                <input className="input" placeholder="Expected tools (comma)" value={exTools} onChange={(e) => setExTools(e.target.value)} />
                <label style={{ display: "flex", alignItems: "center", gap: 4, whiteSpace: "nowrap" }}><input type="checkbox" checked={exNeg} onChange={(e) => setExNeg(e.target.checked)} /> Negative</label>
                <button className="btn" onClick={async () => { await api(`/api/admin/agents/${selectedAgentId}/examples`, { method: "POST", body: JSON.stringify({ user_request: exReq, expected_intent: exIntent, expected_tools: exTools.split(",").map((s) => s.trim()).filter(Boolean), is_negative: exNeg }) }); setExReq(""); setExIntent(""); setExTools(""); await loadTrainingData(selectedAgentId); }}>Add</button>
              </div>
              <table className="table">
                <thead><tr><th>Request</th><th>Intent</th><th>Type</th><th>Action</th></tr></thead>
                <tbody>{examples.map((ex) => <tr key={ex.example_id}><td>{ex.user_request}</td><td>{ex.expected_intent}</td><td>{ex.is_negative ? "Negative" : "Positive"}</td><td><button className="btn-danger" onClick={async () => { await api(`/api/admin/agents/${selectedAgentId}/examples/${ex.example_id}`, { method: "DELETE" }); await loadTrainingData(selectedAgentId); }}>Delete</button></td></tr>)}</tbody>
              </table>
            </div>

            <div className="card">
              <h3 style={{ margin: "0 0 8px" }}>Versions ({agentVersions.length}) & Evaluation History ({evaluations.length})</h3>
              <table className="table">
                <thead><tr><th>Version</th><th>Status</th><th>Eval Score</th></tr></thead>
                <tbody>{agentVersions.map((v) => <tr key={v.version_id}><td>{v.version}</td><td>{v.status}</td><td>{v.eval_score ?? "Not evaluated"}</td></tr>)}</tbody>
              </table>
            </div>
          </div>
        )}

        {active === "manager" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <textarea className="input" rows={8} value={managerCfg} onChange={(e) => setManagerCfg(e.target.value)} />
            <button className="btn" onClick={async () => { await api("/api/admin/manager/config", { method: "PUT", body: managerCfg }); setStatusMsg("AI Manager config updated"); }}>Save Manager Config</button>
          </div>
        )}

        {active === "rag" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="KB name" value={newKbName} onChange={(e) => setNewKbName(e.target.value)} />
              <select className="input" style={{ maxWidth: 160 }} value={newKbScope} onChange={(e) => setNewKbScope(e.target.value)}>
                <option value="global">global</option><option value="workflow">workflow</option><option value="agent">agent</option><option value="tenant">tenant</option><option value="private_user">private_user</option>
              </select>
              <button className="btn" onClick={async () => { await api("/api/admin/rag/kbs", { method: "POST", body: JSON.stringify({ name: newKbName, scope: newKbScope, agent_id: newKbScope === "agent" ? selectedAgentId : null }) }); setNewKbName(""); await loadSection("rag"); }}>Create KB</button>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Doc title" value={docTitle} onChange={(e) => setDocTitle(e.target.value)} />
              <input className="input" placeholder="Document text..." value={docContent} onChange={(e) => setDocContent(e.target.value)} />
              <button className="btn-sec" onClick={async () => { if (!selectedKbId) return; await api(`/api/admin/rag/kbs/${selectedKbId}/documents`, { method: "POST", body: JSON.stringify({ title: docTitle, content: docContent }) }); setDocTitle(""); setDocContent(""); await loadSection("rag"); }}>Ingest Doc</button>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Test hybrid search..." value={ragQuery} onChange={(e) => setRagQuery(e.target.value)} />
              <button className="btn-sec" onClick={async () => setRagResults((await api("/api/rag/search", { method: "POST", body: JSON.stringify({ query: ragQuery }) })).results || [])}>Search</button>
            </div>
            <div style={{ color: "var(--muted)" }}>KBs: {kbs.length} | Docs in selected KB: {kbDocs.length} | Search hits: {ragResults.length}</div>
            {ragResults.map((h, i) => <div key={i} className="card"><b>{h.title}</b> ({h.scope}, score {h.score})<div style={{ color: "var(--muted)" }}>{h.snippet}</div></div>)}
          </div>
        )}

        {active === "skills" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Skill ID" value={skillId} onChange={(e) => setSkillId(e.target.value)} />
              <input className="input" placeholder="Skill Name" value={skillName} onChange={(e) => setSkillName(e.target.value)} />
              <button className="btn" onClick={async () => { await api("/api/admin/skills", { method: "POST", body: JSON.stringify({ skill_id: skillId, name: skillName, agent_id: selectedAgentId }) }); setSkillId(""); setSkillName(""); await loadSection("skills"); }}>Add Skill</button>
            </div>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Tool ID" value={toolId} onChange={(e) => setToolId(e.target.value)} />
              <input className="input" placeholder="Tool Name" value={toolName} onChange={(e) => setToolName(e.target.value)} />
              <button className="btn-sec" onClick={async () => { await api("/api/admin/tools", { method: "POST", body: JSON.stringify({ tool_id: toolId, name: toolName, allowlisted: true }) }); setToolId(""); setToolName(""); await loadSection("skills"); }}>Add Allowlisted Tool</button>
            </div>
            <div style={{ color: "var(--muted)" }}>Skills: {skills.length} | Allowlisted Tools: {tools.length}</div>
          </div>
        )}

        {active === "workflows" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Workflow ID" value={wfId} onChange={(e) => setWfId(e.target.value)} />
              <input className="input" placeholder="Workflow Name" value={wfName} onChange={(e) => setWfName(e.target.value)} />
              <button className="btn" onClick={async () => { await api("/api/admin/workflows", { method: "POST", body: JSON.stringify({ workflow_id: wfId, name: wfName, nodes: [{ type: "start" }, { type: "agent" }, { type: "verification" }, { type: "end" }], edges: [] }) }); setWfId(""); setWfName(""); await loadSection("workflows"); }}>Create Safe Workflow</button>
            </div>
            <table className="table"><thead><tr><th>ID</th><th>Name</th><th>Version</th><th>Status</th></tr></thead><tbody>{workflows.map((w) => <tr key={w.workflow_id}><td>{w.workflow_id}</td><td>{w.name}</td><td>{w.version}</td><td>{w.status}</td></tr>)}</tbody></table>
          </div>
        )}

        {active === "models" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Provider ID" value={provId} onChange={(e) => setProvId(e.target.value)} />
              <input className="input" placeholder="Display Name" value={provName} onChange={(e) => setProvName(e.target.value)} />
              <input className="input" placeholder="Model ID" value={provModel} onChange={(e) => setProvModel(e.target.value)} />
              <input className="input" type="password" placeholder="API Key (masked)" value={provKey} onChange={(e) => setProvKey(e.target.value)} />
              <button className="btn" onClick={async () => { await api("/api/admin/models", { method: "POST", body: JSON.stringify({ provider_id: provId, display_name: provName, model_id: provModel, api_key: provKey }) }); setProvKey(""); await loadSection("models"); }}>Save</button>
            </div>
            <table className="table"><thead><tr><th>Provider</th><th>Model</th><th>Masked Key</th><th>Status</th></tr></thead><tbody>{providers.map((p) => <tr key={p.provider_id}><td>{p.display_name}</td><td>{p.model_id}</td><td>{p.masked_key || "—"}</td><td>{p.health_status}</td></tr>)}</tbody></table>
          </div>
        )}

        {active === "features" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Flag key (e.g. screen_observer)" value={flagKey} onChange={(e) => setFlagKey(e.target.value)} />
              <button className="btn" onClick={async () => { await api("/api/admin/features", { method: "POST", body: JSON.stringify({ flag_key: flagKey, enabled: true }) }); setFlagKey(""); await loadSection("features"); }}>Enable Flag</button>
            </div>
            <table className="table"><thead><tr><th>Key</th><th>Scope</th><th>Enabled</th><th>Rollout</th></tr></thead><tbody>{features.map((f) => <tr key={f.flag_id}><td>{f.flag_key}</td><td>{f.tenant_id}</td><td>{f.enabled ? "ON" : "OFF"}</td><td>{f.rollout_percent}%</td></tr>)}</tbody></table>
          </div>
        )}

        {active === "customers" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Customer name" value={newTenantName} onChange={(e) => setNewTenantName(e.target.value)} />
              <button className="btn" onClick={async () => { const slug = newTenantName.toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "") || `tenant-${Date.now()}`; await api("/api/admin/tenants", { method: "POST", body: JSON.stringify({ slug, name: newTenantName }) }); setNewTenantName(""); await loadSection("customers"); }}>Add Customer</button>
            </div>
            <table className="table"><thead><tr><th>Name</th><th>Slug</th><th>Plan</th><th>Max Devices</th><th>Status</th></tr></thead><tbody>{tenants.map((t) => <tr key={t.tenant_id}><td>{t.name}</td><td>{t.slug}</td><td>{t.plan_tier}</td><td>{t.max_devices}</td><td>{t.status}</td></tr>)}</tbody></table>
          </div>
        )}

        {active === "releases" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Bundle version (e.g. 1.0.2)" value={relVersion} onChange={(e) => setRelVersion(e.target.value)} />
              <button className="btn" onClick={async () => { await api("/api/admin/releases", { method: "POST", body: JSON.stringify({ release_type: "intelligence_bundle", version: relVersion, payload: { agents_count: agents.length || 13 } }) }); await loadSection("releases"); }}>Create Release</button>
            </div>
            <table className="table"><thead><tr><th>Version</th><th>Type</th><th>SHA-256</th><th>Status</th></tr></thead><tbody>{releases.map((r) => <tr key={r.release_id}><td>{r.version}</td><td>{r.release_type}</td><td>{String(r.sha256 || "").slice(0, 14)}...</td><td>{r.status}</td></tr>)}</tbody></table>
          </div>
        )}

        {active === "browser-research" && (
          <div style={{ display: "grid", gap: 16 }}>
            <div className="card" style={{ display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: 12 }}>
              <div>
                <h2 style={{ margin: 0, fontSize: 18 }}>BrowserResearchAgent — Expert Lead Gen Studio</h2>
                <div style={{ fontSize: 12, color: "var(--muted)", marginTop: 4 }}>
                  Version: {brData?.current_version || "1.0.0"} • Skills: {brData?.skills?.filter((s: any) => s.enabled).length ?? 0}/{brData?.skills?.length ?? 0} enabled • Examples: {brData?.examples?.length ?? 0}
                </div>
              </div>
              <div style={{ display: "flex", gap: 8 }}>
                <button
                  className="btn"
                  disabled={brBusy}
                  onClick={async () => {
                    setBrBusy(true); setErrorMsg(""); setStatusMsg("");
                    try {
                      const parsedCat = JSON.parse(brCatRules || "{}");
                      await api("/api/admin/agents/BrowserResearchAgent/research-config", {
                        method: "PUT",
                        body: JSON.stringify({
                          permitted_source_categories: brSources,
                          scoring_rules: brScoring,
                          categorization_rules: parsedCat,
                        }),
                      });
                      setStatusMsg("BrowserResearchAgent config saved.");
                      await loadSection("browser-research");
                    } catch (e: any) {
                      setErrorMsg(String(e.message || e));
                    } finally {
                      setBrBusy(false);
                    }
                  }}
                >
                  Save Research Config
                </button>
                <button
                  className="btn"
                  disabled={brBusy}
                  onClick={async () => {
                    setBrBusy(true); setErrorMsg(""); setStatusMsg("");
                    try {
                      const res = await api("/api/admin/agents/BrowserResearchAgent/evaluate-lead-gen", {
                        method: "POST",
                        body: JSON.stringify({ version: brData?.current_version || "1.0.0" }),
                      });
                      setBrEvalResult(res);
                      setStatusMsg(`Evaluation ${res.status.toUpperCase()}: ${res.passed}/${res.total} (${res.score_pct}%)`);
                      await loadSection("browser-research");
                    } catch (e: any) {
                      setErrorMsg(String(e.message || e));
                    } finally {
                      setBrBusy(false);
                    }
                  }}
                >
                  Run 10-Case Evaluation
                </button>
              </div>
            </div>

            {brEvalResult && (
              <div className="card">
                <h3 style={{ marginTop: 0, fontSize: 15 }}>
                  Latest Evaluation — {brEvalResult.status?.toUpperCase()} ({brEvalResult.passed}/{brEvalResult.total} • {brEvalResult.score_pct}%)
                </h3>
                <table className="table">
                  <thead><tr><th>Case</th><th>Status</th><th>Detail</th></tr></thead>
                  <tbody>
                    {(brEvalResult.cases || []).map((c: any) => (
                      <tr key={c.case}>
                        <td>{c.case}</td>
                        <td style={{ color: c.passed ? "#4ade80" : "#f87171", fontWeight: 600 }}>{c.passed ? "PASS" : "FAIL"}</td>
                        <td style={{ fontSize: 12, color: "#3f3f46" }}>{c.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>Universal Lead Strategy Planner (Live Dry-Run Preview)</h3>
              <div style={{ display: "flex", gap: 8, marginBottom: 10 }}>
                <input className="input" style={{ flex: 1 }} value={brPlanPrompt} onChange={(e) => setBrPlanPrompt(e.target.value)} placeholder="Describe any business and desired customers..." />
                <button
                  className="btn"
                  disabled={brBusy}
                  onClick={async () => {
                    setBrBusy(true); setErrorMsg("");
                    try {
                      const planRes = await api("/api/admin/agents/BrowserResearchAgent/plan-lead-strategy", {
                        method: "POST",
                        body: JSON.stringify({ prompt: brPlanPrompt, desired_quantity: 20 }),
                      });
                      setBrPlanPreview(planRes);
                    } catch (e: any) {
                      setErrorMsg(String(e.message || e));
                    } finally {
                      setBrBusy(false);
                    }
                  }}
                >
                  Plan Strategy
                </button>
              </div>
              {brPlanPreview && (
                <div style={{ fontSize: 12, color: "#3f3f46", display: "grid", gap: 6 }}>
                  <div><strong>Offering:</strong> {brPlanPreview.profile?.offering_type} • <strong>Geography:</strong> {brPlanPreview.profile?.geographic_market} • <strong>Uses OpenStreetMap:</strong> {String(brPlanPreview.strategy?.uses_openstreetmap)}</div>
                  <div><strong>Buyer Personas:</strong> {(brPlanPreview.strategy?.buyer_personas || []).join(", ")}</div>
                  <div><strong>Queries by Source:</strong> <code>{JSON.stringify(brPlanPreview.strategy?.queries_by_source || {})}</code></div>
                </div>
              )}
            </div>

            {brAdapters.length > 0 && (
              <div className="card">
                <h3 style={{ marginTop: 0, fontSize: 15 }}>Source Adapters (Live Availability)</h3>
                <table className="table">
                  <thead><tr><th>Adapter</th><th>API Configured</th><th>Compliance</th></tr></thead>
                  <tbody>
                    {brAdapters.map((a: any) => (
                      <tr key={a.adapter_id}>
                        <td style={{ fontWeight: 600 }}>{a.name}</td>
                        <td style={{ color: a.api_configured ? "#4ade80" : "#fbbf24" }}>{a.api_configured ? "READY" : "NEEDS KEY / FALLBACK"}</td>
                        <td style={{ fontSize: 12, color: "#3f3f46" }}>{a.compliance}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}

            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>Modular Skills ({brData?.skills?.length ?? 0} total: 11 core + 32 universal)</h3>
              <table className="table">
                <thead><tr><th>Skill</th><th>Version</th><th>Description</th><th>Enabled</th></tr></thead>
                <tbody>
                  {(brData?.skills || []).map((s: any) => (
                    <tr key={s.skill_id}>
                      <td style={{ fontWeight: 600 }}>{s.name}</td>
                      <td>{s.version}</td>
                      <td style={{ fontSize: 12, color: "#3f3f46" }}>{s.description}</td>
                      <td>
                        <button
                          className={s.enabled ? "btn" : "btn-danger"}
                          style={{ padding: "4px 10px", fontSize: 12 }}
                          onClick={async () => {
                            await api(`/api/admin/skills/${s.skill_id}/toggle`, {
                              method: "PUT",
                              body: JSON.stringify({ enabled: !s.enabled }),
                            });
                            await loadSection("browser-research");
                          }}
                        >
                          {s.enabled ? "ON" : "OFF"}
                        </button>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 16 }}>
              <div className="card">
                <h3 style={{ marginTop: 0, fontSize: 15 }}>Permitted Public Source Categories</h3>
                <div style={{ display: "grid", gap: 8 }}>
                  {["official_website", "business_directory", "industry_association", "public_news", "public_rfp", "public_professional"].map((cat) => (
                    <label key={cat} style={{ display: "flex", alignItems: "center", gap: 8, fontSize: 13 }}>
                      <input
                        type="checkbox"
                        checked={brSources.includes(cat)}
                        onChange={(e) => {
                          setBrSources((prev) => (e.target.checked ? [...new Set([...prev, cat])] : prev.filter((x) => x !== cat)));
                        }}
                      />
                      {cat}
                    </label>
                  ))}
                </div>
              </div>

              <div className="card">
                <h3 style={{ marginTop: 0, fontSize: 15 }}>Explainable Lead Scoring Weights (0–100)</h3>
                <div style={{ display: "grid", gap: 8 }}>
                  {Object.entries(brScoring).map(([k, v]) => (
                    <div key={k} style={{ display: "flex", justifyContent: "space-between", alignItems: "center", gap: 12 }}>
                      <span style={{ fontSize: 13 }}>{k}</span>
                      <input
                        className="input"
                        type="number"
                        style={{ width: 90 }}
                        value={v}
                        onChange={(e) => setBrScoring((prev) => ({ ...prev, [k]: Number(e.target.value) || 0 }))}
                      />
                    </div>
                  ))}
                </div>
              </div>
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>Categorization Rules (JSON)</h3>
              <textarea
                className="input"
                rows={6}
                style={{ fontFamily: "monospace", width: "100%" }}
                value={brCatRules}
                onChange={(e) => setBrCatRules(e.target.value)}
              />
            </div>

            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>Evaluation History</h3>
              <table className="table">
                <thead><tr><th>Run ID</th><th>Version</th><th>Passed</th><th>Score</th><th>Status</th></tr></thead>
                <tbody>
                  {(brData?.evaluations || []).map((r: any) => (
                    <tr key={r.run_id}>
                      <td>{r.run_id}</td>
                      <td>{r.version}</td>
                      <td>{r.passed_cases}/{r.total_cases}</td>
                      <td>{Math.round(Number(r.score || 0) * 100)}%</td>
                      <td style={{ color: r.status === "passed" ? "#4ade80" : "#f87171" }}>{r.status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {active === "collaboration" && (
          <div style={{ display: "grid", gap: 16 }}>
            <div className="card" style={{ display: "grid", gap: 10 }}>
              <h2 style={{ margin: 0, fontSize: 18 }}>Agent Collaboration Center (13 Agents)</h2>
              <div style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "center", fontSize: 13 }}>
                <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  <input type="checkbox" checked={Boolean(collabCfg.enabled)} onChange={(e) => setCollabCfg({ ...collabCfg, enabled: e.target.checked })} />
                  Collaboration Enabled
                </label>
                <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  Max Depth:
                  <input className="input" type="number" style={{ width: 64 }} value={collabCfg.max_delegation_depth ?? 3} onChange={(e) => setCollabCfg({ ...collabCfg, max_delegation_depth: Number(e.target.value) || 3 })} />
                </label>
                <label style={{ display: "flex", gap: 6, alignItems: "center" }}>
                  Timeout (s):
                  <input className="input" type="number" style={{ width: 72 }} value={collabCfg.timeout_sec ?? 30} onChange={(e) => setCollabCfg({ ...collabCfg, timeout_sec: Number(e.target.value) || 30 })} />
                </label>
                <button className="btn" onClick={async () => { await api("/api/admin/collaboration/config", { method: "PUT", body: JSON.stringify(collabCfg) }); setStatusMsg("Collaboration policy saved."); }}>Save Policy</button>
              </div>
            </div>
            <div className="card">
              <h3 style={{ marginTop: 0, fontSize: 15 }}>13-Agent Capability & Assistance Matrix</h3>
              <table className="table">
                <thead><tr><th>Agent</th><th>Capabilities</th><th>Can Request From</th><th>Permissions</th></tr></thead>
                <tbody>
                  {Object.entries(collabMatrix).map(([aid, spec]: [string, any]) => (
                    <tr key={aid}>
                      <td style={{ fontWeight: 600 }}>{aid}</td>
                      <td style={{ fontSize: 12 }}>{(spec.capabilities || []).join(", ")}</td>
                      <td style={{ fontSize: 12 }}>{(spec.can_request_from || []).join(", ")}</td>
                      <td style={{ fontSize: 12 }}>{(spec.requires_permission || []).join(", ") || "none"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {active === "security" && (
          <div className="card" style={{ display: "grid", gap: 10 }}>
            <div style={{ display: "flex", gap: 8 }}>
              <input className="input" placeholder="Revoke token JTI..." value={revokeJti} onChange={(e) => setRevokeJti(e.target.value)} />
              <button className="btn-danger" onClick={async () => { await api("/api/admin/tokens/revoke", { method: "POST", body: JSON.stringify({ jti: revokeJti }) }); setRevokeJti(""); await loadSection("security"); }}>Revoke Token</button>
            </div>
            <table className="table"><thead><tr><th>ID</th><th>Actor</th><th>Action</th><th>Resource</th><th>Tenant</th></tr></thead><tbody>{auditLogs.map((l) => <tr key={l.log_id}><td>{l.log_id}</td><td>{l.actor_type}:{l.actor_id}</td><td>{l.action}</td><td>{l.resource_type}</td><td>{l.tenant_id || "global"}</td></tr>)}</tbody></table>
          </div>
        )}
      </main>
    </div>
  );
}
