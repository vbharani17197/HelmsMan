// Thin typed client over the platform API. All calls hit the same origin
// (/api is proxied to the backend in dev and via the compose network in prod).

const BASE = "/api";

async function req<T>(path: string, opts: RequestInit = {}): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    headers: { "Content-Type": "application/json" },
    ...opts,
  });
  if (!res.ok) {
    const text = await res.text();
    throw new Error(text || `Request failed (${res.status})`);
  }
  return res.json() as Promise<T>;
}

export interface Project {
  id: number;
  name: string;
  source_type: string;
  source_ref: string;
  trusted: boolean;
}

export interface AnalysisResponse {
  result: Record<string, any>;
  summary: string;
}

export interface Deployment {
  id: number;
  project_id: number;
  status: string;
  strategy: string | null;
  risk: string | null;
  is_active: boolean;
}

export interface CommandResult {
  intent: string;
  parameters: Record<string, any>;
  summary: string;
  requires_confirmation: boolean;
  risk: string;
  result: Record<string, any>;
}

export const api = {
  listProjects: () => req<Project[]>("/projects"),
  createProject: (body: { name: string; source_type: string; source_ref: string }) =>
    req<Project>("/projects", { method: "POST", body: JSON.stringify(body) }),
  getAnalysis: (id: number) => req<AnalysisResponse>(`/projects/${id}/analysis`),
  getPlan: (id: number, target?: string) =>
    req<any>(`/projects/${id}/plan${target ? `?target=${target}` : ""}`, { method: "POST" }),
  deploy: (id: number, confirm = false, target?: string) =>
    req<any>(
      `/projects/${id}/deploy?confirm=${confirm}${target ? `&target=${target}` : ""}`,
      { method: "POST" }
    ),
  rollback: (id: number) => req<any>(`/projects/${id}/rollback`, { method: "POST" }),
  generateTerraform: (id: number) =>
    req<any>(`/projects/${id}/terraform`, { method: "POST" }),
  scale: (id: number, replicas: number) =>
    req<any>(`/projects/${id}/scale?replicas=${replicas}`, { method: "POST" }),
  aiStatus: () => req<{ engine: string }>("/ai/status"),
  listDeployments: (id: number) => req<Deployment[]>(`/projects/${id}/deployments`),
  events: (deploymentId: number) => req<any[]>(`/deployments/${deploymentId}/events`),
  command: (body: { project_id: number | null; text: string }, confirm = false) =>
    req<CommandResult>(`/command?confirm=${confirm}`, {
      method: "POST",
      body: JSON.stringify(body),
    }),
};
