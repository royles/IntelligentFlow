import { useCallback, useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { Icon, OpenLink, ago } from "../components"
import { DiscoverPanel } from "./Services"

export default function Overview({ admin, onChange }) {
  const [data, setData] = useState(() => peek(paths.overview))
  const [error, setError] = useState("")
  const [busy, setBusy] = useState("")
  const [done, setDone] = useState(null)

  const load = useCallback(() => {
    api
      .overview()
      .then(setData)
      .catch((exc) => setError(exc.message))
  }, [])

  useEffect(load, [load])

  const run = async (label, work) => {
    setBusy(label)
    setError("")
    setDone(null)
    try {
      const result = await work()
      if (result?.open_url) setDone(result)
      onChange()
      load()
    } catch (exc) {
      setError(exc.message)
    } finally {
      setBusy("")
    }
  }

  if (!data) return <main className="workspace">{error ? <p className="banner">{error}</p> : <p className="muted">Loading…</p>}</main>
  const empty = data.services.total === 0

  return (
    <main className="workspace">
      <div className="section-head row-between">
        <div>
          <h1>Overview</h1>
          <p>Every Flow service in one place: what each one can do, how they connect, and what would help next.</p>
        </div>
        {admin && !empty ? (
          <button type="button" className="secondary" disabled={Boolean(busy)} onClick={() => run("check", api.reconcile)}>
            <Icon name="refresh" size={14} /> {busy === "check" ? "Checking…" : "Check everything now"}
          </button>
        ) : null}
      </div>
      {error ? <p className="banner">{error}</p> : null}

      {empty ? (
        <section className="panel hero">
          <h2>Find your services</h2>
          <p>
            Add DocFlow, ChartFlow, AgentFlow or any app that publishes <code>/.well-known/flow-service.json</code>. IntelligentFlow reads what each
            one offers and needs, then recommends how to connect them, and can connect them for you.
          </p>
          {admin ? <DiscoverPanel discovery={data.discovery} onDone={() => { onChange(); load() }} /> : <p className="muted">Ask an admin to add services.</p>}
        </section>
      ) : (
        <>
          <div className="stats">
            <a className="stat" href="#/services">
              <span>Services</span>
              <strong>{data.services.total}</strong>
              <small>
                {data.services.up} up{data.services.down ? `, ${data.services.down} down` : ""}
              </small>
            </a>
            <a className="stat" href="#/links">
              <span>Links</span>
              <strong>{data.links.total}</strong>
              <small className={data.links.broken ? "bad" : ""}>{data.links.broken ? `${data.links.broken} need attention` : "all healthy"}</small>
            </a>
            <a className="stat" href="#/recommendations">
              <span>Recommendations</span>
              <strong>{data.recommendations}</strong>
              <small>{data.ready} ready to apply</small>
            </a>
            <div className="stat">
              <span>Automatic checks</span>
              <strong className="small-strong">{data.reconcile.interval_seconds ? `every ${Math.round(data.reconcile.interval_seconds / 60)} min` : "off"}</strong>
              <small>
                last {ago(data.reconcile.last_run?.at)} · auto-connect {data.reconcile.auto_connect ? "on" : "off"}
              </small>
            </div>
          </div>

          {data.advice.length ? (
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

          <div className="columns even">
            <section className="panel">
              <div className="row-between">
                <h2>Suggested next</h2>
                <a href="#/recommendations">All recommendations</a>
              </div>
              {done ? (
                <p className="notice">
                  Done: {done.detail}{" "}
                  <OpenLink className="go-there" href={done.open_url}>
                    Go there now: {done.open_label}
                  </OpenLink>
                </p>
              ) : null}
              {data.top.length === 0 ? <p className="muted">Nothing to suggest. Everything that can be connected is connected.</p> : null}
              <ul className="rec-mini">
                {data.top.map((rec) => (
                  <li key={rec.key}>
                    <Icon name={{ flow: "flow", models: "cpu", peers: "users" }[rec.kind] || "link"} size={15} />
                    <span>
                      <strong>{rec.title}</strong>
                      <small>{rec.reason}</small>
                    </span>
                    {admin && rec.ready ? (
                      <button type="button" className="small" disabled={Boolean(busy)} onClick={() => run(rec.key, () => api.applyLink({ key: rec.key }))}>
                        {busy === rec.key ? "Applying…" : "Apply"}
                      </button>
                    ) : null}
                  </li>
                ))}
              </ul>
            </section>
            <section className="panel">
              <div className="row-between">
                <h2>Recent activity</h2>
                <a href="#/activity">All activity</a>
              </div>
              <ul className="events compact">
                {data.recent.map((event) => (
                  <li key={event.id} className={event.ok ? "" : "bad"}>
                    <span>
                      {event.summary}{" "}
                      <OpenLink className="tiny" href={event.open_url} title={event.open_label}>
                        Go there
                      </OpenLink>
                    </span>
                    <small>
                      {ago(event.at)} · {event.actor}
                    </small>
                  </li>
                ))}
                {data.recent.length === 0 ? <li className="muted">Nothing yet.</li> : null}
              </ul>
            </section>
          </div>
          {admin ? (
            <details className="panel fold">
              <summary>
                <Icon name="chevronRight" size={16} />
                <h2>Find more services</h2>
                <span className="fold-meta">Add a URL, scan Cloudera AI, or let services announce themselves</span>
              </summary>
              <div className="fold-body">
                <DiscoverPanel discovery={data.discovery} onDone={() => { onChange(); load() }} />
              </div>
            </details>
          ) : null}
        </>
      )}
    </main>
  )
}
