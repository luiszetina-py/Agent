import React from "react";
import { Play, RotateCcw, Layers, Cpu, CheckCircle2, AlertCircle } from "lucide-react";
import type { HealthInfo } from "../types";

export type PhaseStep = "discovery" | "memory" | "transfer";
export type MainViewTab = "topology" | "diff" | "benchmark";

interface TopBarProps {
  activePhase: PhaseStep;
  onSelectPhase: (phase: PhaseStep) => void;
  hasSkills: boolean;
  isRunning: boolean;
  runningLabel: string;
  health: HealthInfo | null;
  onRunLearning: () => void;
  onRunTransferDefault: () => void;
  onRunFullDemo: () => void;
  onResetMemory: () => void;
}

export const TopBar: React.FC<TopBarProps> = ({
  activePhase,
  onSelectPhase,
  hasSkills,
  isRunning,
  runningLabel,
  health,
  onRunLearning,
  onRunTransferDefault,
  onRunFullDemo,
  onResetMemory,
}) => {
  const phaseItems: Array<{ id: PhaseStep; label: string }> = [
    { id: "discovery", label: "01 · Descubrimiento (Sistema A)" },
    { id: "memory", label: "02 · Memoria Procedimental" },
    { id: "transfer", label: "03 · Transferencia A/B (Sistema B)" },
  ];

  const isHealthy = health?.status === "ok";

  return (
    <header className="shrink-0 bg-surface border-b border-hairline">
      {/* Row 1: Brand + Primary Execution Controls */}
      <div className="h-[52px] px-4 flex items-center justify-between gap-4">
        <div className="flex items-center gap-2.5 shrink-0">
          <div className="w-7 h-7 rounded-md bg-ink-primary text-white flex items-center justify-center font-mono text-xs font-semibold tracking-tight shrink-0">
            ST
          </div>
          <div className="leading-tight whitespace-nowrap">
            <div className="text-sm font-semibold tracking-tight text-ink-primary">STRATA</div>
            <div className="font-mono text-[10px] tracking-wider text-ink-secondary uppercase">
              Multimodal LangGraph Meta-Learning Engine
            </div>
          </div>
        </div>

        <div className="flex items-center gap-2 shrink-0">
          <button
            type="button"
            disabled={isRunning}
            onClick={onRunLearning}
            className="px-2.5 py-1.5 rounded-md border border-hairline bg-surface hover:bg-canvas text-ink-primary text-xs font-medium flex items-center gap-1.5 whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            <Play className="w-3.5 h-3.5 text-learn shrink-0" />
            <span>1. Ejecutar & Aprender (AeroDispatch)</span>
          </button>

          <button
            type="button"
            disabled={isRunning || !hasSkills}
            onClick={onRunTransferDefault}
            title={!hasSkills ? "Ejecuta primero Sistema A para aprender habilidades" : ""}
            className="px-2.5 py-1.5 rounded-md border border-xfer-border bg-xfer-bg hover:bg-blue-100/70 text-xfer text-xs font-medium flex items-center gap-1.5 whitespace-nowrap disabled:opacity-45 disabled:cursor-not-allowed transition-colors"
          >
            <Layers className="w-3.5 h-3.5 shrink-0" />
            <span>2. Compilar & Probar (GridBalance)</span>
          </button>

          <button
            type="button"
            disabled={isRunning}
            onClick={onRunFullDemo}
            className="px-3 py-1.5 rounded-md bg-ink-primary hover:bg-neutral-800 text-white text-xs font-medium flex items-center gap-1.5 whitespace-nowrap disabled:opacity-50 disabled:cursor-not-allowed transition-colors"
          >
            <Play className="w-3.5 h-3.5 shrink-0" />
            <span>{isRunning ? runningLabel || "Ejecutando..." : "Demo Completa"}</span>
          </button>

          <button
            type="button"
            disabled={isRunning}
            onClick={onResetMemory}
            title="Reiniciar memoria SQLite"
            className="px-2.5 py-1.5 rounded-md border border-hairline bg-surface hover:bg-fail-bg hover:border-fail-border hover:text-fail text-ink-secondary text-xs font-medium flex items-center gap-1 whitespace-nowrap disabled:opacity-50 transition-colors"
          >
            <RotateCcw className="w-3.5 h-3.5 shrink-0" />
            <span>Reiniciar Memoria</span>
          </button>
        </div>
      </div>

      {/* Row 2: 3-Phase Stepper + Active Groq Stack */}
      <div className="h-8 px-4 bg-canvas/70 border-t border-hairline flex items-center justify-between gap-3">
        <nav aria-label="Fases" className="flex items-center gap-1 shrink-0">
          {phaseItems.map((item, idx) => {
            const active = activePhase === item.id;
            return (
              <React.Fragment key={item.id}>
                <button
                  type="button"
                  onClick={() => onSelectPhase(item.id)}
                  className={`px-2 py-0.5 rounded text-[11px] font-medium whitespace-nowrap transition-colors ${
                    active
                      ? "bg-surface text-ink-primary border border-hairline font-semibold"
                      : "text-ink-secondary hover:text-ink-primary border border-transparent"
                  }`}
                >
                  {item.label}
                </button>
                {idx < phaseItems.length - 1 && (
                  <span className="text-ink-secondary/40 text-xs px-0.5 select-none">→</span>
                )}
              </React.Fragment>
            );
          })}
        </nav>

        <div className="flex items-center gap-1.5 shrink-0 whitespace-nowrap">
          {isHealthy ? (
            <CheckCircle2 className="w-3.5 h-3.5 text-pass shrink-0" />
          ) : (
            <AlertCircle className="w-3.5 h-3.5 text-fail shrink-0" />
          )}
          <span className="font-mono text-[11px] text-ink-secondary flex items-center gap-1">
            <Cpu className="w-3 h-3 shrink-0" />
            Groq · gpt-oss-120b + Vision + Whisper
          </span>
        </div>
      </div>
    </header>
  );
};
