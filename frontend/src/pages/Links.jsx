import { useCallback, useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { Icon, Status, ago } from "../components"

const KIND_LABEL = { mcp_tools: "MCP tools", models: "Shared model", flow: "Blueprint flow", peers: "Peer list" }

export default function Links({ admin }) {
  const [showRemoved, setShowRemoved] = useState(false)
  const [links, setLinks] = useState(() => peek(paths.links(false))?.links ?? null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState("")

  const load = useCallback(() => {
    api
      .listLinks(showRemoved)
      .then((reply) => setLinks(reply.links))
      .catch((exc) => setError(exc.message))
  }, [showRemoved])

  useEffect(load, [load])

  const run = async (label, work) => {
    setBusy(label)
    setError("")
    try {
      await work()
      load()
    } catch (exc) {
      setError(exc.message)
    } finally {
      setBusy("")
    }
  }

  return (
    <main className="workspace">
      <div className="section-head row-between">
        <div>
          <h1>Links</h1>
          <p>Every change the hub made so services work together. Each is checked regularly; repair mints a fresh token and updates the consumer.</p>
        </div>
        <div className="toolbar">
          <label className="check">
            <input type="checkbox" checked={showRemoved} onChange={(event) => setShowRemoved(event.target.checked)} /> Show removed
          </label>
          {admin ? (
            <button type="button" className="secondary" disabled={Boolean(busy)} onClick={() => run("all", api.reconcile)}>
              <Icon name="refresh" size={14} /> {busy === "all" ? "Checking…" : "Check all"}
            </button>
          ) : null}
        </div>
      </div>
      {error ? <p className="banner">{error}</p> : null}
      {links && links.length === 0 ? (
        <p className="muted">
          No links yet. Apply one from <a href="#/recommendations">Recommendations</a>.
        </p>
      ) : null}
      <div className="link-list">
        {(links || []).map((link) => (
          <article key={link.id} className={`panel link-row ${link.status}`}>
            <div className="link-main">
              <p className="rec-kicker">{KIND_LABEL[link.kind]}</p>
              <h3>
                {link.kind === "flow" ? (
                  <>
                    {link.state.flow_name || link.provider} in {link.consumer}
                  </>
                ) : link.kind === "peers" ? (
                  <>{link.consumer} knows the other services</>
                ) : (
                  <>
                    {link.consumer} <Icon name="chevronRight" size={13} /> uses {link.provider}
                  </>
                )}
              </h3>
              <p className="hint">
                <Status value={link.status} /> {link.detail}
              </p>
              <p className="tiny muted">
                Made by {link.created_by} {ago(link.created_at)} · checked {ago(link.checked_at)}
                {link.state.mcp_url ? ` · ${link.state.mcp_url}` : ""}
                {link.state.token_expires_at ? ` · token until ${new Date(link.state.token_expires_at).toLocaleDateString()}` : ""}
              </p>
              {link.state.tools?.length ? <p className="tiny mono">{link.state.tools.join(", ")}</p> : null}
              {link.kind === "peers" && link.state.peers?.length ? <p className="tiny">{link.state.peers.join(", ")}</p> : null}
              {link.state.open_url ? (
                <a className="tiny" href={link.state.open_url} target="_blank" rel="noreferrer">
                  Open the flow in {link.consumer}
                </a>
              ) : null}
            </div>
            {admin && link.status !== "removed" ? (
              <div className="toolbar">
                <button type="button" className="ghost small" disabled={Boolean(busy)} onClick={() => run(`c${link.id}`, () => api.checkLink(link.id))}>
                  {busy === `c${link.id}` ? "Checking…" : "Check"}
                </button>
                <button type="button" className="secondary small" disabled={Boolean(busy)} onClick={() => run(`r${link.id}`, () => api.repairLink(link.id))}>
                  {busy === `r${link.id}` ? "Repairing…" : "Repair"}
                </button>
                <button
                  type="button"
                  className="danger small"
                  disabled={Boolean(busy)}
                  onClick={() => {
                    if (window.confirm("Undo this link? The hub removes what it set up on the services and revokes its token.")) run(`x${link.id}`, () => api.removeLink(link.id))
                  }}
                >
                  Undo
                </button>
              </div>
            ) : null}
          </article>
        ))}
      </div>
    </main>
  )
}
