import { useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { Capabilities, Field, Icon, KindMark, OpenLink, Status, ago } from "../components"

const discoveryOf = (reply) => (reply ? { ...reply.cloudera_ai, seeds: reply.seeds, announce: reply.announce } : null)

export default function Services({ admin, services, onChange }) {
  const [discovery, setDiscovery] = useState(() => discoveryOf(peek(paths.discover)))
  const [adding, setAdding] = useState(false)

  useEffect(() => {
    if (admin) api.discoverStatus().then((reply) => setDiscovery(discoveryOf(reply))).catch(() => {})
  }, [admin])

  return (
    <main className="workspace">
      <div className="section-head row-between">
        <div>
          <h1>Services</h1>
          <p>Each card shows what the service offers to others, what it needs, and whether the hub can configure it.</p>
        </div>
        {admin ? (
          <button type="button" onClick={() => setAdding(!adding)}>
            <Icon name="plus" size={14} /> Add services
          </button>
        ) : null}
      </div>
      {adding && admin ? (
        <section className="panel">
          <DiscoverPanel discovery={discovery} onDone={onChange} />
        </section>
      ) : null}
      <div className="cards">
        {services.map((svc) => (
          <article key={svc.id} className="card service-card">
            <header>
              <KindMark kind={svc.kind} />
              <span className="card-title">
                <a className="stretched" href={`#/services/${svc.id}`}>
                  <strong>{svc.name}</strong>
                </a>
                <small>{svc.base_url}</small>
              </span>
              <Status value={svc.status} title={svc.last_error || undefined} />
            </header>
            {svc.description ? <p className="card-desc">{svc.description}</p> : null}
            <div className="card-section">
              <span className="label-small">Offers</span>
              <Capabilities items={svc.provides} />
            </div>
            {svc.consumes.length ? (
              <div className="card-section">
                <span className="label-small">Needs</span>
                <Capabilities items={svc.consumes} needs />
              </div>
            ) : null}
            <footer>
              <span>{svc.tool_count ? `${svc.tool_count} MCP tools` : "Tools unknown"}</span>
              {Object.entries(svc.resource_counts).map(([key, count]) => (
                <span key={key}>
                  {count} {key.replace(/_/g, " ")}
                </span>
              ))}
              <span className={svc.access.admin ? "ok" : "warn"}>
                <Icon name={svc.access.admin ? "check" : "key"} size={12} /> {svc.access.admin ? "Managed" : "Read only"}
              </span>
              <span className="muted">checked {ago(svc.probed_at)}</span>
              <OpenLink className="card-open" href={svc.open_url}>
                Open {svc.name}
              </OpenLink>
            </footer>
          </article>
        ))}
        {services.length === 0 ? <p className="muted">No services yet. {admin ? "Add one above." : "Ask an admin to add some."}</p> : null}
      </div>
    </main>
  )
}

// Adding services: by URL (with a preview of what the hub sees), by scanning Cloudera AI, or by announcement.
export function DiscoverPanel({ discovery, onDone }) {
  const [url, setUrl] = useState("")
  const [token, setToken] = useState("")
  const [name, setName] = useState("")
  const [preview, setPreview] = useState(null)
  const [busy, setBusy] = useState("")
  const [error, setError] = useState("")
  const [notice, setNotice] = useState("")

  const run = async (label, work) => {
    setBusy(label)
    setError("")
    setNotice("")
    try {
      await work()
    } catch (exc) {
      setError(exc.message)
    } finally {
      setBusy("")
    }
  }

  const look = () => run("look", async () => setPreview(await api.inspectService({ base_url: url, token })))
  const add = () =>
    run("add", async () => {
      const created = await api.createService({ base_url: url, token, name })
      setNotice(`Added ${created.name}.`)
      setUrl("")
      setToken("")
      setName("")
      setPreview(null)
      onDone?.()
    })
  const scan = (all) =>
    run("scan", async () => {
      const result = await api.discover({ source: "cloudera-ai", all_projects: all })
      setNotice(`Scanned ${result.scanned} application(s): ${result.added.length} added, ${result.found.length} Flow service(s) found.`)
      onDone?.()
    })
  const seeds = () =>
    run("seeds", async () => {
      const result = await api.discover({ source: "environment" })
      setNotice(`${result.added.length} added from INTELLIGENTFLOW_SERVICES.`)
      onDone?.()
    })

  return (
    <div className="discover">
      {error ? <p className="banner">{error}</p> : null}
      {notice ? <p className="notice">{notice}</p> : null}
      <div className="discover-grid">
        <form
          className="sub"
          onSubmit={(event) => {
            event.preventDefault()
            look()
          }}
        >
          <h3>
            <Icon name="globe" size={15} /> By URL
          </h3>
          <Field label="Service URL" hint="Its base address, such as https://docflow.ml-xxxx.cloudera.site">
            <input value={url} onChange={(event) => setUrl(event.target.value)} placeholder="https://" required />
          </Field>
          <Field label="Admin API token (optional)" hint="Make one on that service's Access page with the api and mcp audiences. Without it the hub only reads public details.">
            <input type="password" value={token} onChange={(event) => setToken(event.target.value)} autoComplete="off" />
          </Field>
          <div className="toolbar">
            <button type="submit" className="secondary" disabled={!url || Boolean(busy)}>
              <Icon name="eye" size={14} /> {busy === "look" ? "Looking…" : "Look it up"}
            </button>
            <button type="button" disabled={!url || Boolean(busy)} onClick={add}>
              <Icon name="plus" size={14} /> {busy === "add" ? "Adding…" : "Add"}
            </button>
          </div>
          {preview ? <InspectPreview snap={preview} name={name} setName={setName} /> : null}
        </form>
        <div className="sub">
          <h3>
            <Icon name="compass" size={15} /> Cloudera AI workspace
          </h3>
          {discovery?.available ? (
            <>
              <p className="hint">Lists the applications in {discovery.domain} and adds every one that answers like a Flow service.</p>
              <div className="toolbar">
                <button type="button" className="secondary" disabled={Boolean(busy)} onClick={() => scan(false)}>
                  {busy === "scan" ? "Scanning…" : "Scan this project"}
                </button>
                <button type="button" className="ghost" disabled={Boolean(busy)} onClick={() => scan(true)}>
                  Scan all projects
                </button>
              </div>
            </>
          ) : (
            <p className="hint">
              Not available here{discovery?.missing?.length ? `: set ${discovery.missing.join(", ")}` : ""}. On Cloudera AI, add an API v2 key as
              INTELLIGENTFLOW_CAI_API_KEY to find sibling applications by themselves.
            </p>
          )}
          <h3>
            <Icon name="list" size={15} /> From settings
          </h3>
          <p className="hint">
            {discovery?.seeds?.length ? `INTELLIGENTFLOW_SERVICES lists ${discovery.seeds.length} URL(s).` : "Set INTELLIGENTFLOW_SERVICES to a comma-separated list of URLs."} They are added at startup.
          </p>
          {discovery?.seeds?.length ? (
            <button type="button" className="ghost small" disabled={Boolean(busy)} onClick={seeds}>
              Add them now
            </button>
          ) : null}
          <h3>
            <Icon name="sparkle" size={15} /> Self-announcement
          </h3>
          <p className="hint">
            {discovery?.announce ? "On. " : "Off: set INTELLIGENTFLOW_ANNOUNCE_KEY to turn it on. "}
            Start a service with <code>&lt;APP&gt;_HUB_URL</code>, <code>&lt;APP&gt;_HUB_KEY</code> and <code>&lt;APP&gt;_PUBLIC_URL</code> and it appears here by itself.
          </p>
        </div>
      </div>
    </div>
  )
}

function InspectPreview({ snap, name, setName }) {
  const profile = snap.profile || {}
  return (
    <div className="inspect">
      <p>
        <Status value={snap.status} /> <strong>{profile.name || "Unknown service"}</strong>{" "}
        <span className="muted">
          {snap.manifest ? "publishes a Flow manifest" : profile.source === "built-in" ? "recognised from its MCP server" : "no manifest; capabilities inferred"}
        </span>
      </p>
      {profile.description ? <p className="hint">{profile.description}</p> : null}
      <p>
        <span className="label-small">Offers</span> <Capabilities items={[...new Set((profile.provides || []).map((item) => item.capability))]} />
      </p>
      <p className="hint">{snap.access?.detail}</p>
      {snap.mcp?.tools?.length ? <p className="hint">{snap.mcp.tools.length} MCP tools: {snap.mcp.tools.map((tool) => tool.name).join(", ")}</p> : null}
      {snap.errors?.length ? <p className="banner">{snap.errors.join(" ")}</p> : null}
      <Field label="Name (optional)">
        <input value={name} onChange={(event) => setName(event.target.value)} placeholder={profile.name || ""} />
      </Field>
    </div>
  )
}
