import { useEffect, useMemo, useState } from "react"
import { Background, Controls, Handle, MarkerType, Position, ReactFlow } from "@xyflow/react"
import "@xyflow/react/dist/style.css"
import { api, paths, peek } from "../api"
import { Capabilities, KindMark, Status } from "../components"

const EDGE_COLOUR = { active: "#16a34a", expiring: "#d97706", broken: "#dc2626", drifted: "#d97706", recommended: "#94a3b8" }

function ServiceNode({ data }) {
  return (
    <div className={`map-node ${data.type} ${data.status}`}>
      <Handle type="target" position={Position.Left} />
      <div className="map-node-head">
        {data.type === "flow" ? <span className="kind-mark flow">F</span> : <KindMark kind={data.type === "hub" ? "intelligentflow" : data.kind} size={24} />}
        <strong>{data.name}</strong>
      </div>
      <Status value={data.status} />
      {data.provides?.length ? <Capabilities items={data.provides} /> : null}
      {data.tool_count ? <small className="muted">{data.tool_count} MCP tools</small> : null}
      <Handle type="source" position={Position.Right} />
    </div>
  )
}

const NODE_TYPES = { service: ServiceNode }

// Columns: the hub, services that only offer, services that consume tools, then the flows they host.
function layout(topology) {
  const column = (node) => {
    if (node.type === "hub") return 0
    if (node.type === "flow") return 3
    return node.consumes?.includes("mcp.tools") ? 2 : 1
  }
  const rows = [0, 0, 0, 0]
  return topology.nodes.map((node) => {
    const col = column(node)
    const row = rows[col]++
    return { id: node.id, type: "service", position: { x: col * 300, y: row * 190 + (col === 0 || col === 2 ? 80 : 0) }, data: node }
  })
}

export default function MapPage() {
  const [topology, setTopology] = useState(() => peek(paths.topology) ?? null)
  const [error, setError] = useState("")
  const [showPlanned, setShowPlanned] = useState(true)

  useEffect(() => {
    api
      .topology()
      .then(setTopology)
      .catch((exc) => setError(exc.message))
  }, [])

  const nodes = useMemo(() => (topology ? layout(topology) : []), [topology])
  const edges = useMemo(() => {
    if (!topology) return []
    const ids = new Set(topology.nodes.map((node) => node.id))
    return topology.edges
      .filter((edge) => edge.source && ids.has(edge.source) && ids.has(edge.target) && (showPlanned || !edge.planned))
      .map((edge) => {
        const colour = EDGE_COLOUR[edge.status] || "#64748b"
        return {
          id: edge.id,
          source: edge.source,
          target: edge.target,
          label: edge.planned ? "suggested" : edge.label,
          style: { stroke: colour, strokeWidth: edge.planned ? 1.5 : 2.2, strokeDasharray: edge.planned ? "6 5" : undefined },
          markerEnd: { type: MarkerType.ArrowClosed, color: colour },
          data: edge,
        }
      })
  }, [topology, showPlanned])

  return (
    <main className="workspace map-workspace">
      <div className="section-head row-between">
        <div>
          <h1>Map</h1>
          <p>How services connect. Arrows point from the service that offers to the one that uses it; dashed arrows are suggestions.</p>
        </div>
        <label className="check">
          <input type="checkbox" checked={showPlanned} onChange={(event) => setShowPlanned(event.target.checked)} /> Show suggestions
        </label>
      </div>
      {error ? <p className="banner">{error}</p> : null}
      <div className="map-canvas">
        {topology ? (
          <ReactFlow
            nodes={nodes}
            edges={edges}
            nodeTypes={NODE_TYPES}
            fitView
            nodesConnectable={false}
            proOptions={{ hideAttribution: true }}
            onNodeClick={(_, node) => {
              if (node.data.type === "service") window.location.hash = `#/services/${node.id}`
              if (node.data.type === "flow") window.location.hash = "#/links"
            }}
            onEdgeClick={(_, edge) => {
              window.location.hash = edge.data.planned ? "#/recommendations" : "#/links"
            }}
          >
            <Background gap={20} />
            <Controls showInteractive={false} />
          </ReactFlow>
        ) : (
          <p className="muted">Loading…</p>
        )}
      </div>
    </main>
  )
}
