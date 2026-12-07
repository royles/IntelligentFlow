let csrf = ""
export const setCsrf = (value) => {
  csrf = value || ""
}

async function request(path, options = {}) {
  const headers = { ...(options.headers || {}), "Content-Type": "application/json" }
  if (csrf && options.method && options.method !== "GET") headers["X-CSRF-Token"] = csrf
  const response = await fetch(path, { ...options, headers, credentials: "same-origin" })
  // A change makes any read already on its way out of date, so the next read starts afresh.
  if (options.method && options.method !== "GET") inflight.clear()
  if (response.status === 401 && !path.startsWith("/api/auth/")) {
    forget()
    window.dispatchEvent(new Event("intelligentflow:signed-out"))
  }
  if (response.status === 204) return null
  const text = await response.text()
  let body = null
  try {
    body = text ? JSON.parse(text) : null
  } catch {
    body = { detail: text.slice(0, 300) }
  }
  if (!response.ok) throw new Error(errorMessage(body, response.statusText))
  return body
}

function errorMessage(body, fallback) {
  if (!body) return fallback
  if (typeof body.detail === "string") return body.detail
  if (Array.isArray(body.detail)) return body.detail.map((item) => item.msg || String(item)).join(" ")
  return fallback
}

// Pages ask for the same data at once (the shell, the page and prefetches), so a GET already on
// its way is shared. The last reply to each GET is kept so a page can show it while it refreshes.
const inflight = new Map()
const recent = new Map()

function get(path) {
  if (inflight.has(path)) return inflight.get(path)
  const promise = request(path)
    .then((body) => {
      recent.set(path, body)
      return body
    })
    .finally(() => inflight.delete(path))
  inflight.set(path, promise)
  return promise
}

export const peek = (path) => recent.get(path)
export const forget = () => recent.clear()

const enc = encodeURIComponent
const query = (params) => {
  const clean = Object.fromEntries(Object.entries(params || {}).filter(([, value]) => value !== "" && value !== undefined && value !== null && value !== false))
  const text = new URLSearchParams(clean).toString()
  return text ? `?${text}` : ""
}

export const paths = {
  overview: "/api/overview",
  services: "/api/services",
  service: (id) => `/api/services/${enc(id)}`,
  recommendations: (params) => `/api/recommendations${query(params)}`,
  links: (includeRemoved) => `/api/links${query({ include_removed: includeRemoved })}`,
  topology: "/api/topology",
  activity: (params) => `/api/activity${query(params)}`,
  connect: "/api/connect",
  capabilities: "/api/capabilities",
  discover: "/api/discover",
}

const json = (method, payload) => ({ method, body: JSON.stringify(payload ?? {}) })

export const api = {
  health: () => request("/api/health"),
  overview: () => get(paths.overview),
  capabilities: () => get(paths.capabilities),
  search: (q, types) => request(`/api/search${query({ q, types })}`),
  topology: () => get(paths.topology),
  connect: () => get(paths.connect),
  activity: (params) => get(paths.activity(params)),

  listServices: () => get(paths.services),
  getService: (id) => get(paths.service(id)),
  inspectService: (payload) => request("/api/services/inspect", json("POST", payload)),
  createService: (payload) => request("/api/services", json("POST", payload)),
  updateService: (id, payload) => request(`/api/services/${enc(id)}`, json("PATCH", payload)),
  deleteService: (id) => request(`/api/services/${enc(id)}`, { method: "DELETE" }),
  probeService: (id) => request(`/api/services/${enc(id)}/probe`, { method: "POST" }),

  discoverStatus: () => get(paths.discover),
  discover: (payload) => request("/api/discover", json("POST", payload)),

  recommendations: (params) => get(paths.recommendations(params)),
  dismiss: (key) => request("/api/recommendations/dismiss", json("POST", { key })),
  restore: (key) => request("/api/recommendations/restore", json("POST", { key })),
  planLink: (payload) => request("/api/links/plan", json("POST", payload)),
  applyLink: (payload) => request("/api/links", json("POST", payload)),
  applyReady: (includeFlows) => request("/api/links/apply-ready", json("POST", { include_flows: includeFlows })),
  listLinks: (includeRemoved) => get(paths.links(includeRemoved)),
  checkLink: (id) => request(`/api/links/${enc(id)}/check`, { method: "POST" }),
  repairLink: (id) => request(`/api/links/${enc(id)}/repair`, { method: "POST" }),
  removeLink: (id) => request(`/api/links/${enc(id)}`, { method: "DELETE" }),
  blueprints: () => request("/api/blueprints"),
  reconcile: () => request("/api/reconcile", { method: "POST" }),

  getModels: () => request("/api/models"),
  saveModels: (payload) => request("/api/models", json("PUT", payload)),
  testModel: (role, settings) => request("/api/models/test", json("POST", { role, settings })),

  session: () => request("/api/auth/session"),
  login: (username, password) => request("/api/auth/login", json("POST", { username, password })),
  logout: () => request("/api/auth/logout", { method: "POST" }).finally(forget),
  changePassword: (current, next) => request("/api/auth/password", json("POST", { current, new: next })),
  users: () => request("/api/auth/users"),
  createUser: (payload) => request("/api/auth/users", json("POST", payload)),
  updateUser: (name, payload) => request(`/api/auth/users/${encodeURIComponent(name)}`, json("PATCH", payload)),
  deleteUser: (name) => request(`/api/auth/users/${encodeURIComponent(name)}`, { method: "DELETE" }),
  tokens: (all = false) => request(`/api/auth/tokens${all ? "?all=true" : ""}`),
  createToken: (payload) => request("/api/auth/tokens", json("POST", payload)),
  revokeToken: (id) => request(`/api/auth/tokens/${id}`, { method: "DELETE" }),
}
