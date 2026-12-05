import React, { useMemo, useState } from "react";
import { GitCompare, ArrowUpRight, X, ShieldCheck, AlertTriangle } from "lucide-react";
import type { ProceduralSkill, ProvenanceLink, TransferReport } from "../types";

interface ProvenanceDiffViewProps {
  report: TransferReport | null;
  skills: ProceduralSkill[];
}

export const ProvenanceDiffView: React.FC<ProvenanceDiffViewProps> = ({ report, skills }) => {
  const [selectedSkillId, setSelectedSkillId] = useState<string | null>(null);

  const baselineLines = useMemo(
    () => (report?.baseline_code || "").split("\n"),
    [report?.baseline_code]
  );
  const evolvedLines = useMemo(
    () => (report?.evolved_code || "").split("\n"),
    [report?.evolved_code]
  );

  const activeProvenance: ProvenanceLink | undefined = useMemo(
    () => report?.provenance_map.find((p) => p.skill_id === selectedSkillId),
    [report?.provenance_map, selectedSkillId]
  );

  const activeSkill: ProceduralSkill | undefined = useMemo(
    () => skills.find((s) => s.skill_id === selectedSkillId),
    [skills, selectedSkillId]
  );

  if (!report) {
    return (
      <div className="h-full flex items-center justify-center p-8 text-center">
        <div className="max-w-md space-y-2">
          <GitCompare className="w-7 h-7 text-ink-secondary mx-auto" />
          <div className="text-sm font-semibold text-ink-primary">
            Sin comparación de código compilado todavía
          </div>
          <p className="text-xs text-ink-secondary leading-relaxed">
            Ejecuta el Grafo 1 (AeroDispatch) y luego el Grafo 2 (GridBalance o un Reto del Jurado)
            para inspeccionar el código Python real de Baseline v0 vs Evolved v1 con trazabilidad línea por línea.
          </p>
        </div>
      </div>
    );
  }

  const extractSkillTag = (line: string): string | null => {
    const m = line.match(/\[\s*PROVENANCE:\s*(SKL-\d+)\s*\]/i);
    return m ? m[1].toUpperCase() : null;
  };

  return (
    <div className="h-full flex flex-col overflow-hidden">
      {/* Summary Header Bar */}
      <div className="px-4 py-2.5 bg-surface border-b border-hairline flex flex-wrap items-center justify-between gap-2 shrink-0">
        <div className="flex items-center gap-2">
          <span className="text-xs font-semibold text-ink-primary">
            {report.domain_name} · Trazabilidad de Compilación Dual
          </span>
          <span className="px-2 py-0.5 rounded bg-canvas border border-hairline font-mono text-[11px] text-ink-secondary tabular-nums">
            {baselineLines.length}L v0 vs {evolvedLines.length}L v1
          </span>
        </div>

        <div className="flex items-center gap-1.5 flex-wrap">
          {report.provenance_map.map((prov) => (
            <button
              key={prov.skill_id}
              type="button"
              onClick={() =>
                setSelectedSkillId((cur) => (cur === prov.skill_id ? null : prov.skill_id))
              }
              className={`px-2 py-1 rounded text-[11px] font-mono font-medium border flex items-center gap-1 transition-colors ${
                selectedSkillId === prov.skill_id
                  ? "bg-xfer text-white border-xfer"
                  : "bg-xfer-bg text-xfer border-xfer-border hover:bg-blue-100/70"
              }`}
            >
              <span>{prov.skill_id}</span>
              <span className="opacity-75 tabular-nums">
                ({prov.target_lines.length}L)
              </span>
              <ArrowUpRight className="w-3 h-3" />
            </button>
          ))}
        </div>
      </div>

      {/* Side-by-Side Real Code Comparison */}
      <div className="flex-1 min-h-0 grid grid-cols-2 divide-x divide-hairline overflow-hidden">
        {/* Left: Baseline v0 */}
        <div className="flex flex-col min-h-0 bg-surface">
          <div className="px-3 py-1.5 bg-fail-bg/60 border-b border-hairline flex items-center justify-between shrink-0">
            <span className="font-mono text-[11px] font-semibold text-ink-primary">
              system_b_baseline.py (v0 · Sin Memoria)
            </span>
            <span className="px-1.5 py-0.5 rounded bg-fail-bg border border-fail-border font-mono text-[10px] font-semibold text-fail tabular-nums">
              {report.baseline_result.passed}/{report.baseline_result.total} PASS
            </span>
          </div>
          <div className="flex-1 overflow-auto p-2 font-mono text-[11.5px] leading-5">
            {baselineLines.map((line, idx) => (
              <div key={idx} className="flex hover:bg-canvas/70 px-1 rounded">
                <span className="w-8 shrink-0 text-right pr-3 text-ink-secondary/60 select-none tabular-nums">
                  {idx + 1}
                </span>
                <pre className="whitespace-pre text-ink-primary">{line || " "}</pre>
              </div>
            ))}
          </div>
        </div>

        {/* Right: Evolved v1 with clickable PROVENANCE highlights */}
        <div className="flex flex-col min-h-0 bg-surface">
          <div className="px-3 py-1.5 bg-pass-bg/60 border-b border-hairline flex items-center justify-between shrink-0">
            <span className="font-mono text-[11px] font-semibold text-ink-primary">
              system_b_evolved.py (v1 · Aprendizaje Transferido)
            </span>
            <span className="px-1.5 py-0.5 rounded bg-pass-bg border border-pass-border font-mono text-[10px] font-semibold text-pass tabular-nums">
              {report.evolved_result.passed}/{report.evolved_result.total} PASS
            </span>
          </div>
          <div className="flex-1 overflow-auto p-2 font-mono text-[11.5px] leading-5">
            {evolvedLines.map((line, idx) => {
              const skillTag = extractSkillTag(line);
              const isSelected = skillTag && skillTag === selectedSkillId;
              return (
                <div
                  key={idx}
                  className={`flex items-start px-1 rounded ${
                    skillTag
                      ? isSelected
                        ? "bg-blue-100 border-l-2 border-xfer"
                        : "bg-xfer-bg border-l-2 border-xfer-border"
                      : "hover:bg-canvas/70"
                  }`}
                >
                  <span className="w-8 shrink-0 text-right pr-3 text-ink-secondary/60 select-none tabular-nums">
                    {idx + 1}
                  </span>
                  <div className="flex-1 min-w-0 flex items-center justify-between gap-2">
                    <pre className="whitespace-pre text-ink-primary">{line || " "}</pre>
                    {skillTag && (
                      <button
                        type="button"
                        onClick={() => setSelectedSkillId(skillTag)}
                        className="shrink-0 px-1.5 py-0.5 rounded bg-surface border border-xfer-border text-xfer font-sans text-[10px] font-medium hover:bg-xfer hover:text-white transition-colors"
                      >
                        Heredado de AeroDispatch · {skillTag}
                      </button>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      </div>

      {/* Provenance Traceability Drawer */}
      {activeProvenance && (
        <div className="h-52 shrink-0 border-t border-xfer-border bg-surface p-3 overflow-auto">
          <div className="flex items-start justify-between gap-3 mb-2">
            <div>
              <div className="flex items-center gap-2">
                <span className="px-1.5 py-0.5 rounded bg-xfer text-white font-mono text-[10px] font-semibold">
                  {activeProvenance.skill_id}
                </span>
                <span className="text-xs font-semibold text-ink-primary">
                  {activeProvenance.skill_title}
                </span>
                <span className="text-[11px] text-ink-secondary">
                  Origen: <strong className="text-ink-primary">{activeProvenance.origin_domain}</strong>
                </span>
              </div>
              <p className="text-xs text-ink-secondary mt-1">{activeProvenance.origin_evidence}</p>
            </div>
            <button
              type="button"
              onClick={() => setSelectedSkillId(null)}
              className="p-1 rounded hover:bg-canvas text-ink-secondary"
            >
              <X className="w-3.5 h-3.5" />
            </button>
          </div>

          <div className="grid grid-cols-1 lg:grid-cols-3 gap-2.5 text-xs">
            <div className="p-2 rounded border border-fail-border bg-fail-bg/40">
              <div className="flex items-center gap-1 font-semibold text-fail text-[11px] mb-1">
                <AlertTriangle className="w-3 h-3" />
                Traceback Original en Sistema A
              </div>
              <pre className="font-mono text-[10.5px] text-ink-primary whitespace-pre-wrap max-h-24 overflow-auto">
                {activeProvenance.origin_traceback ||
                  activeSkill?.origin_traceback_excerpt ||
                  "Capturado en ejecución real de pytest sobre AeroDispatch."}
              </pre>
            </div>

            <div className="p-2 rounded border border-xfer-border bg-xfer-bg/40">
              <div className="font-semibold text-xfer text-[11px] mb-1">
                Líneas Inyectadas en {report.domain_name} (v1)
              </div>
              <div className="font-mono text-[10.5px] text-ink-primary space-y-0.5 max-h-24 overflow-auto">
                {activeProvenance.code_excerpts.length > 0 ? (
                  activeProvenance.code_excerpts.map((ex, i) => <div key={i}>{ex}</div>)
                ) : (
                  <div>Líneas: {activeProvenance.target_lines.join(", ") || "Detectadas en módulo"}</div>
                )}
              </div>
            </div>

            <div className="p-2 rounded border border-pass-border bg-pass-bg/40 min-w-0">
              <div className="flex items-center gap-1 font-semibold text-pass text-[11px] mb-1">
                <ShieldCheck className="w-3 h-3 shrink-0" />
                <span>Tests Corregidos (FAIL en v0 → PASS en v1)</span>
              </div>
              <div className="space-y-1">
                {activeProvenance.tests_fixed.map((tname) => (
                  <div
                    key={tname}
                    className="font-mono text-[10.5px] px-1.5 py-0.5 rounded bg-surface border border-pass-border text-ink-primary break-all"
                  >
                    {tname}
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}
    </div>
  );
};
