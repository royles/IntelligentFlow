import { useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { Copy } from "../components"

export default function Connect() {
  const [info, setInfo] = useState(() => peek(paths.connect) ?? null)
  const [error, setError] = useState("")
  const origin = window.location.origin

  useEffect(() => {
    api
      .connect()
      .then(setInfo)
      .catch((exc) => setError(exc.message))
  }, [])

  const config = info ? JSON.stringify(info.client_config, null, 2) : ""

  return (
    <main className="workspace">
      <div className="section-head">
        <h1>API &amp; MCP</h1>
        <p>Everything here can be found by people and agents: one directory URL lists every service, and one MCP configuration connects a client to all of them.</p>
      </div>
      {error ? <p className="banner">{error}</p> : null}
      {info ? (
        <>
          <section className="panel">
            <h2>Directory</h2>
            <p className="hint">Public JSON listing every registered service, what it offers and its MCP URL. Point new apps and agents here.</p>
            <div className="endpoint">
              <code>{info.directory}</code>
              <Copy text={info.directory} />
            </div>
          </section>
          <section className="panel">
            <h2>Connect an MCP client to everything</h2>
            <p className="hint">
              Paste into Claude Desktop, Cursor or any MCP client. Each server signs you in with OAuth on first use, so no tokens are needed here.
            </p>
            <pre className="snippet-code">{config}</pre>
            <Copy text={config} label="Copy configuration" />
          </section>
          <section className="panel">
            <h2>IntelligentFlow MCP tools</h2>
            <p className="hint">
              At <code>{origin}/mcp</code> (Streamable HTTP, bearer token or OAuth). Agents can use these to find the right service and tool for a task.
            </p>
            <ul className="tools">
              {info.tools.map((tool) => (
                <li key={tool.name}>
                  <code>{tool.name}</code> <span>{tool.description}</span>
                </li>
              ))}
            </ul>
          </section>
          <section className="panel">
            <h2>REST API</h2>
            <p className="hint">
              Everything in this UI is available over REST. See the <a href="docs">interactive API docs</a>; make a token on the <a href="#/access">Access</a> page.
            </p>
            <pre className="snippet-code">{`curl -H "Authorization: Bearer $TOKEN" "${origin}/api/search?q=chart"
curl -H "Authorization: Bearer $TOKEN" "${origin}/api/recommendations"
curl -H "Authorization: Bearer $TOKEN" -H "Content-Type: application/json" \\
     -d '{"key": "<recommendation key>"}' "${origin}/api/links"`}</pre>
          </section>
        </>
      ) : null}
    </main>
  )
}
