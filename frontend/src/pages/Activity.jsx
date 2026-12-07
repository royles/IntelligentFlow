import { useEffect, useState } from "react"
import { api } from "../api"

export default function Activity() {
  const [events, setEvents] = useState(null)
  const [error, setError] = useState("")

  useEffect(() => {
    api
      .activity({ limit: 300 })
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
              <span>{event.summary}</span>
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
