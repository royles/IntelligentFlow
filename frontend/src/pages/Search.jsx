import { useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { CAPABILITY_LABELS, Copy, Icon, KindMark, OpenLink, Status } from "../components"

const TYPES = [
  ["", "Everything"],
  ["capability", "Capabilities"],
  ["tool", "MCP tools"],
  ["resource", "Data & documents"],
  ["service", "Services"],
]

const TYPE_ICON = { service: "server", capability: "sparkle", tool: "wrench", resource: "list" }

export default function Search({ initial }) {
  const [query, setQuery] = useState(initial)
  const [type, setType] = useState("")
  const [result, setResult] = useState(null)
  const [error, setError] = useState("")
  const [capabilities, setCapabilities] = useState(() => peek(paths.capabilities)?.capabilities || [])

  useEffect(() => {
    api.capabilities().then((reply) => setCapabilities(reply.capabilities)).catch(() => {})
  }, [])

  useEffect(() => {
    const timer = setTimeout(() => {
      api
        .search(query, type)
        .then(setResult)
        .catch((exc) => setError(exc.message))
    }, 150)
    return () => clearTimeout(timer)
  }, [query, type])

  return (
    <main className="workspace">
      <div className="section-head">
        <h1>Find</h1>
        <p>Search every registered service's capabilities, MCP tools, knowledge bases, data sources and flows in one place.</p>
      </div>
      <div className="search-bar">
        <Icon name="search" size={18} />
        <input autoFocus value={query} onChange={(event) => setQuery(event.target.value)} placeholder="e.g. revenue chart, HR policy, run a flow" />
      </div>
      <div className="chips">
        {TYPES.map(([value, label]) => (
          <button key={value} type="button" className={`chip ${type === value ? "on" : ""}`} onClick={() => setType(value)}>
            {label}
          </button>
        ))}
      </div>
      {error ? <p className="banner">{error}</p> : null}
      {!query ? (
        <section className="panel">
          <h2>Browse by capability</h2>
          <div className="cap-browse">
            {capabilities
              .filter((cap) => cap.group !== "Needs")
              .map((cap) => (
                <button key={cap.id} type="button" className="cap-tile" onClick={() => setQuery(cap.label)}>
                  <strong>{cap.label}</strong>
                  <small>{cap.help}</small>
                  <span className={cap.services.length ? "ok-text" : "muted"}>
                    {cap.services.length ? cap.services.map((svc) => svc.name).join(", ") : "No service yet"}
                  </span>
                </button>
              ))}
          </div>
        </section>
      ) : null}
      {result && query ? <p className="muted tiny">{result.total} result(s)</p> : null}
      <ul className="results">
        {(query ? result?.results || [] : []).map((item) => (
          <li key={item.id} className="result-item">
            <span className={`type-icon ${item.type}`}>
              <Icon name={TYPE_ICON[item.type]} size={15} />
            </span>
            <div>
              <p className="result-title">
                <strong>{item.name}</strong> <span className="badge">{item.type === "resource" ? item.use.kind.replace(/_/g, " ") : item.type}</span>
              </p>
              {item.description ? <p className="hint">{item.description}</p> : null}
              <p className="result-where">
                <a href={`#/services/${item.service_id}`}>{item.service}</a> <Status value={item.status} />{" "}
                <OpenLink className="tiny" href={item.open_url}>
                  {item.type === "service" ? `Open ${item.service}` : `Open in ${item.service}`}
                </OpenLink>
                {item.use.mcp_url ? (
                  <>
                    {" "}
                    · <code>{item.use.mcp_url}</code> <Copy text={item.use.mcp_url} label="MCP URL" />
                  </>
                ) : null}
              </p>
              {item.type === "tool" && item.use.parameters?.length ? <p className="tiny mono">{item.use.tool}({item.use.parameters.join(", ")})</p> : null}
              {item.type === "capability" && item.use.tools?.length ? <p className="tiny mono">tools: {item.use.tools.join(", ")}</p> : null}
            </div>
          </li>
        ))}
        {query && result && result.results.length === 0 ? <li className="muted">Nothing matches. Try fewer words, or one of: {Object.values(CAPABILITY_LABELS).slice(0, 5).join(", ")}.</li> : null}
      </ul>
    </main>
  )
}
