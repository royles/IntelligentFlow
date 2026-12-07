import { useCallback, useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { Capabilities, Icon, OpenLink } from "../components"

const KIND = {
  mcp_tools: { icon: "link", label: "Connect tools" },
  models: { icon: "cpu", label: "Share model" },
  flow: { icon: "flow", label: "Blueprint flow" },
  peers: { icon: "users", label: "Share the registry" },
}

export default function Recommendations({ admin, onChange }) {
  const [explain, setExplain] = useState(false)
  const [showDismissed, setShowDismissed] = useState(false)
  const [data, setData] = useState(() => peek(paths.recommendations({})))
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")
  const [busy, setBusy] = useState("")

  const load = useCallback(() => {
    api
      .recommendations({ explain, include_dismissed: showDismissed })
      .then(setData)
      .catch((exc) => setError(exc.message))
  }, [explain, showDismissed])

  useEffect(load, [load])

  const run = async (label, work, message) => {
    setBusy(label)
    setError("")
    setNotice("")
    try {
      const result = await work()
      if (message) setNotice(typeof message === "function" ? message(result) : message)
      load()
      onChange()
    } catch (exc) {
      setError(exc.message)
    } finally {
      setBusy("")
    }
  }

  const recs = data?.recommendations || []
  const connections = recs.filter((rec) => rec.kind !== "flow")
  const flows = recs.filter((rec) => rec.kind === "flow")
  const ready = connections.filter((rec) => rec.ready && !rec.dismissed).length

  return (
    <main className="workspace">
      <div className="section-head row-between">
        <div>
          <h1>Recommendations</h1>
          <p>Worked out from what each service offers and needs. Nothing changes until you apply one, and every change can be undone from Links.</p>
        </div>
        <div className="toolbar">
          <label className="check">
            <input type="checkbox" checked={explain} onChange={(event) => setExplain(event.target.checked)} /> Explain with the shared LLM
          </label>
          <label className="check">
            <input type="checkbox" checked={showDismissed} onChange={(event) => setShowDismissed(event.target.checked)} /> Show dismissed
          </label>
          {admin && ready ? (
            <button
              type="button"
              disabled={Boolean(busy)}
              onClick={() =>
                run("all", () => api.applyReady(false), (result) => `Applied ${result.applied.length}.` + (result.failed.length ? ` ${result.failed.length} failed: ${result.failed[0].error}` : ""))
              }
            >
              <Icon name="check" size={14} /> {busy === "all" ? "Applying…" : `Apply ${ready} ready connection${ready === 1 ? "" : "s"}`}
            </button>
          ) : null}
        </div>
      </div>
      {error ? <p className="banner">{error}</p> : null}
      {notice ? (
        <p className="notice">
          {notice.text ?? notice}{" "}
          <OpenLink className="go-there" href={notice.href}>
            Go there now: {notice.label}
          </OpenLink>
        </p>
      ) : null}
      {!data ? <p className="muted">Working out what would help…</p> : null}

      {data?.advice?.length ? (
        <section className="panel advice-list">
          {data.advice.map((item) => (
            <a key={item.key} className={`advice ${item.severity}`} href={`#/services/${item.service_id}`}>
              <Icon name="alert" size={15} />
              <span>
                <strong>{item.title}</strong>
                <small>{item.reason}</small>
              </span>
            </a>
          ))}
        </section>
      ) : null}

      {data ? (
        <>
          <h2 className="group-title">Connections</h2>
          {connections.length === 0 ? <p className="muted">Every service that can use another is already connected.</p> : null}
          <div className="rec-list">
            {connections.map((rec) => (
              <Rec key={rec.key} rec={rec} admin={admin} busy={busy} run={run} />
            ))}
          </div>
          <h2 className="group-title">Blueprint flows</h2>
          <p className="hint">Ready-made agent flows that combine what your services offer. Applying one connects any missing tools first.</p>
          {flows.length === 0 ? <p className="muted">No blueprint fits yet. Blueprints need an AgentFlow and services that offer grounded answers or charts.</p> : null}
          <div className="rec-list">
            {flows.map((rec) => (
              <Rec key={rec.key} rec={rec} admin={admin} busy={busy} run={run} />
            ))}
          </div>
        </>
      ) : null}
    </main>
  )
}

function Rec({ rec, admin, busy, run }) {
  const [open, setOpen] = useState(false)
  const kind = KIND[rec.kind]
  return (
    <article className={`rec ${rec.ready ? "" : "blocked"} ${rec.dismissed ? "dismissed" : ""}`}>
      <header>
        <span className={`rec-icon ${rec.kind}`}>
          <Icon name={kind.icon} size={16} />
        </span>
        <div className="rec-main">
          <p className="rec-kicker">
            {kind.label} · fit {Math.round(rec.score * 100)}%
          </p>
          <h3>{rec.title}</h3>
          <p>{rec.explanation || rec.reason}</p>
          <Capabilities items={rec.capabilities} />
        </div>
        <div className="rec-actions">
          {admin && !rec.dismissed ? (
            <button type="button" disabled={!rec.ready || Boolean(busy)} onClick={() => run(rec.key, () => api.applyLink({ key: rec.key }), (link) => ({ text: `Done: ${link.detail}`, href: link.open_url, label: link.open_label }))}>
              {busy === rec.key ? "Applying…" : "Apply"}
            </button>
          ) : null}
          <button type="button" className="ghost small" onClick={() => setOpen(!open)} aria-expanded={open}>
            {open ? "Hide steps" : "What it does"}
          </button>
          {admin ? (
            rec.dismissed ? (
              <button type="button" className="ghost small" onClick={() => run(`r${rec.key}`, () => api.restore(rec.key))}>
                Restore
              </button>
            ) : (
              <button type="button" className="ghost small" onClick={() => run(`d${rec.key}`, () => api.dismiss(rec.key))}>
                Dismiss
              </button>
            )
          ) : null}
        </div>
      </header>
      {rec.blockers.length ? (
        <ul className="blockers">
          {rec.blockers.map((text) => (
            <li key={text}>
              <Icon name="key" size={13} /> {text}
            </li>
          ))}
        </ul>
      ) : null}
      {rec.warnings.length ? (
        <ul className="warnings">
          {rec.warnings.map((text) => (
            <li key={text}>
              <Icon name="alert" size={13} /> {text}
            </li>
          ))}
        </ul>
      ) : null}
      {open ? (
        <ol className="plan-steps">
          {rec.steps.map((step) => (
            <li key={step.id}>
              <strong>{step.title}</strong>
              <small>{step.detail}</small>
            </li>
          ))}
        </ol>
      ) : null}
    </article>
  )
}
