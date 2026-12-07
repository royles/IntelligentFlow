import { useCallback, useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { Icon, OpenLink, Status, ago } from "../components"

const KIND_LABEL = { mcp_tools: "MCP tools", models: "Shared model", flow: "Blueprint flow", peers: "Peer list" }

export default function Links({ admin }) {
  const [showRemoved, setShowRemoved] = useState(false)
  const [links, setLinks] = useState(() => peek(paths.links(false))?.links ?? null)
  const [error, setError] = useState("")
  const [busy, setBusy] = useState(() => new Set())
  const [notice, setNotice] = useState("")
  const working = (key) => busy.has(key)
  const mark = (key, on) =>
    setBusy((prev) => {
      const next = new Set(prev)
      if (on) next.add(key)
      else next.delete(key)
      return next
    })

  const load = useCallback(() => {
    api
      .listLinks(showRemoved)
      .then((reply) => setLinks(reply.links))
      .catch((exc) => setError(exc.message))
  }, [showRemoved])

  useEffect(load, [load])

  const run = async (label, work) => {
    mark(label, true)
    setError("")
    setNotice("")
    try {
      await work()
    } catch (exc) {
      setError(exc.message)
    } finally {
      mark(label, false)
      load()
    }
  }

  const needsRepair = (links || []).filter((link) => link.status === "broken" || link.status === "drifted")

  const repairAll = async () => {
    setError("")
    setNotice("")
    const failed = []
    for (const link of needsRepair) {
      if (busy.has(`r${link.id}`)) continue
      mark(`r${link.id}`, true)
      try {
        await api.repairLink(link.id)
      } catch (exc) {
        failed.push(`${link.consumer} / ${link.provider}: ${exc.message}`)
      } finally {
        mark(`r${link.id}`, false)
        load()
      }
    }
    if (failed.length) setError(`${failed.length} of ${needsRepair.length} could not be repaired. ${failed[0]}`)
    else setNotice(`Repaired ${needsRepair.length} link(s).`)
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
            <>
              <button type="button" className="secondary" disabled={working("all")} onClick={() => run("all", api.reconcile)}>
                <Icon name="refresh" size={14} /> {working("all") ? "Checking…" : "Check all"}
              </button>
              <button type="button" disabled={needsRepair.length === 0 || [...busy].some((key) => key.startsWith("r"))} onClick={repairAll}>
                <Icon name="wrench" size={14} /> {[...busy].some((key) => key.startsWith("r")) ? "Repairing…" : `Repair all${needsRepair.length ? ` (${needsRepair.length})` : ""}`}
              </button>
            </>
          ) : null}
        </div>
      </div>
      {error ? <p className="banner">{error}</p> : null}
      {notice ? <p className="notice">{notice}</p> : null}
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
              {link.status !== "removed" ? (
                <OpenLink className="go-there" href={link.open_url}>
                  Go there now: {link.open_label}
                </OpenLink>
              ) : null}
            </div>
            {admin && link.status !== "removed" ? (
              <div className="toolbar">
                <button type="button" className="ghost small" disabled={working(`c${link.id}`)} onClick={() => run(`c${link.id}`, () => api.checkLink(link.id))}>
                  {working(`c${link.id}`) ? "Checking…" : "Check"}
                </button>
                <button type="button" className="secondary small" disabled={working(`r${link.id}`) || working("all")} onClick={() => run(`r${link.id}`, () => api.repairLink(link.id))}>
                  {working(`r${link.id}`) ? "Repairing…" : "Repair"}
                </button>
                <button
                  type="button"
                  className="danger small"
                  disabled={working(`x${link.id}`)}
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
