import { Suspense, lazy, useCallback, useEffect, useState } from "react"
import { api, paths, peek, setCsrf } from "./api"
import { Icon, KindMark } from "./components"
import Access from "./pages/Access"
import Activity from "./pages/Activity"
import Connect from "./pages/Connect"
import Links from "./pages/Links"
import Login from "./pages/Login"
import Models from "./pages/Models"
import Overview from "./pages/Overview"
import Recommendations from "./pages/Recommendations"
import Search from "./pages/Search"
import Service from "./pages/Service"
import Services from "./pages/Services"

const loadMap = () => import("./pages/Map")
const MapPage = lazy(loadMap)

// What each page reads first. Fetching it on hover, and once while the browser is idle,
// means a page usually opens with data already in hand and refreshes it in the background.
const PREFETCH = {
  home: () => api.overview(),
  services: () => api.listServices(),
  map: () => Promise.all([loadMap(), api.topology()]),
  recommendations: () => api.recommendations({}),
  links: () => api.listLinks(false),
  activity: () => api.activity({ limit: 300 }),
  connect: () => api.connect(),
}
const prefetch = (name) => PREFETCH[name]?.().catch(() => {})
const idle = window.requestIdleCallback || ((work) => setTimeout(work, 300))
const SIGNED_IN = "intelligentflow:signed-in"

function readRoute() {
  const [hash, search = ""] = (window.location.hash.replace(/^#/, "") || "/").split("?")
  const params = Object.fromEntries(new URLSearchParams(search))
  const service = hash.match(/^\/services\/([^/]+)$/)
  if (service) return { name: "service", id: decodeURIComponent(service[1]), params }
  const simple = hash.match(/^\/(services|search|map|recommendations|links|activity|models|connect|access)$/)
  if (simple) return { name: simple[1], params }
  return { name: "home", params }
}

export default function App() {
  const [session, setSession] = useState(null)

  const adopt = useCallback((reply) => {
    setCsrf(reply?.csrf)
    setSession(reply)
    if (reply?.user || reply?.auth === false) localStorage.setItem(SIGNED_IN, "1")
    else localStorage.removeItem(SIGNED_IN)
  }, [])

  useEffect(() => {
    if (localStorage.getItem(SIGNED_IN)) {
      api.overview().catch(() => {})
      api.listServices().catch(() => {})
    }
    api
      .session()
      .then(adopt)
      .catch(() => adopt({ auth: true, user: null }))
    const signedOut = () => adopt({ auth: true, user: null })
    window.addEventListener("intelligentflow:signed-out", signedOut)
    return () => window.removeEventListener("intelligentflow:signed-out", signedOut)
  }, [adopt])

  if (session === null) return null
  if (session.auth && !session.user) return <Login onSignedIn={adopt} />
  return <Workspace user={session.user} auth={session.auth} onSignOut={() => api.logout().finally(() => adopt({ auth: true, user: null }))} />
}

function Workspace({ user, auth, onSignOut }) {
  const [route, setRoute] = useState(readRoute)
  const [services, setServices] = useState(() => peek(paths.services)?.services || [])
  const [query, setQuery] = useState("")
  const admin = user.roles.includes("admin")

  const refresh = useCallback(() => {
    api
      .listServices()
      .then((result) => setServices(result.services))
      .catch(() => {})
  }, [])

  useEffect(() => {
    refresh()
    idle(() => Object.keys(PREFETCH).forEach(prefetch))
    const onChange = () => setRoute(readRoute())
    window.addEventListener("hashchange", onChange)
    return () => window.removeEventListener("hashchange", onChange)
  }, [refresh])

  const main = [
    ["home", "", "home", "Overview"],
    ["services", "services", "server", "Services"],
    ["map", "map", "map", "Map"],
    ["recommendations", "recommendations", "sparkle", "Recommendations"],
    ["links", "links", "link", "Links"],
    ["activity", "activity", "activity", "Activity"],
  ]
  const foot = [
    admin ? ["models", "cpu", "Models"] : null,
    ["connect", "plug", "API & MCP"],
    ["access", "gear", "Access"],
  ].filter(Boolean)

  const onSearch = (event) => {
    event.preventDefault()
    window.location.hash = `#/search?q=${encodeURIComponent(query.trim())}`
  }

  return (
    <div className="app">
      <aside className="sidebar">
        <a className="brand" href="#/">
          <img className="logo" src="favicon.svg" alt="" />
          IntelligentFlow
        </a>
        <form className="find" role="search" onSubmit={onSearch}>
          <Icon name="search" size={14} />
          <input
            value={query}
            onChange={(event) => setQuery(event.target.value)}
            placeholder="Find a tool, data, service…"
            aria-label="Search everything"
          />
        </form>
        <nav aria-label="Main">
          {main.map(([name, hash, icon, label]) => (
            <a key={name} href={`#/${hash}`} aria-current={route.name === name ? "page" : undefined} onMouseEnter={() => prefetch(name)} onFocus={() => prefetch(name)}>
              <Icon name={icon} size={15} />
              <span>{label}</span>
            </a>
          ))}
        </nav>
        <p className="label">Services</p>
        <nav className="flow-list" aria-label="Services">
          {services.map((item) => (
            <a
              key={item.id}
              href={`#/services/${item.id}`}
              aria-current={route.name === "service" && route.id === item.id ? "page" : undefined}
              title={item.base_url}
              onMouseEnter={() => api.getService(item.id).catch(() => {})}
            >
              <KindMark kind={item.kind} size={18} />
              <span>{item.name}</span>
              <i className={`dot ${item.status}`} title={item.status} />
            </a>
          ))}
          {services.length === 0 ? <p className="muted small-note">None yet</p> : null}
        </nav>
        <nav className="foot" aria-label="Settings">
          {foot.map(([name, icon, label]) => (
            <a key={name} href={`#/${name}`} aria-current={route.name === name ? "page" : undefined} onMouseEnter={() => prefetch(name)} onFocus={() => prefetch(name)}>
              <Icon name={icon} size={15} />
              <span>{label}</span>
            </a>
          ))}
          {auth ? (
            <button type="button" className="signout" onClick={onSignOut} title="Sign out">
              <span>{user.username}</span>
              <small>Sign out</small>
            </button>
          ) : null}
        </nav>
      </aside>
      <div className="stage">
        <div className="page">
          {route.name === "home" ? <Overview admin={admin} onChange={refresh} /> : null}
          {route.name === "services" ? <Services admin={admin} services={services} onChange={refresh} /> : null}
          {route.name === "service" ? <Service key={route.id} id={route.id} admin={admin} onChange={refresh} /> : null}
          {route.name === "search" ? <Search key={route.params.q || ""} initial={route.params.q || ""} /> : null}
          {route.name === "map" ? (
            <Suspense fallback={<p className="muted">Loading…</p>}>
              <MapPage />
            </Suspense>
          ) : null}
          {route.name === "recommendations" ? <Recommendations admin={admin} onChange={refresh} /> : null}
          {route.name === "links" ? <Links admin={admin} /> : null}
          {route.name === "activity" ? <Activity /> : null}
          {route.name === "models" && admin ? <Models /> : null}
          {route.name === "connect" ? <Connect /> : null}
          {route.name === "access" ? <Access user={user} /> : null}
        </div>
      </div>
    </div>
  )
}
