import { useState } from "react"

export function Field({ label, hint, children }) {
  return (
    <label className="field">
      <span>{label}</span>
      {children}
      {hint ? <small>{hint}</small> : null}
    </label>
  )
}

const ICONS = {
  plus: "M12 5v14M5 12h14",
  gear: "M12 15a3 3 0 100-6 3 3 0 000 6zM19.4 15a1.7 1.7 0 00.3 1.8l.1.1a2 2 0 11-2.8 2.8l-.1-.1a1.7 1.7 0 00-1.8-.3 1.7 1.7 0 00-1 1.5V21a2 2 0 11-4 0v-.1a1.7 1.7 0 00-1.1-1.5 1.7 1.7 0 00-1.8.3l-.1.1a2 2 0 11-2.8-2.8l.1-.1a1.7 1.7 0 00.3-1.8 1.7 1.7 0 00-1.5-1H3a2 2 0 110-4h.1a1.7 1.7 0 001.5-1.1 1.7 1.7 0 00-.3-1.8l-.1-.1a2 2 0 112.8-2.8l.1.1a1.7 1.7 0 001.8.3H9a1.7 1.7 0 001-1.5V3a2 2 0 114 0v.1a1.7 1.7 0 001 1.5 1.7 1.7 0 001.8-.3l.1-.1a2 2 0 112.8 2.8l-.1.1a1.7 1.7 0 00-.3 1.8V9a1.7 1.7 0 001.5 1H21a2 2 0 110 4h-.1a1.7 1.7 0 00-1.5 1z",
  close: "M18 6L6 18M6 6l12 12",
  chevronRight: "M9 18l6-6-6-6",
  chevronDown: "M6 9l6 6 6-6",
  cpu: "M9 3v2M15 3v2M9 19v2M15 19v2M3 9h2M3 15h2M19 9h2M19 15h2M7 5h10a2 2 0 012 2v10a2 2 0 01-2 2H7a2 2 0 01-2-2V7a2 2 0 012-2zM9 9h6v6H9z",
  plug: "M9 2v6M15 2v6M6 8h12v4a6 6 0 01-12 0V8zM12 18v4",
  trash: "M3 6h18M8 6V4h8v2M6 6l1 14h10l1-14",
  lock: "M5 11h14v10H5zM8 11V7a4 4 0 018 0v4",
  globe: "M12 21a9 9 0 100-18 9 9 0 000 18zM3 12h18M12 3a14 14 0 010 18M12 3a14 14 0 000 18",
  flow: "M5 4h4v4H5zM15 16h4v4h-4zM15 4h4v4h-4zM9 6h6M17 8v8M7 8v6a2 2 0 002 2h6",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.01M3 12h.01M3 18h.01",
  sparkle: "M12 3l1.9 5.1L19 10l-5.1 1.9L12 17l-1.9-5.1L5 10l5.1-1.9L12 3zM19 15l.8 2.2L22 18l-2.2.8L19 21l-.8-2.2L16 18l2.2-.8L19 15z",
  check: "M20 6L9 17l-5-5",
  users: "M9 11a4 4 0 100-8 4 4 0 000 8zM1 21a8 8 0 0116 0M17 3.1a4 4 0 010 7.8M23 21a8 8 0 00-5-7.4",
  code: "M16 18l6-6-6-6M8 6l-6 6 6 6",
  refresh: "M21 12a9 9 0 11-3-6.7L21 8M21 3v5h-5",
  eye: "M1 12s4-7 11-7 11 7 11 7-4 7-11 7S1 12 1 12zM12 15a3 3 0 100-6 3 3 0 000 6z",
  search: "M11 19a8 8 0 100-16 8 8 0 000 16zM21 21l-4.3-4.3",
  home: "M3 11l9-8 9 8M5 10v10h14V10",
  server: "M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01",
  map: "M9 4L3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14",
  link: "M10 14a5 5 0 007 0l3-3a5 5 0 00-7-7l-1 1M14 10a5 5 0 00-7 0l-3 3a5 5 0 007 7l1-1",
  activity: "M22 12h-4l-3 9L9 3l-3 9H2",
  wrench: "M14.7 6.3a4 4 0 00-5.4 5.4L3 18l3 3 6.3-6.3a4 4 0 005.4-5.4l-2.6 2.6-2.4-.6-.6-2.4 2.6-2.6z",
  compass: "M12 21a9 9 0 100-18 9 9 0 000 18zM16 8l-2 6-6 2 2-6 6-2z",
  alert: "M12 9v4M12 17h.01M10.3 3.9L1.8 18a2 2 0 001.7 3h17a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z",
  external: "M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5",
  key: "M15 7a4 4 0 11-3.9 5H3v3h3v3h3v-3h2.1A4 4 0 0115 7zM16 10h.01",
}

export function Icon({ name, size = 16 }) {
  return (
    <svg width={size} height={size} viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  )
}

export function OpenLink({ href, children, className = "", title }) {
  if (!href) return null
  return (
    <a className={`open-link ${className}`} href={href} target="_blank" rel="noreferrer" title={title || href} onClick={(event) => event.stopPropagation()}>
      {children} <Icon name="external" size={12} />
    </a>
  )
}

const STATUS_LABEL = {
  up: "Up", down: "Down", degraded: "Degraded", unknown: "Not checked",
  active: "Healthy", expiring: "Token expiring", broken: "Broken", drifted: "Changed elsewhere", removed: "Removed", recommended: "Recommended",
}

export function Status({ value, title }) {
  return (
    <span className={`status-pill ${value}`} title={title}>
      <span className="dot" aria-hidden="true" />
      {STATUS_LABEL[value] || value}
    </span>
  )
}

export const CAPABILITY_LABELS = {
  "knowledge.search": "Search documents",
  "knowledge.answer": "Grounded answers",
  "data.explore": "Explore data",
  "data.query": "Query data",
  "chart.render": "Draw charts",
  "agent.run": "Run agent flows",
  "feedback.rate": "Record feedback",
  "mcp.tools": "Uses MCP tools",
  "llm.models": "Needs a model",
  "registry.peers": "Knows its peers",
  "catalog.search": "Search the catalog",
  "catalog.manage": "Manage connections",
}

export function Capabilities({ items, needs = false }) {
  if (!items?.length) return <span className="muted tiny">None declared</span>
  return (
    <span className="caps">
      {items.map((item) => (
        <span key={item} className={`cap ${needs ? "needs" : ""} ${item.split(".")[0]}`} title={item}>
          {CAPABILITY_LABELS[item] || item}
        </span>
      ))}
    </span>
  )
}

export function KindMark({ kind, size = 30 }) {
  const letters = { docflow: "D", chartflow: "C", agentflow: "A", intelligentflow: "I" }
  return (
    <span className={`kind-mark ${kind}`} style={{ width: size, height: size, fontSize: size * 0.45 }} aria-hidden="true">
      {letters[kind] || "?"}
    </span>
  )
}

export function Copy({ text, label = "Copy" }) {
  const [done, setDone] = useState(false)
  return (
    <button
      type="button"
      className="ghost small"
      onClick={() =>
        navigator.clipboard?.writeText(text).then(() => {
          setDone(true)
          setTimeout(() => setDone(false), 1500)
        })
      }
    >
      <Icon name={done ? "check" : "code"} size={13} /> {done ? "Copied" : label}
    </button>
  )
}

export function ago(ms) {
  if (!ms) return "never"
  const seconds = Math.round((Date.now() - ms) / 1000)
  if (seconds < 60) return "just now"
  if (seconds < 3600) return `${Math.round(seconds / 60)} min ago`
  if (seconds < 86400) return `${Math.round(seconds / 3600)} h ago`
  return new Date(ms).toLocaleDateString()
}

export function Busy({ on, children }) {
  return on ? <span className="busy">{children || "Working…"}</span> : null
}
