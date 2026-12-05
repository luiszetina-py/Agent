import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  ReactFlow,
  Background,
  Controls,
  Handle,
  Position,
  MarkerType,
  useReactFlow,
  type Node,
  type Edge,
  type NodeProps,
} from "@xyflow/react";
import { X, Database, Eye, Mic, FileText, AlertTriangle, CheckCircle2, Loader2, XCircle } from "lucide-react";
import type { ModalityObservation, NodeStatus } from "../types";

export interface NodeRuntimeInfo {
  status: NodeStatus;
  latencyMs?: number;
  modelUsed?: string;
  message?: string;
  payload?: Record<string, unknown>;
}

interface CustomNodeData extends Record<string, unknown> {
  nodeId: string;
  title: string;
  subtitle: string;
  phase: "A" | "M" | "B";
  modalities?: string[];
  runtime: NodeRuntimeInfo;
}

const STATUS_STYLE: Record<
  NodeStatus,
  { border: string; bg: string; badgeBg: string; badgeText: string; label: string }
> = {
  idle: {
    border: "border-hairline",
    bg: "bg-surface",
    badgeBg: "bg-canvas",
    badgeText: "text-ink-secondary",
    label: "IDLE",
  },
  running: {
    border: "border-xfer",
    bg: "bg-xfer-bg",
    badgeBg: "bg-xfer",
    badgeText: "text-white",
    label: "RUNNING",
  },
  passed: {
    border: "border-pass-border",
    bg: "bg-surface",
    badgeBg: "bg-pass-bg",
    badgeText: "text-pass",
    label: "PASS",
  },
  failed: {
    border: "border-fail-border",
    bg: "bg-fail-bg",
    badgeBg: "bg-fail",
    badgeText: "text-white",
    label: "FAIL",
  },
  retrying: {
    border: "border-learn-border",
    bg: "bg-learn-bg",
    badgeBg: "bg-learn",
    badgeText: "text-white",
    label: "RETRY",
  },
};

const GraphNodeCard: React.FC<NodeProps<Node<CustomNodeData>>> = ({ data, selected }) => {
  const st = data.runtime?.status || "idle";
  const cfg = STATUS_STYLE[st];
  const isMemory = data.phase === "M";

  return (
    <div
      className={`w-[232px] rounded-md border ${cfg.border} ${
        isMemory ? "bg-xfer-bg border-xfer-border" : cfg.bg
      } ${selected ? "ring-2 ring-ink-primary" : ""} px-3 py-2 text-left transition-colors`}
    >
      <Handle type="target" position={Position.Left} className="!w-2 !h-2 !bg-ink-secondary !border-0" />
      <Handle type="source" position={Position.Right} className="!w-2 !h-2 !bg-ink-secondary !border-0" />
      <Handle type="target" position={Position.Top} id="top-t" className="!w-2 !h-2 !bg-ink-secondary !border-0" />
      <Handle type="source" position={Position.Bottom} id="bot-s" className="!w-2 !h-2 !bg-ink-secondary !border-0" />

      <div className="flex items-center justify-between gap-1 mb-1">
        <span className="font-mono text-[9.5px] text-ink-secondary truncate">{data.nodeId}</span>
        <span
          className={`px-1.5 py-0.5 rounded font-mono text-[9px] font-semibold tabular-nums flex items-center gap-1 shrink-0 ${cfg.badgeBg} ${cfg.badgeText}`}
        >
          {st === "running" && <Loader2 className="w-2.5 h-2.5 animate-spin" />}
          {st === "passed" && <CheckCircle2 className="w-2.5 h-2.5" />}
          {st === "failed" && <XCircle className="w-2.5 h-2.5" />}
          {cfg.label}
        </span>
      </div>

      <div className="flex items-center gap-1.5">
        {isMemory && <Database className="w-3.5 h-3.5 text-xfer shrink-0" />}
        <div className="text-xs font-semibold text-ink-primary truncate">{data.title}</div>
      </div>
      <div className="text-[11px] text-ink-secondary truncate mt-0.5">{data.subtitle}</div>

      {(data.modalities || data.runtime?.latencyMs !== undefined) && (
        <div className="mt-1.5 pt-1.5 border-t border-hairline/70 flex items-center justify-between gap-1">
          <div className="flex items-center gap-1">
            {(data.modalities || []).map((mod) => (
              <span
                key={mod}
                className="px-1 py-0.5 rounded bg-canvas border border-hairline font-mono text-[9px] font-medium text-ink-primary"
              >
                {mod}
              </span>
            ))}
          </div>
          {data.runtime?.latencyMs !== undefined && (
            <span className="font-mono text-[10px] text-ink-secondary tabular-nums">
              {Math.round(data.runtime.latencyMs)} ms
            </span>
          )}
        </div>
      )}
    </div>
  );
};

const nodeTypes = { strataNode: GraphNodeCard };

const AutoFitOnResize: React.FC<{ containerRef: React.RefObject<HTMLDivElement | null> }> = ({
  containerRef,
}) => {
  const { fitView } = useReactFlow();
  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const runFit = () => {
      window.requestAnimationFrame(() => {
        fitView({ padding: 0.14, duration: 0 });
      });
    };
    runFit();
    const ro = new ResizeObserver(runFit);
    ro.observe(el);
    return () => ro.disconnect();
  }, [containerRef, fitView]);
  return null;
};

interface TopologyViewProps {
  nodeStates: Record<string, NodeRuntimeInfo>;
  activeEdges: Set<string>;
  skillsCount: number;
  learnObservations: ModalityObservation[];
  transferObservations: ModalityObservation[];
}

export const TopologyView: React.FC<TopologyViewProps> = ({
  nodeStates,
  activeEdges,
  skillsCount,
  learnObservations,
  transferObservations,
}) => {
  const [selectedNodeId, setSelectedNodeId] = useState<string | null>(null);
  const flowContainerRef = useRef<HTMLDivElement | null>(null);

  const nodeCatalog: Array<{
    id: string;
    title: string;
    subtitle: string;
    phase: "A" | "M" | "B";
    x: number;
    y: number;
    modalities?: string[];
  }> = [
    // Row 1 & 2: Graph 1 (LearningGraph - System A)
    { id: "ingest_multimodal_a", title: "Ingesta Multimodal A", subtitle: "Vision + Whisper", phase: "A", x: 20, y: 30, modalities: ["TXT", "IMG", "AUD"] },
    { id: "provision_system_a", title: "Provisionar Sistema A", subtitle: "AeroDispatch v0", phase: "A", x: 295, y: 30 },
    { id: "execute_chaos_a", title: "Ejecutar Chaos Pytest", subtitle: "Concurrencia + Unidades", phase: "A", x: 570, y: 30 },
    { id: "diagnose_root_cause", title: "Diagnóstico Causa Raíz", subtitle: "gpt-oss-120b", phase: "A", x: 845, y: 30 },
    { id: "abstract_procedural_skills", title: "Abstraer Skills", subtitle: "SKL-001 · SKL-002 · SKL-003", phase: "A", x: 845, y: 175 },
    { id: "patch_system_a", title: "Parchear Sistema A", subtitle: "Inyectar invariantes", phase: "A", x: 570, y: 175 },
    { id: "verify_patch_a", title: "Verificar Parche A", subtitle: "Pytest Gate + Retry", phase: "A", x: 295, y: 175 },
    { id: "commit_memory", title: "Commit Memoria", subtitle: "Persistir VERIFIED", phase: "A", x: 20, y: 175 },

    // Central Bridge: SQLite Procedural Memory
    {
      id: "sqlite_memory",
      title: "SQLite Procedural Memory",
      subtitle: `${skillsCount} skills persistidos`,
      phase: "M",
      x: 20,
      y: 325,
    },

    // Row 4 & 5: Graph 2 (TransferSynthesisGraph - System B)
    { id: "ingest_multimodal_b", title: "Ingesta Multimodal B", subtitle: "Todoterreno TXT/IMG/AUD", phase: "B", x: 20, y: 470, modalities: ["TXT", "IMG", "AUD"] },
    { id: "analyze_new_domain", title: "Analizar Nuevo Dominio", subtitle: "CanonicalProblemSpec", phase: "B", x: 295, y: 470 },
    { id: "retrieve_skills", title: "Recuperar Skills", subtitle: "Scoring + TransferPlan", phase: "B", x: 570, y: 470 },
    { id: "compile_dual_systems", title: "Compilar Dual A/B", subtitle: "v0 vs v1 + Provenance", phase: "B", x: 845, y: 470 },
    { id: "run_ab_benchmark", title: "Benchmark Pytest A/B", subtitle: "v0 FAIL vs v1 PASS", phase: "B", x: 845, y: 620 },
    { id: "heal_compilation", title: "Autocurar Compilación", subtitle: "Retry sintaxis/interfaz", phase: "B", x: 570, y: 620 },
    { id: "compute_transfer_report", title: "Reporte & Trazabilidad", subtitle: "Provenance Map + KPIs", phase: "B", x: 295, y: 620 },
  ];

  const nodes: Node<CustomNodeData>[] = useMemo(
    () =>
      nodeCatalog.map((item) => ({
        id: item.id,
        type: "strataNode",
        position: { x: item.x, y: item.y },
        data: {
          nodeId: item.id,
          title: item.title,
          subtitle: item.subtitle,
          phase: item.phase,
          modalities: item.modalities,
          runtime:
            item.id === "sqlite_memory"
              ? {
                  status: skillsCount > 0 ? "passed" : "idle",
                  message: `${skillsCount} habilidades procedimentales almacenadas en procedural_memory.db`,
                }
              : nodeStates[item.id] || { status: "idle" },
        },
      })),
    [nodeStates, skillsCount]
  );

  const edgeSpecs: Array<{
    id: string;
    source: string;
    target: string;
    label?: string;
    dashed?: boolean;
    sourceHandle?: string;
    targetHandle?: string;
  }> = [
    { id: "e-1", source: "ingest_multimodal_a", target: "provision_system_a" },
    { id: "e-2", source: "provision_system_a", target: "execute_chaos_a" },
    { id: "e-3", source: "execute_chaos_a", target: "diagnose_root_cause" },
    { id: "e-4", source: "diagnose_root_cause", target: "abstract_procedural_skills", sourceHandle: "bot-s", targetHandle: "top-t" },
    { id: "e-5", source: "abstract_procedural_skills", target: "patch_system_a" },
    { id: "e-6", source: "patch_system_a", target: "verify_patch_a" },
    { id: "e-retry-a", source: "verify_patch_a", target: "patch_system_a", label: "retry", dashed: true, sourceHandle: "bot-s", targetHandle: "bot-s" },
    { id: "e-7", source: "verify_patch_a", target: "commit_memory" },
    { id: "e-mem-1", source: "commit_memory", target: "sqlite_memory", sourceHandle: "bot-s", targetHandle: "top-t" },
    { id: "e-mem-2", source: "sqlite_memory", target: "retrieve_skills", label: "transferencia", dashed: true },

    { id: "e-b1", source: "ingest_multimodal_b", target: "analyze_new_domain" },
    { id: "e-b2", source: "analyze_new_domain", target: "retrieve_skills" },
    { id: "e-b3", source: "retrieve_skills", target: "compile_dual_systems" },
    { id: "e-b4", source: "compile_dual_systems", target: "run_ab_benchmark", sourceHandle: "bot-s", targetHandle: "top-t" },
    { id: "e-heal-b", source: "run_ab_benchmark", target: "heal_compilation", label: "heal", dashed: true },
    { id: "e-heal-back", source: "heal_compilation", target: "run_ab_benchmark", dashed: true, sourceHandle: "bot-s", targetHandle: "bot-s" },
    { id: "e-b5", source: "run_ab_benchmark", target: "compute_transfer_report" },
  ];

  const edges: Edge[] = useMemo(
    () =>
      edgeSpecs.map((sp) => {
        const isActive = activeEdges.has(`${sp.source}->${sp.target}`) || activeEdges.has(sp.id);
        return {
          id: sp.id,
          source: sp.source,
          target: sp.target,
          sourceHandle: sp.sourceHandle,
          targetHandle: sp.targetHandle,
          label: sp.label,
          animated: isActive,
          style: {
            stroke: isActive ? "#1D4ED8" : sp.dashed ? "#B45309" : "#9E9E97",
            strokeWidth: isActive ? 2 : 1.25,
            strokeDasharray: sp.dashed ? "5 4" : undefined,
          },
          labelStyle: { fontSize: 10, fontFamily: "JetBrains Mono", fill: "#64645F" },
          labelBgStyle: { fill: "#F6F6F4", fillOpacity: 0.9 },
          markerEnd: {
            type: MarkerType.ArrowClosed,
            width: 14,
            height: 14,
            color: isActive ? "#1D4ED8" : sp.dashed ? "#B45309" : "#9E9E97",
          },
        };
      }),
    [activeEdges]
  );

  const selectedCatalog = nodeCatalog.find((n) => n.id === selectedNodeId);
  const selectedRuntime = selectedNodeId ? nodeStates[selectedNodeId] : undefined;
  const inspectorObservations =
    selectedNodeId === "ingest_multimodal_a"
      ? learnObservations
      : selectedNodeId === "ingest_multimodal_b"
      ? transferObservations
      : [];

  return (
    <div className="relative w-full h-full flex flex-col">
      <div ref={flowContainerRef} className="flex-1 min-h-0">
        <ReactFlow
          nodes={nodes}
          edges={edges}
          nodeTypes={nodeTypes}
          fitView
          fitViewOptions={{ padding: 0.14 }}
          onNodeClick={(_, node) => setSelectedNodeId(node.id)}
          proOptions={{ hideAttribution: true }}
        >
          <AutoFitOnResize containerRef={flowContainerRef} />
          <Background color="#DCDCD6" gap={20} size={1} />
          <Controls className="!bg-surface !border !border-hairline !shadow-none !rounded-md" />
        </ReactFlow>
      </div>

      {/* Node Inspector Drawer */}
      {selectedNodeId && (
        <div className="h-60 shrink-0 border-t border-hairline bg-surface flex flex-col">
          <div className="px-3 py-2 border-b border-hairline flex items-center justify-between">
            <div className="flex items-center gap-2">
              <span className="font-mono text-xs font-semibold text-ink-primary">{selectedNodeId}</span>
              <span className="text-xs text-ink-secondary">{selectedCatalog?.title}</span>
              {selectedRuntime?.modelUsed && (
                <span className="px-1.5 py-0.5 rounded bg-canvas border border-hairline font-mono text-[10px] text-ink-secondary">
                  {selectedRuntime.modelUsed}
                </span>
              )}
              {selectedRuntime?.latencyMs !== undefined && (
                <span className="font-mono text-[11px] text-ink-secondary tabular-nums">
                  {Math.round(selectedRuntime.latencyMs)} ms
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => setSelectedNodeId(null)}
              className="p-1 rounded hover:bg-canvas text-ink-secondary"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="flex-1 overflow-auto p-3 grid grid-cols-1 lg:grid-cols-2 gap-3">
            {/* Multimodal Media Preview if sensory node */}
            {inspectorObservations.length > 0 && (
              <div className="space-y-2">
                <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-secondary">
                  Evidencia Sensorial Procesada en Vivo
                </div>
                {inspectorObservations.map((obs, idx) => (
                  <div key={idx} className="p-2.5 rounded-md border border-hairline bg-canvas/60 space-y-1.5">
                    <div className="flex items-center justify-between">
                      <div className="flex items-center gap-1.5 text-xs font-medium text-ink-primary">
                        {obs.modality === "image" && <Eye className="w-3.5 h-3.5 text-xfer" />}
                        {obs.modality === "audio" && <Mic className="w-3.5 h-3.5 text-learn" />}
                        {obs.modality === "text" && <FileText className="w-3.5 h-3.5 text-ink-secondary" />}
                        <span className="font-mono">{obs.source_name}</span>
                      </div>
                      <span className="font-mono text-[10px] text-ink-secondary tabular-nums">
                        {obs.model_used} · conf {obs.confidence.toFixed(2)}
                      </span>
                    </div>

                    {obs.modality === "image" && obs.asset_url && (
                      <img
                        src={obs.asset_url}
                        alt={obs.source_name}
                        className="max-h-24 rounded border border-hairline object-contain bg-white"
                      />
                    )}
                    {obs.modality === "audio" && obs.asset_url && (
                      <audio controls src={obs.asset_url} className="w-full h-8" />
                    )}
                    <div className="font-mono text-[11px] text-ink-primary bg-surface border border-hairline rounded p-1.5 whitespace-pre-wrap">
                      {obs.raw_content}
                    </div>
                  </div>
                ))}
              </div>
            )}

            {/* JSON State Snapshot */}
            <div className={inspectorObservations.length > 0 ? "" : "lg:col-span-2"}>
              <div className="text-[11px] font-semibold uppercase tracking-wider text-ink-secondary mb-1.5 flex items-center gap-1.5">
                {selectedRuntime?.status === "failed" && <AlertTriangle className="w-3.5 h-3.5 text-fail" />}
                Estado JSON del Nodo
              </div>
              <pre className="font-mono text-[11px] leading-relaxed bg-canvas border border-hairline rounded-md p-2.5 overflow-auto max-h-40 text-ink-primary">
                {JSON.stringify(
                  {
                    status: selectedRuntime?.status || "idle",
                    message: selectedRuntime?.message || "Nodo listo en espera de ejecución.",
                    payload: selectedRuntime?.payload || {},
                  },
                  null,
                  2
                )}
              </pre>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
