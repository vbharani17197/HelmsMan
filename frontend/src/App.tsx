import { useEffect, useState, useCallback } from "react";
import {
  api,
  type Project,
  type AnalysisResponse,
  type Deployment,
  type CommandResult,
} from "./api/client";

function riskChip(risk?: string | null) {
  const map: Record<string, string> = { low: "green", medium: "amber", high: "violet" };
  return <span className={`chip ${map[risk || "low"] || "cyan"}`}>risk:{risk || "low"}</span>;
}

function statusChip(status: string) {
  const map: Record<string, string> = {
    healthy: "green", running: "cyan", failed: "red", unhealthy: "red",
    rolled_back: "violet", building: "amber", deploying: "amber", stopped: "red",
  };
  return <span className={`chip ${map[status] || "cyan"}`}>{status}</span>;
}

export default function App() {
  const [projects, setProjects] = useState<Project[]>([]);
  const [active, setActive] = useState<Project | null>(null);
  const [analysis, setAnalysis] = useState<AnalysisResponse | null>(null);
  const [deployments, setDeployments] = useState<Deployment[]>([]);
  const [events, setEvents] = useState<any[]>([]);
  const [cmd, setCmd] = useState("");
  const [busy, setBusy] = useState(false);
  const [pending, setPending] = useState<CommandResult | null>(null);
  const [error, setError] = useState<string | null>(null);

  // add-project form
  const [showAdd, setShowAdd] = useState(false);
  const [form, setForm] = useState({ name: "", source_type: "github", source_ref: "" });
  const [aiEngine, setAiEngine] = useState<string>("");
  const [strategy, setStrategy] = useState<string>("");

  const loadProjects = useCallback(async () => {
    try { setProjects(await api.listProjects()); } catch (e: any) { setError(e.message); }
  }, []);

  useEffect(() => { loadProjects(); }, [loadProjects]);
  useEffect(() => { api.aiStatus().then((s) => setAiEngine(s.engine)).catch(() => {}); }, []);

  const selectProject = useCallback(async (p: Project) => {
    setActive(p); setAnalysis(null); setEvents([]); setError(null); setPending(null);
    try {
      setAnalysis(await api.getAnalysis(p.id));
      const deps = await api.listDeployments(p.id);
      setDeployments(deps);
      if (deps[0]) setEvents(await api.events(deps[0].id));
    } catch (e: any) { setError(e.message); }
  }, []);

  const refreshDeployments = useCallback(async (p: Project) => {
    const deps = await api.listDeployments(p.id);
    setDeployments(deps);
    if (deps[0]) setEvents(await api.events(deps[0].id));
  }, []);

  const runCommand = useCallback(
    async (confirm = false) => {
      if (!active) { setError("Select a project first."); return; }
      const text = pending ? cmd : cmd.trim();
      if (!text) return;
      setBusy(true); setError(null);
      try {
        const res = await api.command({ project_id: active.id, text }, confirm);
        if (res.requires_confirmation && !confirm) {
          setPending(res);
        } else {
          setPending(null); setCmd("");
          await refreshDeployments(active);
        }
      } catch (e: any) { setError(e.message); }
      finally { setBusy(false); }
    },
    [active, cmd, pending, refreshDeployments]
  );

  const deploy = useCallback(
    async (confirm = false) => {
      if (!active) return;
      setBusy(true); setError(null);
      try {
        const res = await api.deploy(active.id, confirm, strategy || undefined);
        if (res.requires_confirmation && !confirm) {
          setPending({
            intent: "deploy", parameters: {}, summary: res.plan?.summary || "Deploy",
            requires_confirmation: true, risk: res.risk, result: res,
          } as CommandResult);
        } else { setPending(null); await refreshDeployments(active); }
      } catch (e: any) { setError(e.message); }
      finally { setBusy(false); }
    },
    [active, refreshDeployments, strategy]
  );

  const generateTerraform = useCallback(async () => {
    if (!active) return;
    setBusy(true); setError(null);
    try {
      const r = await api.generateTerraform(active.id);
      setError(null);
      alert(`Terraform generated:\n${(r.files || []).join("\n")}`);
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }, [active]);

  const rollback = useCallback(async () => {
    if (!active) return;
    setBusy(true); setError(null);
    try { await api.rollback(active.id); await refreshDeployments(active); }
    catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }, [active, refreshDeployments]);

  const addProject = useCallback(async () => {
    setBusy(true); setError(null);
    try {
      const p = await api.createProject(form);
      setShowAdd(false); setForm({ name: "", source_type: "github", source_ref: "" });
      await loadProjects(); await selectProject(p);
    } catch (e: any) { setError(e.message); }
    finally { setBusy(false); }
  }, [form, loadProjects, selectProject]);

  const a = analysis?.result || {};

  return (
    <div className="app">
      <aside className="rail">
        <div className="brand">
          <h1>Helmsman</h1>
          <div className="tag">deployment control plane</div>
          {aiEngine && (
            <div className="tag" style={{ color: "var(--amber)", marginTop: 6 }}>
              nlu · {aiEngine}
            </div>
          )}
        </div>
        <div className="rail-section">
          <h2>Projects</h2>
          {projects.length === 0 && <div className="empty">No projects yet.</div>}
          {projects.map((p) => (
            <div
              key={p.id}
              className={`proj ${active?.id === p.id ? "active" : ""}`}
              onClick={() => selectProject(p)}
            >
              <div className="name">{p.name}</div>
              <div className="meta">
                {p.source_type} · {p.trusted ? "trusted" : "untrusted"}
              </div>
            </div>
          ))}
          <button className="btn" style={{ width: "100%", marginTop: 8 }}
            onClick={() => setShowAdd((s) => !s)}>
            {showAdd ? "cancel" : "+ add project"}
          </button>
          {showAdd && (
            <div className="add-form" style={{ marginTop: 10 }}>
              <input placeholder="name" value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })} />
              <select value={form.source_type}
                onChange={(e) => setForm({ ...form, source_type: e.target.value })}>
                <option value="github">github</option>
                <option value="gitlab">gitlab</option>
                <option value="bitbucket">bitbucket</option>
                <option value="local">local path</option>
              </select>
              <input placeholder="repo url or local path" value={form.source_ref}
                onChange={(e) => setForm({ ...form, source_ref: e.target.value })} />
              <button className="btn primary" disabled={busy} onClick={addProject}>
                analyze &amp; add
              </button>
            </div>
          )}
        </div>
      </aside>

      <main className="main">
        {error && (
          <div className="banner" style={{ borderColor: "var(--red)", background: "rgba(248,113,113,.08)" }}>
            <span>{error}</span>
            <button className="btn" onClick={() => setError(null)}>dismiss</button>
          </div>
        )}

        {!active && (
          <div className="panel">
            <h3>Get started</h3>
            <div className="empty">
              Add a repository on the left. Helmsman analyzes it, generates a
              deployment plan, and deploys on your approval.
            </div>
          </div>
        )}

        {active && (
          <>
            <div className="panel">
              <h3>Command</h3>
              <div className="cmd">
                <input
                  placeholder='e.g. "deploy this project", "rollback the last deployment"'
                  value={cmd}
                  onChange={(e) => setCmd(e.target.value)}
                  onKeyDown={(e) => e.key === "Enter" && runCommand(false)}
                />
                <button className="btn primary" disabled={busy} onClick={() => runCommand(false)}>
                  run
                </button>
              </div>
              {pending && (
                <div className="banner" style={{ marginTop: 12 }}>
                  <span>{pending.summary} {riskChip(pending.risk)}</span>
                  <span style={{ display: "flex", gap: 8 }}>
                    <button className="btn primary" onClick={() => runCommand(true)}>confirm</button>
                    <button className="btn" onClick={() => setPending(null)}>cancel</button>
                  </span>
                </div>
              )}
              <div className="actions" style={{ marginTop: 12 }}>
                <select
                  className="btn"
                  value={strategy}
                  onChange={(e) => setStrategy(e.target.value)}
                  title="Deployment strategy"
                >
                  <option value="">auto strategy</option>
                  <option value="docker">docker</option>
                  <option value="compose">compose</option>
                  <option value="vps">vps</option>
                  <option value="kubernetes">kubernetes</option>
                </select>
                <button className="btn primary" disabled={busy} onClick={() => deploy(false)}>deploy</button>
                <button className="btn ghost-danger" disabled={busy} onClick={rollback}>rollback</button>
                <button className="btn" disabled={busy} onClick={generateTerraform}>generate terraform</button>
              </div>
            </div>

            <div className="panel">
              <h3>Analysis · {analysis?.summary || "—"}</h3>
              <div className="grid">
                <Kv k="language" v={a.language} />
                <Kv k="framework" v={a.framework} />
                <Kv k="runtime" v={a.runtime} />
                <Kv k="package mgr" v={a.package_manager} />
                <Kv k="ports" v={(a.exposed_ports || []).join(", ")} />
                <Kv k="dockerfile" v={a.has_dockerfile ? "present" : "generate"} />
                <Kv k="compose" v={a.has_compose ? "present" : "generate"} />
                <Kv k="confidence" v={a.confidence != null ? `${Math.round(a.confidence * 100)}%` : "—"} />
              </div>
              {(a.databases || []).length > 0 && (
                <div style={{ marginTop: 12, display: "flex", gap: 8, flexWrap: "wrap" }}>
                  {a.databases.map((d: any, i: number) => (
                    <span key={i} className="chip cyan">{d.kind}</span>
                  ))}
                </div>
              )}
              {(a.env_vars || []).length > 0 && (
                <div style={{ marginTop: 10 }} className="empty">
                  env vars detected: {a.env_vars.join("  ·  ")}
                </div>
              )}
            </div>

            <div className="panel">
              <h3>Deployment timeline</h3>
              {deployments.length === 0 && <div className="empty">No deployments yet.</div>}
              <div className="timeline">
                {deployments.map((d) => (
                  <div key={d.id}
                    className={`node ${d.status} ${d.is_active ? "active-rev" : ""}`}>
                    <div className="row">
                      <span className="id">#{d.id}</span>
                      {statusChip(d.status)}
                      <span className="chip cyan">{d.strategy || "—"}</span>
                      {riskChip(d.risk)}
                      {d.is_active && <span className="chip amber">active</span>}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="panel">
              <h3>Recent events</h3>
              {events.length === 0 && <div className="empty">No events for the latest deployment.</div>}
              {events.length > 0 && (
                <div className="log">
                  {events.map((e, i) => (
                    <div key={i} className={`lvl-${e.level}`}>
                      [{e.level}] {e.message}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </>
        )}
      </main>
    </div>
  );
}

function Kv({ k, v }: { k: string; v: any }) {
  return (
    <div className="kv">
      <div className="k">{k}</div>
      <div className="v">{v == null || v === "" ? "—" : String(v)}</div>
    </div>
  );
}
