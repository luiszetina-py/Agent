import React, { useState } from "react";
import {
  CheckCircle2,
  XCircle,
  Terminal,
  Eye,
  Mic,
  FileText,
  AlertTriangle,
  Maximize2,
  X,
} from "lucide-react";
import type {
  CrossModalDiscrepancy,
  LearningSummary,
  ModalityObservation,
  TransferReport,
} from "../types";

interface BenchmarkConsoleViewProps {
  learningSummary: LearningSummary | null;
  transferReport: TransferReport | null;
}

type ConsoleTab = "a_v0" | "a_v1" | "b_v0" | "b_v1";

export const BenchmarkConsoleView: React.FC<BenchmarkConsoleViewProps> = ({
  learningSummary,
  transferReport,
}) => {
  const [consoleTab, setConsoleTab] = useState<ConsoleTab>(transferReport ? "b_v1" : "a_v0");
  const [evidenceSource, setEvidenceSource] = useState<"B" | "A">(transferReport ? "B" : "A");
  const [zoomedImg, setZoomedImg] = useState<{ url: string; title: string } | null>(null);

  const bRes = transferReport?.baseline_result;
  const eRes = transferReport?.evolved_result;
  const kpis = transferReport?.kpis;

  const activeObservations: ModalityObservation[] =
    evidenceSource === "B" && transferReport
      ? transferReport.canonical_spec.observations
      : learningSummary?.observations || [];

  const activeDiscrepancies: CrossModalDiscrepancy[] =
    evidenceSource === "B" && transferReport
      ? transferReport.canonical_spec.discrepancies
      : learningSummary?.discrepancies || [];

  const consoleContent = (() => {
    if (consoleTab === "a_v0") {
      return learningSummary?.initial_execution.stdout || "Ejecuta Sistema A para ver stdout real de pytest.";
    }
    if (consoleTab === "a_v1") {
      return learningSummary?.patched_execution.stdout || "Ejecuta Sistema A para ver stdout real de pytest parcheado.";
    }
    if (consoleTab === "b_v0") {
      return transferReport?.baseline_result.stdout || "Ejecuta Sistema B para ver stdout real de pytest Baseline v0.";
    }
    return transferReport?.evolved_result.stdout || "Ejecuta Sistema B para ver stdout real de pytest Evolved v1.";
  })();

  const testRows = (() => {
    if (!bRes || !eRes) return [];
    const eMap = new Map(eRes.tests.map((t) => [t.name, t]));
    return bRes.tests.map((bt) => {
      const et = eMap.get(bt.name);
      return {
        name: bt.name,
        v0Status: bt.status,
        v0Ms: bt.duration_ms,
        v1Status: et?.status || "SKIPPED",
        v1Ms: et?.duration_ms ?? 0,
        failureMsg: bt.failure_message,
      };
    });
  })();

  return (
    <div className="h-full overflow-auto p-4 space-y-4">
      {/* KPI Cards */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-3">
        <div className="bg-surface border border-hairline rounded-md p-3">
          <div className="text-[11px] font-medium text-ink-secondary uppercase tracking-wider">
            Tasa de Éxito (v0 → v1)
          </div>
          <div className="mt-1.5 flex items-baseline gap-2 font-mono tabular-nums">
            <span className="text-lg font-semibold text-fail">
              {kpis ? `${kpis.baseline_pass_rate}%` : "—"}
            </span>
            <span className="text-ink-secondary text-xs">→</span>
            <span className="text-xl font-bold text-pass">
              {kpis ? `${kpis.evolved_pass_rate}%` : "—"}
            </span>
          </div>
          <div className="mt-1 text-[11px] font-mono text-pass tabular-nums">
            {kpis ? `+${kpis.delta_pass_rate}% mejora verificada` : "Pendiente de benchmark B"}
          </div>
        </div>

        <div className="bg-surface border border-hairline rounded-md p-3">
          <div className="text-[11px] font-medium text-ink-secondary uppercase tracking-wider">
            Invariantes Protegidos
          </div>
          <div className="mt-1.5 text-2xl font-semibold font-mono text-ink-primary tabular-nums">
            {kpis ? kpis.invariants_protected : learningSummary?.patched_execution.passed ?? "—"}
          </div>
          <div className="mt-1 text-[11px] text-ink-secondary">
            Fallos críticos prevenidos en v1
          </div>
        </div>

        <div className="bg-surface border border-hairline rounded-md p-3">
          <div className="text-[11px] font-medium text-ink-secondary uppercase tracking-wider">
            Skills Reutilizados
          </div>
          <div className="mt-1.5 text-2xl font-semibold font-mono text-xfer tabular-nums">
            {kpis ? kpis.skills_reused : learningSummary?.skills.length ?? 0}
          </div>
          <div className="mt-1 text-[11px] text-ink-secondary">
            {kpis ? `${kpis.total_provenance_lines} líneas trazadas` : "Desde SQLite"}
          </div>
        </div>

        <div className="bg-surface border border-hairline rounded-md p-3">
          <div className="text-[11px] font-medium text-ink-secondary uppercase tracking-wider">
            Modalidades Verificadas
          </div>
          <div className="mt-2 flex items-center gap-1.5">
            {["text", "image", "audio"].map((mod) => {
              const active = (kpis?.modalities_verified ||
                activeObservations.map((o) => o.modality)
              ).includes(mod);
              return (
                <span
                  key={mod}
                  className={`px-2 py-0.5 rounded font-mono text-[11px] font-semibold border ${
                    active
                      ? "bg-pass-bg text-pass border-pass-border"
                      : "bg-canvas text-ink-secondary border-hairline"
                  }`}
                >
                  {mod === "text" ? "TXT" : mod === "image" ? "IMG" : "AUD"}
                </span>
              );
            })}
          </div>
          <div className="mt-1.5 text-[11px] text-ink-secondary">
            Groq gpt-oss-120b + Vision + Whisper
          </div>
        </div>
      </div>

      {/* Multimodal Evidence Strip */}
      <section className="bg-surface border border-hairline rounded-md p-3 space-y-2.5">
        <div className="flex items-center justify-between gap-2">
          <div className="text-xs font-semibold text-ink-primary">
            Evidencia Multimodal Procesada (Entradas Reales + Discrepancias Detectadas)
          </div>
          <div className="flex items-center gap-1 bg-canvas border border-hairline rounded p-0.5">
            <button
              type="button"
              onClick={() => setEvidenceSource("A")}
              className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                evidenceSource === "A"
                  ? "bg-surface text-ink-primary border border-hairline"
                  : "text-ink-secondary"
              }`}
            >
              Sistema A (AeroDispatch)
            </button>
            <button
              type="button"
              onClick={() => setEvidenceSource("B")}
              className={`px-2 py-0.5 rounded text-[11px] font-medium ${
                evidenceSource === "B"
                  ? "bg-surface text-ink-primary border border-hairline"
                  : "text-ink-secondary"
              }`}
            >
              Sistema B ({transferReport?.domain_name || "GridBalance"})
            </button>
          </div>
        </div>

        {activeObservations.length === 0 ? (
          <div className="text-xs text-ink-secondary py-4 text-center">
            No hay observaciones multimodales cargadas todavía para esta fase.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-3 gap-2.5">
            {activeObservations.map((obs, idx) => (
              <div key={idx} className="border border-hairline rounded-md p-2.5 bg-canvas/40 flex flex-col gap-2">
                <div className="flex items-center justify-between gap-1">
                  <div className="flex items-center gap-1.5 text-xs font-semibold text-ink-primary truncate">
                    {obs.modality === "image" && <Eye className="w-3.5 h-3.5 text-xfer shrink-0" />}
                    {obs.modality === "audio" && <Mic className="w-3.5 h-3.5 text-learn shrink-0" />}
                    {obs.modality === "text" && <FileText className="w-3.5 h-3.5 text-ink-secondary shrink-0" />}
                    <span className="font-mono truncate">{obs.source_name}</span>
                  </div>
                  <span className="px-1.5 py-0.5 rounded bg-surface border border-hairline font-mono text-[10px] text-ink-secondary tabular-nums">
                    conf {obs.confidence.toFixed(2)}
                  </span>
                </div>

                {obs.modality === "image" && obs.asset_url && (
                  <button
                    type="button"
                    onClick={() => setZoomedImg({ url: obs.asset_url!, title: obs.source_name })}
                    className="relative group rounded border border-hairline overflow-hidden bg-white"
                  >
                    <img
                      src={obs.asset_url}
                      alt={obs.source_name}
                      className="w-full h-24 object-contain"
                    />
                    <span className="absolute bottom-1 right-1 px-1.5 py-0.5 rounded bg-ink-primary/80 text-white text-[10px] flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity">
                      <Maximize2 className="w-2.5 h-2.5" /> Ampliar
                    </span>
                  </button>
                )}

                {obs.modality === "audio" && obs.asset_url && (
                  <audio controls src={obs.asset_url} className="w-full h-8" />
                )}

                <div className="font-mono text-[10.5px] text-ink-primary bg-surface border border-hairline rounded p-1.5 max-h-20 overflow-auto whitespace-pre-wrap">
                  {obs.raw_content}
                </div>

                <div className="flex items-center justify-between font-mono text-[10px] text-ink-secondary tabular-nums">
                  <span className="truncate">{obs.model_used}</span>
                  <span>{Math.round(obs.latency_ms)} ms</span>
                </div>
              </div>
            ))}
          </div>
        )}

        {activeDiscrepancies.length > 0 && (
          <div className="space-y-1.5">
            {activeDiscrepancies.map((disc, i) => (
              <div
                key={i}
                className="p-2 rounded border border-learn-border bg-learn-bg flex items-start gap-2 text-xs"
              >
                <AlertTriangle className="w-4 h-4 text-learn shrink-0 mt-0.5" />
                <div className="min-w-0">
                  <span className="font-semibold text-ink-primary">
                    Conflicto Cross-Modal ({disc.field}):{" "}
                  </span>
                  <span className="text-ink-primary">{disc.description}</span>
                  <div className="font-mono text-[10.5px] text-ink-secondary mt-0.5">
                    Valores: {JSON.stringify(disc.values)}
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      {/* Test-by-test Comparison Table */}
      {testRows.length > 0 && (
        <section className="bg-surface border border-hairline rounded-md overflow-hidden">
          <div className="px-3 py-2 border-b border-hairline flex items-center justify-between">
            <span className="text-xs font-semibold text-ink-primary">
              Comparativa Prueba por Prueba ({transferReport?.domain_name})
            </span>
            <span className="font-mono text-[11px] text-ink-secondary tabular-nums">
              Suite compartida: test_system_b_adversarial.py
            </span>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full table-fixed text-left border-collapse">
              <thead>
                <tr className="bg-canvas/70 border-b border-hairline text-[11px] font-semibold text-ink-secondary uppercase tracking-wider">
                  <th className="py-2 px-3 w-[34%]">Caso de Prueba Pytest</th>
                  <th className="py-2 px-3 w-[15%]">Baseline (v0)</th>
                  <th className="py-2 px-3 w-[15%]">Evolved (v1)</th>
                  <th className="py-2 px-3 w-[36%]">Diagnóstico / Evidencia</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-hairline text-xs">
                {testRows.map((row) => (
                  <tr key={row.name} className="hover:bg-canvas/40">
                    <td
                      title={row.name}
                      className="py-2 px-3 font-mono text-[11px] text-ink-primary font-medium truncate"
                    >
                      {row.name}
                    </td>
                    <td className="py-2 px-3">
                      {row.v0Status === "PASS" ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-pass-bg border border-pass-border text-pass font-mono text-[11px] font-semibold">
                          <CheckCircle2 className="w-3 h-3" /> PASS
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-fail-bg border border-fail-border text-fail font-mono text-[11px] font-semibold">
                          <XCircle className="w-3 h-3" /> {row.v0Status}
                        </span>
                      )}
                    </td>
                    <td className="py-2 px-3">
                      {row.v1Status === "PASS" ? (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-pass-bg border border-pass-border text-pass font-mono text-[11px] font-semibold">
                          <CheckCircle2 className="w-3 h-3" /> PASS
                        </span>
                      ) : (
                        <span className="inline-flex items-center gap-1 px-2 py-0.5 rounded bg-fail-bg border border-fail-border text-fail font-mono text-[11px] font-semibold">
                          <XCircle className="w-3 h-3" /> {row.v1Status}
                        </span>
                      )}
                    </td>
                    <td
                      title={row.failureMsg || "Invariante protegido por SKL inyectado"}
                      className="py-2 px-3 font-mono text-[10.5px] text-ink-secondary truncate"
                    >
                      {row.v0Status === "PASS" && row.v1Status === "PASS"
                        ? "Flujo nominal validado en ambas variantes"
                        : row.failureMsg?.split("\n")[0] || "Invariante protegido por SKL inyectado"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </section>
      )}

      {/* Real Pytest Console */}
      <section className="bg-surface border border-hairline rounded-md overflow-hidden">
        <div className="px-3 py-2 border-b border-hairline flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-1.5 text-xs font-semibold text-ink-primary">
            <Terminal className="w-3.5 h-3.5 text-ink-secondary" />
            <span>Consola Pytest Real (Subprocess Sandbox)</span>
          </div>
          <div className="flex items-center gap-1 bg-canvas border border-hairline rounded p-0.5">
            {(
              [
                { id: "a_v0", label: "Sistema A Inicial" },
                { id: "a_v1", label: "Sistema A Parcheado" },
                { id: "b_v0", label: "Sistema B v0" },
                { id: "b_v1", label: "Sistema B v1" },
              ] as const
            ).map((tab) => (
              <button
                key={tab.id}
                type="button"
                onClick={() => setConsoleTab(tab.id)}
                className={`px-2 py-1 rounded text-[11px] font-medium transition-colors ${
                  consoleTab === tab.id
                    ? "bg-surface text-ink-primary border border-hairline"
                    : "text-ink-secondary hover:text-ink-primary"
                }`}
              >
                {tab.label}
              </button>
            ))}
          </div>
        </div>
        <pre className="p-3 bg-[#141413] text-[#F6F6F4] font-mono text-[11px] leading-relaxed overflow-auto max-h-64 whitespace-pre-wrap">
          {consoleContent}
        </pre>
      </section>

      {/* Zoom Image Modal */}
      {zoomedImg && (
        <div
          className="fixed inset-0 z-50 bg-ink-primary/70 flex items-center justify-center p-6"
          onClick={() => setZoomedImg(null)}
        >
          <div
            className="bg-surface border border-hairline rounded-md max-w-3xl w-full p-3 space-y-2"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="flex items-center justify-between">
              <span className="font-mono text-xs font-semibold text-ink-primary">{zoomedImg.title}</span>
              <button
                type="button"
                onClick={() => setZoomedImg(null)}
                className="p-1 rounded hover:bg-canvas text-ink-secondary"
              >
                <X className="w-4 h-4" />
              </button>
            </div>
            <img src={zoomedImg.url} alt={zoomedImg.title} className="w-full max-h-[75vh] object-contain rounded border border-hairline" />
          </div>
        </div>
      )}
    </div>
  );
};
