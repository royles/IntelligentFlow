import { useEffect, useState } from "react"
import { api, paths, peek } from "../api"
import { OpenLink } from "../components"

const PARAMS = { limit: 300 }

export default function Activity() {
  const [events, setEvents] = useState(() => peek(paths.activity(PARAMS))?.events ?? null)
  const [error, setError] = useState("")

  useEffect(() => {
    api
      .activity(PARAMS)
      .then((reply) => setEvents(reply.events))
      .catch((exc) => setError(exc.message))
  }, [])

  return (
    <main className="workspace">
      <div className="section-head">
        <h1>Activity</h1>
        <p>Every change the hub made, every status change it saw, and who did it.</p>
      </div>
      {error ? <p className="banner">{error}</p> : null}
      <section className="panel">
        <ul className="events">
          {(events || []).map((event) => (
            <li key={event.id} className={event.ok ? "" : "bad"}>
              <span>
                {event.summary}{" "}
                <OpenLink className="tiny" href={event.open_url} title={event.open_label}>
                  Go there now
                </OpenLink>
              </span>
              <small>
                {new Date(event.at).toLocaleString()} · {event.actor} · {event.kind}
              </small>
            </li>
          ))}
          {events && events.length === 0 ? <li className="muted">Nothing yet.</li> : null}
        </ul>
      </section>
    </main>
  )
}
