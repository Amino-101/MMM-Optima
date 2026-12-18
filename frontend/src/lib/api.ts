import axios from 'axios'

export const api = axios.create({
  baseURL: '/api/v1',
  headers: { 'Content-Type': 'application/json' },
  timeout: 15_000,
})

api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token')
  if (token) config.headers.Authorization = `Bearer ${token}`
  return config
})

api.interceptors.response.use(
  (res) => res,
  (err) => {
    if (
      err.response?.status === 401 &&
      !window.location.pathname.startsWith('/login') &&
      !window.location.pathname.startsWith('/register')
    ) {
      localStorage.removeItem('token')
      window.location.href = '/login'
    }
    return Promise.reject(err)
  }
)

// Auth
export const authApi = {
  login: (email: string, password: string) =>
    api.post('/auth/login', { email, password }),
  register: (data: { email: string; username: string; password: string; full_name?: string }) =>
    api.post('/auth/register', data),
  me: () => api.get('/auth/me'),
  updateProfile: (data: { full_name?: string; email?: string }) =>
    api.put('/auth/me', data),
  changePassword: (data: { current_password: string; new_password: string }) =>
    api.post('/auth/password', data),
}

// Projects — no trailing slashes (FastAPI redirects them, losing auth headers)
export const projectsApi = {
  list: () => api.get('/projects'),
  create: (data: { name: string; description?: string }) => api.post('/projects', data),
  get: (id: string) => api.get(`/projects/${id}`),
  update: (id: string, data: Partial<{ name: string; description: string }>) =>
    api.put(`/projects/${id}`, data),
  delete: (id: string) => api.delete(`/projects/${id}`),
}

// Datasets
export const datasetsApi = {
  list: (projectId: string) => api.get(`/projects/${projectId}/datasets`),
  // The mapping rides in the form body, not the query string: a real mapping
  // with a channel per column is a JSON blob that does not belong in a URL.
  import: (projectId: string, formData: FormData) =>
    api.post(`/projects/${projectId}/import`, formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
    }),
  // Describe a source's columns before importing, so the mapping can be built
  // by picking rather than typed as JSON.
  inspect: (formData: FormData) =>
    api.post('/datasets/inspect', formData, {
      headers: { 'Content-Type': 'multipart/form-data' },
      timeout: 60_000,
    }),
  // Generic over provider — the server fetches the bytes itself, so this
  // outlives the 15s default: a BigQuery query is allowed 120s backend-side
  // and would otherwise be aborted here first.
  importFromProvider: (provider: string, projectId: string, data: object) =>
    api.post(`/projects/${projectId}/import/provider/${provider}`, data, { timeout: 120_000 }),
  dummy: (projectId: string, data: object) =>
    api.post(`/projects/${projectId}/dummy`, data),
  get: (id: string) => api.get(`/datasets/${id}`),
  delete: (id: string) => api.delete(`/datasets/${id}`),
  validate: (id: string) => api.get(`/datasets/${id}/validate`),
  stats: (id: string) => api.get(`/datasets/${id}/stats`),
  visualize: (id: string) => api.get(`/datasets/${id}/visualize`, { params: { axes: 'time' } }),
  channels: (id: string) => api.get(`/datasets/${id}/channels`),
  groups: (id: string) => api.get(`/datasets/${id}/groups`),
  createGroup: (id: string, data: object) => api.post(`/datasets/${id}/groups`, data),
  enrich: (id: string, data: object) => api.post(`/datasets/${id}/enrich`, data),
  // The transform catalog is fetched, not hardcoded: a transform added to the
  // backend registry appears in the picker with working controls and its own
  // guidance, with no change here.
  transformations: () => api.get('/transformations'),
  previewTransform: (id: string, data: object) =>
    api.post(`/datasets/${id}/transform/preview`, data),
  appendKpi: (id: string, file: File) => {
    const fd = new FormData(); fd.append('file', file)
    return api.post(`/datasets/${id}/kpi`, fd, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  appendControls: (id: string, file: File) => {
    const fd = new FormData(); fd.append('file', file)
    return api.post(`/datasets/${id}/controls`, fd, { headers: { 'Content-Type': 'multipart/form-data' } })
  },
  export: (id: string, fmt: 'csv' | 'json' = 'csv') =>
    api.get(`/datasets/${id}/export`, { params: { fmt }, responseType: fmt === 'csv' ? 'blob' : 'json' }),
}

// Channels
export const channelsApi = {
  list: (datasetId: string) => api.get(`/channels?dataset_id=${datasetId}`),
  create: (data: object) => api.post('/channels', data),
  get: (id: string) => api.get(`/channels/${id}`),
  update: (id: string, data: object) => api.put(`/channels/${id}`, data),
  delete: (id: string) => api.delete(`/channels/${id}`),
  toggleActive: (id: string, isActive: boolean) =>
    api.patch(`/channels/${id}/active`, null, { params: { is_active: isActive } }),
}

// MMM Runs
export const runsApi = {
  list: (projectId: string) => api.get(`/projects/${projectId}/runs`),
  create: (projectId: string, data: {
    name: string
    dataset_id?: string
    auto_fit?: boolean
    config?: {
      profile?: string
      mcmc?: { num_chains?: number; num_samples?: number; num_warmup?: number; target_accept_prob?: number; max_tree_depth?: number; seed?: number }
      channel_priors?: Record<string, {
        adstock?: { alpha?: number; max_lag?: number }
        saturation?: { ec?: number; slope?: number }
        roi_prior_mean?: number
        roi_prior_std?: number
        include?: boolean
      }>
      default_channel_prior?: {
        adstock?: { alpha?: number; max_lag?: number }
        saturation?: { ec?: number; slope?: number }
        roi_prior_mean?: number
        roi_prior_std?: number
        include?: boolean
      }
      baseline_prior_std?: number
      trend_prior_std?: number
    }
  }) => api.post(`/projects/${projectId}/runs`, data),
  get: (id: string) => api.get(`/runs/${id}`),
  delete: (id: string) => api.delete(`/runs/${id}`),
  fit: (id: string) => api.post(`/runs/${id}/fit`),
  iterate: (id: string, data: { config?: object; dataset_id?: string }) =>
    api.put(`/runs/${id}`, data),
  contributions: (id: string) => api.get(`/runs/${id}/contributions`),
  responseCurves: (id: string) => api.get(`/runs/${id}/response-curves`),
  roiSummary: (id: string) => api.get(`/runs/${id}/results`),
}

// Forecasting
export const forecastingApi = {
  createScenario: (runId: string, data: object) =>
    api.post(`/runs/${runId}/scenarios`, data),
  listScenarios: (runId: string) => api.get(`/runs/${runId}/scenarios`),
  getScenario: (scenarioId: string) => api.get(`/scenarios/${scenarioId}`),
  deleteScenario: (scenarioId: string) => api.delete(`/scenarios/${scenarioId}`),
  compareScenarios: (runId: string, scenarioIds: string[]) =>
    api.post(`/runs/${runId}/scenarios/compare`, { scenario_ids: scenarioIds }),
  optimize: (runId: string, data: object) =>
    api.post(`/runs/${runId}/optimize`, data),
}

// Third-party integrations — generic over provider (see
// app/services/integrations/registry.py); adding Snowflake/Databricks/S3
// later needs no new methods here.
export const integrationsApi = {
  list: () => api.get('/integrations'),
  connect: (provider: string) => api.get(`/integrations/${provider}/connect`),
  connectWithCredentials: (provider: string, fields: Record<string, string>) =>
    api.post(`/integrations/${provider}/credentials`, fields),
  disconnect: (provider: string) => api.delete(`/integrations/${provider}`),
  // Importable resources (Drive files, BigQuery tables, ...). `project` is a
  // provider-specific scope; omitted, the server uses the connection's own
  // stored default. Generous timeout because listing can walk a hierarchy
  // (BigQuery enumerates tables per dataset).
  inspectResource: (provider: string, data: { resource_id?: string; options?: object }) =>
    api.post(`/integrations/${provider}/inspect`, data, { timeout: 120_000 }),
  listResources: (provider: string, params?: { search?: string; project?: string }) =>
    api.get(`/integrations/${provider}/resources`, {
      params: {
        ...(params?.search ? { search: params.search } : {}),
        ...(params?.project ? { project: params.project } : {}),
      },
      timeout: 60_000,
    }),
}
