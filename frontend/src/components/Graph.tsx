import cytoscape, { type Core } from "cytoscape";
import { Download, Maximize2, ZoomIn, ZoomOut } from "lucide-react";
import { useEffect, useRef } from "react";
import { useSession } from "../lib/session";
import { Empty, SERIES } from "./ui";

// Domain → categorical slot (fixed order), plus a distinct shape per domain so identity is not colour-only.
export const DOMAIN_STYLE: Record<string, { color: string; shape: string; label: string }> = {
  application: { color: SERIES[0], shape: "round-rectangle", label: "Application" },
  technology: { color: SERIES[1], shape: "barrel", label: "Technology" },
  business: { color: SERIES[2], shape: "round-hexagon", label: "Business" },
  integration: { color: SERIES[3], shape: "diamond", label: "Integration" },
  strategy: { color: SERIES[4], shape: "star", label: "Strategy" },
  transformation: { color: SERIES[4], shape: "round-tag", label: "Transformation" },
  information: { color: SERIES[6], shape: "ellipse", label: "Information" },
  security: { color: SERIES[7], shape: "octagon", label: "Security" },
  governance: { color: "#94a3b8", shape: "round-rectangle", label: "Governance" },
};

export type GraphData = { nodes: any[]; edges: any[] };

export function Graph({ data, height = 560, layout = "cose" }: { data: GraphData | null; height?: number; layout?: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const cy = useRef<Core | null>(null);
  const { openEntity } = useSession();

  useEffect(() => {
    if (!ref.current || !data) return;
    const elements = [
      ...data.nodes.map((n) => ({ data: { ...n, parent: n.parent || undefined }, classes: [n.isGroup ? "group" : "", n.status !== "verified" ? "unverified" : "", n.state === "to_be" ? "tobe" : "", n.lifecycle === "retired" ? "retired" : ""].join(" ") })),
      ...data.edges.map((e) => ({ data: { ...e, label: e.protocol ? `${e.label} · ${e.protocol}` : e.label }, classes: [e.status !== "verified" ? "unverified" : "", e.state === "to_be" ? "tobe" : ""].join(" ") })),
    ];
    // Grouped views (landscape by category): deterministic tiling — groups on a grid, members tiled inside each group.
    const hasGroups = data.nodes.some((n) => n.isGroup);
    const groupedPositions: Record<string, { x: number; y: number }> = {};
    if (hasGroups) {
      const members: Record<string, any[]> = {};
      data.nodes.filter((n) => !n.isGroup).forEach((n) => { (members[n.parent || "_none"] ??= []).push(n); });
      const order = Object.keys(members).sort((a, b) => members[b].length - members[a].length);
      const CELL_W = 150, CELL_H = 95, GAP = 70, PER_ROW = 4;
      let x0 = 0, y0 = 0, rowH = 0;
      order.forEach((g, gi) => {
        const items = members[g].sort((a, b) => a.label.localeCompare(b.label));
        const cols = Math.max(1, Math.ceil(Math.sqrt(items.length)));
        const rows = Math.ceil(items.length / cols);
        items.forEach((n, i) => { groupedPositions[n.id] = { x: x0 + (i % cols) * CELL_W, y: y0 + Math.floor(i / cols) * CELL_H }; });
        rowH = Math.max(rowH, rows * CELL_H);
        x0 += cols * CELL_W + GAP;
        if ((gi + 1) % PER_ROW === 0) { x0 = 0; y0 += rowH + GAP; rowH = 0; }
      });
    }
    cy.current?.destroy();
    const inst = cytoscape({
      container: ref.current,
      elements,
      wheelSensitivity: 0.25,
      minZoom: 0.15,
      maxZoom: 3,
      style: [
        { selector: "node", style: {
          label: "data(label)", color: "#e2e8f0", "font-size": 11, "text-valign": "bottom", "text-margin-y": 5, "text-wrap": "wrap", "text-max-width": "120px",
          width: 30, height: 30, "background-color": (n: any) => DOMAIN_STYLE[n.data("domain")]?.color ?? "#64748b",
          shape: (n: any) => (DOMAIN_STYLE[n.data("domain")]?.shape ?? "ellipse") as any,
          "border-width": 2, "border-color": "#08112b", "text-outline-width": 2, "text-outline-color": "#08112b",
        } },
        { selector: "node[criticality = 'mission_critical']", style: { width: 40, height: 40 } },
        { selector: "node.unverified", style: { "border-style": "dashed", "border-color": "#fbbf24", "background-opacity": 0.75 } },
        { selector: "node.retired", style: { opacity: 0.4 } },
        { selector: "node.group", style: {
          shape: "round-rectangle", "background-color": "#0f1d44", "background-opacity": 0.55, "border-color": "rgba(108,123,255,.35)", "border-width": 1,
          label: "data(label)", "text-valign": "top", "text-halign": "center", "text-margin-y": -6, color: "#aab3ff", "font-size": 12, "font-weight": "bold", padding: "18px",
        } },
        { selector: "edge", style: {
          width: 1.6, "line-color": "rgba(170,179,255,.45)", "target-arrow-color": "rgba(170,179,255,.7)", "target-arrow-shape": "triangle",
          "curve-style": "bezier", "arrow-scale": 0.8, label: "data(label)", "font-size": 9, color: "#94a3b8", "text-rotation": "autorotate",
          "text-background-color": "#08112b", "text-background-opacity": 0.85, "text-background-padding": "2px",
        } },
        { selector: "edge[type = 'integrates_with']", style: { "target-arrow-shape": "none" } },
        { selector: "edge.unverified", style: { "line-style": "dashed" } },
        { selector: "edge.tobe", style: { "line-color": "#9887ef", "line-style": "dotted" } },
        { selector: ":selected", style: { "border-color": "#fff", "border-width": 3, "line-color": "#fff" } },
      ],
      layout: (hasGroups
        ? { name: "preset", positions: (n: any) => groupedPositions[n.id()] ?? { x: 0, y: 0 }, padding: 30, fit: true }
        : elements.length > 1
        ? { name: layout, animate: false, padding: 30, randomize: true, nodeRepulsion: () => 4500, idealEdgeLength: () => 90, edgeElasticity: () => 100,
            nestingFactor: 1.2, gravity: 1, gravityCompound: 1.2, gravityRange: 3.8, componentSpacing: 60, numIter: 1500, nodeDimensionsIncludeLabels: true }
        : { name: "grid", padding: 30 }) as any,
    });
    inst.on("tap", "node", (ev) => {
      const n = ev.target;
      if (!n.data("isGroup")) openEntity(n.id());
    });
    if (inst.zoom() > 1.1) { inst.zoom(1.1); inst.center(); }
    cy.current = inst;
    (window as any).__veaGraph = inst;
    return () => inst.destroy();
  }, [data, layout, openEntity]);

  if (data && !data.nodes.filter((n) => !n.isGroup).length) {
    return <Empty title="Nothing to draw for this view yet">Diagrams are generated from repository records and relationships. Capture information with the Architecture Agent to populate them.</Empty>;
  }
  const domains = Array.from(new Set((data?.nodes ?? []).map((n) => n.domain).filter(Boolean)));
  return (
    <div className="relative">
      <div ref={ref} style={{ height }} className="rounded-xl border border-white/[0.06] bg-ink-950/60" aria-label="Architecture diagram" />
      <div className="absolute right-3 top-3 flex gap-1">
        {[
          { icon: <ZoomIn size={14} />, label: "Zoom in", fn: () => cy.current?.zoom(cy.current.zoom() * 1.25) },
          { icon: <ZoomOut size={14} />, label: "Zoom out", fn: () => cy.current?.zoom(cy.current.zoom() / 1.25) },
          { icon: <Maximize2 size={14} />, label: "Fit", fn: () => cy.current?.fit(undefined, 30) },
          { icon: <Download size={14} />, label: "Export PNG", fn: () => {
            const uri = cy.current?.png({ full: true, scale: 2, bg: "#050b1f" });
            if (uri) { const a = document.createElement("a"); a.href = uri; a.download = "architecture-diagram.png"; a.click(); }
          } },
        ].map((b) => <button key={b.label} title={b.label} aria-label={b.label} onClick={b.fn} className="rounded-md border border-white/10 bg-ink-900/90 p-1.5 text-slate-300 hover:text-white">{b.icon}</button>)}
      </div>
      <div className="mt-2 flex flex-wrap items-center gap-x-4 gap-y-1 text-xs text-slate-400">
        {domains.map((d) => (
          <span key={d} className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm" style={{ background: DOMAIN_STYLE[d]?.color }} />{DOMAIN_STYLE[d]?.label ?? d}</span>
        ))}
        <span className="flex items-center gap-1.5"><span className="h-2.5 w-2.5 rounded-sm border border-dashed border-amber-300" />Unverified</span>
        <span className="flex items-center gap-1.5"><span className="w-4 border-t border-dotted border-violet-300" />TO-BE</span>
        <span className="text-slate-500">Click a node to open its profile · scroll to zoom</span>
      </div>
    </div>
  );
}
