import { useCallback, useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { CAPABILITY_LABELS, Capabilities, Copy, Field, Icon, KindMark, OpenLink, Status, ago } from "../components"

const PAGE_LABEL = { models: "Models", mcp_servers: "MCP servers", peers: "Other services", access: "Access" }

export default function Service({ id, admin, onChange }) {
  const [svc, setSvc] = useState(() => peek(paths.service(id)))
  const [error, setError] = useState("")
  const [busy, setBusy] = useState("")
  const [token, setToken] = useState("")
  const [name, setName] = useState("")

  const load = useCallback(() => {
    api
      .getService(id)
      .then((reply) => {
        setSvc(reply)
        setName(reply.name)
      })
      .catch((exc) => setError(exc.message))
  }, [id])

  useEffect(load, [load])

  const run = async (label, work) => {
    setBusy(label)
    setError("")
    try {
      await work()
      load()
      onChange()
    } catch (exc) {
      setError(exc.message)
    } finally {
      setBusy("")
    }
  }

  if (!svc) return <main className="workspace">{error ? <p className="banner">{error}</p> : <p className="muted">Loading…</p>}</main>
  const snap = svc.snapshot || {}
  const profile = snap.profile || {}
  const tools = snap.mcp?.tools || []
  const toolInfo = Object.fromEntries(tools.map((tool) => [tool.name, tool]))

  return (
    <main className="workspace">
      <p className="crumb">
        <a href="#/services">Services</a>
      </p>
      <div className="section-head row-between">
        <div className="title-with-mark">
          <KindMark kind={svc.kind} size={40} />
          <div>
            <h1>{svc.name}</h1>
            <p>
              <a href={svc.base_url} target="_blank" rel="noreferrer">
                {svc.base_url}
              </a>{" "}
              · <Status value={svc.status} title={svc.last_error || undefined} /> · checked {ago(svc.probed_at)}
              {svc.latency_ms ? ` in ${svc.latency_ms} ms` : ""}
            </p>
          </div>
        </div>
        <div className="toolbar">
          <OpenLink className="button-link" href={svc.open_url}>
            Open {svc.name}
          </OpenLink>
          {admin ? (
            <button type="button" className="secondary" disabled={Boolean(busy)} onClick={() => run("probe", () => api.probeService(id))}>
              <Icon name="refresh" size={14} /> {busy === "probe" ? "Checking…" : "Check now"}
            </button>
          ) : null}
        </div>
      </div>
      {error ? <p className="banner">{error}</p> : null}
      {svc.last_error ? <p className="banner warn">{svc.last_error}</p> : null}
      {profile.description ? <p className="lead-text">{profile.description}</p> : null}

      <div className="columns even">
        <section className="panel">
          <h2>What it offers</h2>
          {Object.keys(svc.ui || {}).length > 1 ? (
            <p className="page-links">
              Go to:{" "}
              {Object.entries(PAGE_LABEL)
                .filter(([key]) => svc.ui[key])
                .map(([key, label]) => (
                  <OpenLink key={key} href={svc.ui[key]}>
                    {label}
                  </OpenLink>
                ))}
            </p>
          ) : null}
          <p className="hint">
            {profile.source === "manifest" ? "From the service's own manifest." : profile.source === "built-in" ? "From IntelligentFlow's built-in profile for this app." : "Inferred from its tools."}
          </p>
          <ul className="cap-list">
            {(profile.provides || []).map((item) => (
              <li key={item.capability}>
                <strong>{CAPABILITY_LABELS[item.capability] || item.capability}</strong>
                <span className="tool-chips">
                  {(item.tools || []).map((tool) => (
                    <code key={tool} title={toolInfo[tool]?.description || ""}>
                      {tool}
                    </code>
                  ))}
                </span>
              </li>
            ))}
            {!profile.provides?.length ? <li className="muted">Nothing declared.</li> : null}
          </ul>
          <h3>What it needs</h3>
          <Capabilities items={svc.consumes} needs />
          {svc.mcp_url ? (
            <div className="endpoint">
              <span className="label-small">MCP endpoint</span>
              <code>{svc.mcp_url}</code>
              <Copy text={svc.mcp_url} />
            </div>
          ) : null}
        </section>

        <section className="panel">
          <h2>Hub access</h2>
          <p className={svc.access.admin ? "ok-text" : "warn-text"}>
            <Icon name={svc.access.admin ? "check" : "key"} size={14} /> {svc.access.detail || "Not checked yet."}
          </p>
          {admin ? (
            <form
              className="stack"
              onSubmit={(event) => {
                event.preventDefault()
                run("save", () => api.updateService(id, { token, name }).then(() => setToken("")))
              }}
            >
              <Field label="Name">
                <input value={name} onChange={(event) => setName(event.target.value)} />
              </Field>
              <Field
                label={svc.credential_set ? "Replace admin API token" : "Admin API token"}
                hint={`Make one on ${svc.name}'s Access page as an admin, with the api and mcp audiences. Stored on the hub's server, never shown again.`}
              >
                <input type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" placeholder={svc.credential_set ? "••••••••" : ""} />
              </Field>
              <div className="toolbar">
                <button type="submit" disabled={Boolean(busy)}>
                  {busy === "save" ? "Saving…" : "Save"}
                </button>
                {svc.credential_set ? (
                  <button type="button" className="ghost" disabled={Boolean(busy)} onClick={() => run("clear", () => api.updateService(id, { clear_token: true }))}>
                    Forget token
                  </button>
                ) : null}
                <button type="button" className="ghost" disabled={Boolean(busy)} onClick={() => run("toggle", () => api.updateService(id, { enabled: !svc.enabled }))}>
                  {svc.enabled ? "Turn off" : "Turn on"}
                </button>
                <span className="spacer" />
                <button
                  type="button"
                  className="danger"
                  disabled={Boolean(busy)}
                  onClick={() => {
                    if (window.confirm(`Remove ${svc.name} from the hub? This does not change the service itself.`)) {
                      run("delete", () => api.deleteService(id).then(() => (window.location.hash = "#/services")))
                    }
                  }}
                >
                  <Icon name="trash" size={14} /> Remove
                </button>
              </div>
            </form>
          ) : null}
          {Object.keys(snap.models || {}).length ? (
            <>
              <h3>Models</h3>
              <table className="grid">
                <tbody>
                  {Object.entries(snap.models).map(([role, value]) => (
                    <tr key={role}>
                      <th>{role}</th>
                      <td>{value.provider === "none" ? <span className="warn-text">none</span> : `${value.provider} ${value.model}`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </>
          ) : null}
        </section>
      </div>

      {Object.keys(snap.resources || {}).length ? (
        <section className="panel">
          <h2>Resources</h2>
          {Object.entries(snap.resources).map(([kind, items]) => (
            <div key={kind}>
              <h3>
                {kind.replace(/_/g, " ")} ({items.length})
              </h3>
              <ul className="resource-list">
                {items.map((item) => (
                  <li key={item.id}>
                    <strong>{item.name || item.id}</strong>
                    {item.visibility ? <span className="badge">{item.visibility}</span> : null}
                    {item.description ? <small>{item.description}</small> : null}
                    <OpenLink className="tiny" href={item.open_url}>
                      Open in {svc.name}
                    </OpenLink>
                  </li>
                ))}
                {items.length === 0 ? <li className="muted">None yet.</li> : null}
              </ul>
            </div>
          ))}
        </section>
      ) : null}

      <section className="panel">
        <h2>Links</h2>
        {svc.links.length === 0 ? <p className="muted">Not linked to anything yet. See <a href="#/recommendations">Recommendations</a>.</p> : null}
        <table className="grid">
          <tbody>
            {svc.links.map((link) => (
              <tr key={link.id}>
                <td>{link.kind.replace("_", " ")}</td>
                <td>
                  {link.provider} → {link.consumer}
                </td>
                <td>
                  <Status value={link.status} />
                </td>
                <td className="muted">{link.detail}</td>
                <td>
                  <OpenLink className="tiny" href={link.open_url}>
                    {link.open_label || "Go there now"}
                  </OpenLink>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </section>

      {tools.length ? (
        <details className="panel fold">
          <summary>
            <Icon name="chevronRight" size={16} />
            <h2>MCP tools ({tools.length})</h2>
            <span className="fold-meta">{snap.mcp.server_name} {snap.mcp.server_version}</span>
          </summary>
          <div className="fold-body">
            {snap.mcp.instructions ? <p className="hint">{snap.mcp.instructions}</p> : null}
            <table className="grid">
              <thead>
                <tr>
                  <th>Tool</th>
                  <th>Parameters</th>
                  <th>Description</th>
                </tr>
              </thead>
              <tbody>
                {tools.map((tool) => (
                  <tr key={tool.name}>
                    <td>
                      <code>{tool.name}</code>
                      {tool.annotations?.readOnlyHint ? <span className="badge">read only</span> : null}
                      {tool.annotations?.destructiveHint ? <span className="badge restart">changes data</span> : null}
                    </td>
                    <td className="mono tiny">{tool.parameters.join(", ")}</td>
                    <td className="muted">{tool.description.split("\n")[0]}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </details>
      ) : null}

      {snap.manifest ? (
        <details className="panel fold">
          <summary>
            <Icon name="chevronRight" size={16} />
            <h2>Manifest</h2>
            <span className="fold-meta">/.well-known/flow-service.json</span>
          </summary>
          <div className="fold-body">
            <pre className="snippet-code">{JSON.stringify(snap.manifest, null, 2)}</pre>
          </div>
        </details>
      ) : null}
    </main>
  )
}
