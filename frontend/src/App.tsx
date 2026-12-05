import { useCallback, useEffect, useRef, useState } from "react";
import { Network, GitCompare, BarChart3 } from "lucide-react";
import { TopBar, type MainViewTab, type PhaseStep } from "./components/TopBar";
import { TopologyView, type NodeRuntimeInfo } from "./components/TopologyView";
import { ProvenanceDiffView } from "./components/ProvenanceDiffView";
import { BenchmarkConsoleView } from "./components/BenchmarkConsoleView";
import { RightPanel, type RightTab } from "./components/RightPanel";
import type {
  GraphStreamEvent,
  HealthInfo,
  LearningSummary,
  ModalityObservation,
  NodeStatus,
  ProceduralSkill,
  TransferReport,
} from "./types";

const GRAPH_1_NODES = [
  "ingest_multimodal_a",
  "provision_system_a",
  "execute_chaos_a",
  "diagnose_root_cause",
  "abstract_procedural_skills",
  "patch_system_a",
  "verify_patch_a",
  "commit_memory",
];

const GRAPH_2_NODES = [
  "ingest_multimodal_b",
  "analyze_new_domain",
  "retrieve_skills",
  "compile_dual_systems",
  "run_ab_benchmark",
  "heal_compilation",
  "compute_transfer_report",
];

export function App() {
  const [activePhase, setActivePhase] = useState<PhaseStep>("discovery");
  const [mainView, setMainView] = useState<MainViewTab>("topology");
  const [rightTab, setRightTab] = useState<RightTab>("memory");

  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [skills, setSkills] = useState<ProceduralSkill[]>([]);
  const [learningSummary, setLearningSummary] = useState<LearningSummary | null>(null);
  const [transferReport, setTransferReport] = useState<TransferReport | null>(null);

  const [nodeStates, setNodeStates] = useState<Record<string, NodeRuntimeInfo>>({});
  const [activeEdges, setActiveEdges] = useState<Set<string>>(new Set());
  const [events, setEvents] = useState<GraphStreamEvent[]>([]);
  const [isRunning, setIsRunning] = useState(false);
  const [runningLabel, setRunningLabel] = useState("");
  const [errorBanner, setErrorBanner] = useState<string | null>(null);

  const eventSourceRef = useRef<EventSource | null>(null);

  const hydrateFromBackend = useCallback(async () => {
    try {
      const [hRes, sRes] = await Promise.all([fetch("/api/health"), fetch("/api/state")]);
      if (hRes.ok) {
        setHealth(await hRes.json());
      }
      if (sRes.ok) {
        const st = await sRes.json();
        setSkills(st.skills || []);
        if (st.latest_learning?.summary) {
          setLearningSummary(st.latest_learning.summary as LearningSummary);
          setNodeStates((prev) => {
            const next = { ...prev };
            for (const nid of GRAPH_1_NODES) {
              if (!next[nid] || next[nid].status === "idle") {
                next[nid] = {
                  status: nid === "execute_chaos_a" ? "failed" : "passed",
                  message: "Ejecución persistida restaurada desde SQLite.",
                };
              }
            }
            return next;
          });
        }
        if (st.latest_transfer?.summary) {
          setTransferReport(st.latest_transfer.summary as TransferReport);
          setNodeStates((prev) => {
            const next = { ...prev };
            for (const nid of GRAPH_2_NODES) {
              if (nid !== "heal_compilation" && (!next[nid] || next[nid].status === "idle")) {
                next[nid] = {
                  status: "passed",
                  message: "Transferencia persistida restaurada desde SQLite.",
                };
              }
            }
            return next;
          });
        }
      }
    } catch {
      // ignore transient startup poll
    }
  }, []);

  useEffect(() => {
    hydrateFromBackend();
    return () => {
      eventSourceRef.current?.close();
    };
  }, [hydrateFromBackend]);

  const handlePhaseClick = (phase: PhaseStep) => {
    setActivePhase(phase);
    if (phase === "discovery") {
      setMainView("topology");
    } else if (phase === "memory") {
      setRightTab("memory");
    } else if (phase === "transfer") {
      setMainView(transferReport ? "diff" : "topology");
    }
  };

  const resetNodeSubset = (ids: string[]) => {
    setNodeStates((prev) => {
      const next = { ...prev };
      for (const id of ids) {
        next[id] = { status: "idle" };
      }
      return next;
    });
  };

  const connectStream = (streamUrl: string, onDone?: () => void) => {
    eventSourceRef.current?.close();
    const es = new EventSource(streamUrl);
    eventSourceRef.current = es;

    es.onmessage = (msg) => {
      try {
        const ev = JSON.parse(msg.data) as GraphStreamEvent;
        setEvents((prev) => [...prev.slice(-140), ev]);

        if (ev.graph === "learning") setActivePhase("discovery");
        else if (ev.graph === "transfer") setActivePhase("transfer");

        if (ev.event_type === "node_started" && ev.node) {
          setNodeStates((prev) => ({
            ...prev,
            [ev.node!]: {
              status: ev.status === "retrying" ? "retrying" : "running",
              modelUsed: ev.model_used || undefined,
              message: ev.message,
            },
          }));
        }

        if (ev.event_type === "node_completed" && ev.node) {
          const st: NodeStatus =
            ev.status === "failed" ? "failed" : ev.status === "retrying" ? "retrying" : "passed";
          setNodeStates((prev) => ({
            ...prev,
            [ev.node!]: {
              status: st,
              latencyMs: ev.latency_ms ?? undefined,
              modelUsed: ev.model_used || undefined,
              message: ev.message,
              payload: ev.payload,
            },
          }));

          // Hydrate intermediate results immediately
          if (ev.node === "commit_memory" && ev.payload?.summary) {
            setLearningSummary(ev.payload.summary as LearningSummary);
            setActivePhase("memory");
          }
          if (ev.node === "compute_transfer_report" && ev.payload?.report) {
            setTransferReport(ev.payload.report as TransferReport);
          }
        }

        if (ev.event_type === "edge_taken" && ev.payload?.from && ev.payload?.to) {
          const edgeKey = `${ev.payload.from}->${ev.payload.to}`;
          setActiveEdges((prev) => new Set(prev).add(edgeKey));
        }

        if (ev.event_type === "skill_saved" && ev.payload?.skill) {
          const saved = ev.payload.skill as ProceduralSkill;
          setSkills((prev) => {
            const idx = prev.findIndex((s) => s.skill_id === saved.skill_id);
            if (idx >= 0) {
              const copy = [...prev];
              copy[idx] = saved;
              return copy;
            }
            return [...prev, saved].sort((a, b) => a.skill_id.localeCompare(b.skill_id));
          });
        }

        if (ev.event_type === "log" && ev.payload?.skills) {
          setSkills(ev.payload.skills as ProceduralSkill[]);
        }

        if (ev.event_type === "run_completed") {
          es.close();
          setIsRunning(false);
          setRunningLabel("");
          setActiveEdges(new Set());
          hydrateFromBackend();
          if (onDone) onDone();
        }

        if (ev.event_type === "run_error") {
          es.close();
          setIsRunning(false);
          setRunningLabel("");
          setErrorBanner(ev.message);
        }
      } catch {
        // ignore malformed keepalive
      }
    };

    es.onerror = () => {
      es.close();
      setIsRunning(false);
      setRunningLabel("");
    };
  };

  const handleRunLearning = async () => {
    setErrorBanner(null);
    setIsRunning(true);
    setRunningLabel("Aprendiendo AeroDispatch...");
    setMainView("topology");
    setRightTab("stream");
    resetNodeSubset(GRAPH_1_NODES);
    setActiveEdges(new Set(["ingest_multimodal_a->provision_system_a"]));

    try {
      const fd = new FormData();
      const res = await fetch("/api/learning/run", { method: "POST", body: fd });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      connectStream(data.stream_url, () => setRightTab("memory"));
    } catch (err) {
      setIsRunning(false);
      setRunningLabel("");
      setErrorBanner(String(err));
    }
  };

  const handleRunTransferDefault = async () => {
    setErrorBanner(null);
    setIsRunning(true);
    setRunningLabel("Compilando GridBalance...");
    setMainView("topology");
    setRightTab("stream");
    resetNodeSubset(GRAPH_2_NODES);
    setActiveEdges(new Set(["sqlite_memory->retrieve_skills"]));

    try {
      const fd = new FormData();
      fd.append("use_default_grid", "true");
      fd.append("domain_hint", "GridBalance");
      const res = await fetch("/api/transfer/run", { method: "POST", body: fd });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      connectStream(data.stream_url, () => setMainView("diff"));
    } catch (err) {
      setIsRunning(false);
      setRunningLabel("");
      setErrorBanner(String(err));
    }
  };

  const handleRunFullDemo = async () => {
    setErrorBanner(null);
    setIsRunning(true);
    setRunningLabel("Ejecutando Demo Completa...");
    setMainView("topology");
    setRightTab("stream");
    resetNodeSubset([...GRAPH_1_NODES, ...GRAPH_2_NODES]);

    try {
      const res = await fetch("/api/demo/run", { method: "POST" });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      connectStream(data.stream_url, () => setMainView("diff"));
    } catch (err) {
      setIsRunning(false);
      setRunningLabel("");
      setErrorBanner(String(err));
    }
  };

  const handleSubmitWildcard = async (fd: FormData, domainLabel: string) => {
    setErrorBanner(null);
    setIsRunning(true);
    setRunningLabel(`Compilando ${domainLabel}...`);
    setMainView("topology");
    setRightTab("stream");
    resetNodeSubset(GRAPH_2_NODES);
    setActiveEdges(new Set(["sqlite_memory->retrieve_skills"]));

    try {
      const res = await fetch("/api/transfer/run", { method: "POST", body: fd });
      if (!res.ok) throw new Error(await res.text());
      const data = await res.json();
      connectStream(data.stream_url, () => setMainView("diff"));
    } catch (err) {
      setIsRunning(false);
      setRunningLabel("");
      setErrorBanner(String(err));
    }
  };

  const handleResetMemory = async () => {
    eventSourceRef.current?.close();
    setErrorBanner(null);
    await fetch("/api/memory/reset", { method: "POST" });
    setSkills([]);
    setLearningSummary(null);
    setTransferReport(null);
    setNodeStates({});
    setActiveEdges(new Set());
    setEvents([]);
    setActivePhase("discovery");
    setMainView("topology");
    hydrateFromBackend();
  };

  const learnObs: ModalityObservation[] =
    (nodeStates["ingest_multimodal_a"]?.payload?.observations as ModalityObservation[] | undefined) ||
    learningSummary?.observations ||
    [];

  const transferObs: ModalityObservation[] =
    (nodeStates["ingest_multimodal_b"]?.payload?.observations as ModalityObservation[] | undefined) ||
    transferReport?.canonical_spec.observations ||
    [];

  return (
    <div className="h-screen w-screen flex flex-col overflow-hidden bg-canvas">
      <TopBar
        activePhase={activePhase}
        onSelectPhase={handlePhaseClick}
        hasSkills={skills.length > 0}
        isRunning={isRunning}
        runningLabel={runningLabel}
        health={health}
        onRunLearning={handleRunLearning}
        onRunTransferDefault={handleRunTransferDefault}
        onRunFullDemo={handleRunFullDemo}
        onResetMemory={handleResetMemory}
      />

      {errorBanner && (
        <div className="px-4 py-2 bg-fail-bg border-b border-fail-border text-xs text-fail flex items-center justify-between">
          <span className="font-mono">{errorBanner}</span>
          <button
            type="button"
            onClick={() => setErrorBanner(null)}
            className="underline text-[11px] font-medium"
          >
            Cerrar
          </button>
        </div>
      )}

      {/* Main Split Workbench: 65% Left/Center + 35% Right */}
      <main className="flex-1 min-h-0 grid grid-cols-1 lg:grid-cols-12 overflow-hidden">
        {/* Left/Center Main Workspace (8 cols ~ 66%) */}
        <div className="lg:col-span-8 flex flex-col min-h-0 overflow-hidden">
          {/* Sub-navigation for the 3 switchable views */}
          <div className="h-10 shrink-0 bg-surface border-b border-hairline px-3 flex items-center justify-between gap-2">
            <div className="flex items-center gap-1 shrink-0">
              <button
                type="button"
                onClick={() => setMainView("topology")}
                className={`px-2.5 py-1 rounded text-xs font-medium flex items-center gap-1.5 whitespace-nowrap border transition-colors ${
                  mainView === "topology"
                    ? "bg-canvas text-ink-primary border-hairline font-semibold"
                    : "border-transparent text-ink-secondary hover:text-ink-primary"
                }`}
              >
                <Network className="w-3.5 h-3.5 shrink-0" />
                <span>Topología LangGraph en Vivo</span>
              </button>

              <button
                type="button"
                onClick={() => setMainView("diff")}
                className={`px-2.5 py-1 rounded text-xs font-medium flex items-center gap-1.5 whitespace-nowrap border transition-colors ${
                  mainView === "diff"
                    ? "bg-canvas text-ink-primary border-hairline font-semibold"
                    : "border-transparent text-ink-secondary hover:text-ink-primary"
                }`}
              >
                <GitCompare className="w-3.5 h-3.5 shrink-0" />
                <span>Trazabilidad y Diff de Código</span>
              </button>

              <button
                type="button"
                onClick={() => setMainView("benchmark")}
                className={`px-2.5 py-1 rounded text-xs font-medium flex items-center gap-1.5 whitespace-nowrap border transition-colors ${
                  mainView === "benchmark"
                    ? "bg-canvas text-ink-primary border-hairline font-semibold"
                    : "border-transparent text-ink-secondary hover:text-ink-primary"
                }`}
              >
                <BarChart3 className="w-3.5 h-3.5 shrink-0" />
                <span>Benchmark A/B & Consola Pytest</span>
              </button>
            </div>

            <div className="hidden 2xl:flex items-center gap-2 font-mono text-[11px] text-ink-secondary tabular-nums whitespace-nowrap shrink-0">
              {transferReport ? (
                <span>
                  {transferReport.domain_name}: v0 {transferReport.kpis.baseline_pass_rate}% → v1{" "}
                  <strong className="text-pass">{transferReport.kpis.evolved_pass_rate}%</strong>
                </span>
              ) : learningSummary ? (
                <span>
                  AeroDispatch: v0 {learningSummary.initial_execution.pass_rate}% → v1{" "}
                  <strong className="text-pass">{learningSummary.patched_execution.pass_rate}%</strong>
                </span>
              ) : (
                <span>Listo para ejecutar</span>
              )}
            </div>
          </div>

          {/* Active Workspace View */}
          <div className="flex-1 min-h-0 overflow-hidden">
            {mainView === "topology" && (
              <TopologyView
                nodeStates={nodeStates}
                activeEdges={activeEdges}
                skillsCount={skills.length}
                learnObservations={learnObs}
                transferObservations={transferObs}
              />
            )}
            {mainView === "diff" && (
              <ProvenanceDiffView report={transferReport} skills={skills} />
            )}
            {mainView === "benchmark" && (
              <BenchmarkConsoleView
                learningSummary={learningSummary}
                transferReport={transferReport}
              />
            )}
          </div>
        </div>

        {/* Right Panel (4 cols ~ 34%) */}
        <div className="lg:col-span-4 min-h-0 overflow-hidden">
          <RightPanel
            activeTab={rightTab}
            onTabChange={setRightTab}
            skills={skills}
            events={events}
            hasSkills={skills.length > 0}
            isRunning={isRunning}
            onSubmitWildcard={handleSubmitWildcard}
          />
        </div>
      </main>
    </div>
  );
}

export default App;
