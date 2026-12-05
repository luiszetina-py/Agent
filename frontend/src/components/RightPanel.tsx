import React, { useEffect, useRef, useState } from "react";
import {
  Database,
  Activity,
  ImagePlus,
  Mic,
  Square,
  Upload,
  Send,
  X,
  CheckCircle2,
  ArrowRightLeft,
} from "lucide-react";
import type { GraphStreamEvent, ProceduralSkill } from "../types";

export type RightTab = "memory" | "stream";

interface RightPanelProps {
  activeTab: RightTab;
  onTabChange: (tab: RightTab) => void;
  skills: ProceduralSkill[];
  events: GraphStreamEvent[];
  hasSkills: boolean;
  isRunning: boolean;
  onSubmitWildcard: (formData: FormData, domainLabel: string) => void;
}

const SUGGESTION_CHIPS = [
  "Motor de Devoluciones E-Commerce con Tickets Foto + Webhooks Duplicados",
  "Asignación de Clúster GPU Multi-Tenant",
  "Triage y Reserva de Quirófanos por Voz + Historial",
];

export const RightPanel: React.FC<RightPanelProps> = ({
  activeTab,
  onTabChange,
  skills,
  events,
  hasSkills,
  isRunning,
  onSubmitWildcard,
}) => {
  const [textInput, setTextInput] = useState("");
  const [imageFile, setImageFile] = useState<File | null>(null);
  const [imagePreviewUrl, setImagePreviewUrl] = useState<string | null>(null);
  const [audioFile, setAudioFile] = useState<File | null>(null);
  const [audioPreviewUrl, setAudioPreviewUrl] = useState<string | null>(null);
  const [isDragging, setIsDragging] = useState(false);

  const [isRecording, setIsRecording] = useState(false);
  const [recSeconds, setRecSeconds] = useState(0);
  const [micNotice, setMicNotice] = useState<string | null>(null);

  const mediaRecorderRef = useRef<MediaRecorder | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const chunksRef = useRef<Blob[]>([]);
  const timerRef = useRef<number | null>(null);

  const imageInputRef = useRef<HTMLInputElement | null>(null);
  const audioInputRef = useRef<HTMLInputElement | null>(null);
  const streamEndRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (activeTab === "stream") {
      streamEndRef.current?.scrollIntoView({ behavior: "smooth" });
    }
  }, [events.length, activeTab]);

  useEffect(() => {
    return () => {
      if (timerRef.current) window.clearInterval(timerRef.current);
      if (imagePreviewUrl) URL.revokeObjectURL(imagePreviewUrl);
      if (audioPreviewUrl) URL.revokeObjectURL(audioPreviewUrl);
    };
  }, [imagePreviewUrl, audioPreviewUrl]);

  const attachImage = (file: File) => {
    if (imagePreviewUrl) URL.revokeObjectURL(imagePreviewUrl);
    setImageFile(file);
    setImagePreviewUrl(URL.createObjectURL(file));
  };

  const attachAudio = (file: File) => {
    if (audioPreviewUrl) URL.revokeObjectURL(audioPreviewUrl);
    setAudioFile(file);
    setAudioPreviewUrl(URL.createObjectURL(file));
    setMicNotice(null);
  };

  const clearImage = () => {
    if (imagePreviewUrl) URL.revokeObjectURL(imagePreviewUrl);
    setImageFile(null);
    setImagePreviewUrl(null);
  };

  const clearAudio = () => {
    if (audioPreviewUrl) URL.revokeObjectURL(audioPreviewUrl);
    setAudioFile(null);
    setAudioPreviewUrl(null);
  };

  const toggleRecording = async () => {
    if (isRecording) {
      mediaRecorderRef.current?.stop();
      setIsRecording(false);
      if (timerRef.current) {
        window.clearInterval(timerRef.current);
        timerRef.current = null;
      }
      return;
    }

    setMicNotice(null);
    if (!navigator.mediaDevices || !navigator.mediaDevices.getUserMedia || typeof MediaRecorder === "undefined") {
      setMicNotice("Micrófono no disponible en este navegador/contexto; usa 'Subir Audio' (.mp3/.wav/.webm).");
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      mediaStreamRef.current = stream;
      const mimeType = MediaRecorder.isTypeSupported("audio/webm")
        ? "audio/webm"
        : MediaRecorder.isTypeSupported("audio/mp4")
        ? "audio/mp4"
        : "";
      const recorder = mimeType ? new MediaRecorder(stream, { mimeType }) : new MediaRecorder(stream);
      chunksRef.current = [];

      recorder.ondataavailable = (ev) => {
        if (ev.data && ev.data.size > 0) chunksRef.current.push(ev.data);
      };

      recorder.onstop = () => {
        const finalType = recorder.mimeType || "audio/webm";
        const ext = finalType.includes("mp4") ? "mp4" : finalType.includes("ogg") ? "ogg" : "webm";
        const blob = new Blob(chunksRef.current, { type: finalType });
        const recordedFile = new File([blob], `jurado_mic_${Date.now()}.${ext}`, { type: finalType });
        attachAudio(recordedFile);
        mediaStreamRef.current?.getTracks().forEach((t) => t.stop());
        mediaStreamRef.current = null;
      };

      mediaRecorderRef.current = recorder;
      recorder.start();
      setRecSeconds(0);
      setIsRecording(true);
      timerRef.current = window.setInterval(() => {
        setRecSeconds((s) => s + 1);
      }, 1000);
    } catch {
      setMicNotice("Permiso de micrófono denegado o sin dispositivo; usa 'Subir Audio' sin problema.");
    }
  };

  const handleSubmit = (overrideText?: string) => {
    const finalText = (overrideText !== undefined ? overrideText : textInput).trim();
    if (!finalText && !imageFile && !audioFile) return;

    const fd = new FormData();
    fd.append("domain_hint", finalText.slice(0, 60) || "WildcardSystemB");
    fd.append("text_input", finalText);
    fd.append("use_default_grid", "false");
    if (imageFile) fd.append("image", imageFile);
    if (audioFile) fd.append("audio", audioFile);

    onSubmitWildcard(fd, finalText.slice(0, 40) || "Reto Multimodal");
  };

  const formatTimer = (sec: number) => {
    const m = String(Math.floor(sec / 60)).padStart(2, "0");
    const s = String(sec % 60).padStart(2, "0");
    return `${m}:${s}`;
  };

  return (
    <aside className="h-full bg-surface border-l border-hairline flex flex-col overflow-hidden">
      {/* Top Tabs */}
      <div className="px-3 pt-2.5 pb-2 border-b border-hairline flex items-center gap-1.5 shrink-0">
        <button
          type="button"
          onClick={() => onTabChange("memory")}
          className={`flex-1 py-1.5 px-2.5 rounded-md text-xs font-medium flex items-center justify-center gap-1.5 border transition-colors ${
            activeTab === "memory"
              ? "bg-canvas text-ink-primary border-hairline font-semibold"
              : "bg-surface text-ink-secondary border-transparent hover:text-ink-primary"
          }`}
        >
          <Database className="w-3.5 h-3.5" />
          <span>Memoria Aprendida</span>
          <span className="font-mono text-[10px] px-1.5 py-0.2 rounded bg-surface border border-hairline tabular-nums">
            {skills.length}
          </span>
        </button>

        <button
          type="button"
          onClick={() => onTabChange("stream")}
          className={`flex-1 py-1.5 px-2.5 rounded-md text-xs font-medium flex items-center justify-center gap-1.5 border transition-colors ${
            activeTab === "stream"
              ? "bg-canvas text-ink-primary border-hairline font-semibold"
              : "bg-surface text-ink-secondary border-transparent hover:text-ink-primary"
          }`}
        >
          <Activity className="w-3.5 h-3.5" />
          <span>Stream de Agentes</span>
          <span className="font-mono text-[10px] px-1.5 py-0.2 rounded bg-surface border border-hairline tabular-nums">
            {events.length}
          </span>
        </button>
      </div>

      {/* Scrollable Middle Area */}
      <div className="flex-1 min-h-0 overflow-auto p-3 space-y-2.5 bg-canvas/40">
        {activeTab === "memory" ? (
          skills.length === 0 ? (
            <div className="h-full flex flex-col items-center justify-center text-center p-6 text-xs text-ink-secondary space-y-1.5">
              <Database className="w-6 h-6 text-ink-secondary/60" />
              <div className="font-medium text-ink-primary">Bóveda SQLite vacía</div>
              <p>
                Ejecuta <span className="font-mono">1. Ejecutar & Aprender (AeroDispatch)</span> para
                capturar fallos multimodales reales y persistir invariantes verificados.
              </p>
            </div>
          ) : (
            skills.map((skill) => {
              const isReused = skill.reused_in_domains && skill.reused_in_domains.length > 0;
              return (
                <article
                  key={skill.skill_id}
                  className="bg-surface border border-hairline rounded-md p-3 space-y-2"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="flex items-center gap-1.5 flex-wrap">
                      <span className="px-1.5 py-0.5 rounded bg-learn-bg border border-learn-border text-learn font-mono text-[10.5px] font-semibold">
                        {skill.skill_id}
                      </span>
                      <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-pass-bg border border-pass-border text-pass font-mono text-[10px] font-semibold">
                        <CheckCircle2 className="w-2.5 h-2.5" />
                        {skill.status}
                      </span>
                      {isReused && (
                        <span className="inline-flex items-center gap-1 px-1.5 py-0.5 rounded bg-xfer-bg border border-xfer-border text-xfer font-mono text-[10px] font-semibold">
                          <ArrowRightLeft className="w-2.5 h-2.5" />
                          REUTILIZADO EN SISTEMA B
                        </span>
                      )}
                    </div>
                    <div className="flex items-center gap-1 shrink-0">
                      {skill.modalities_covered.map((m) => (
                        <span
                          key={m}
                          className="px-1 py-0.5 rounded bg-canvas border border-hairline font-mono text-[9px] text-ink-secondary uppercase"
                        >
                          {m === "text" ? "TXT" : m === "image" ? "IMG" : m === "audio" ? "AUD" : m}
                        </span>
                      ))}
                    </div>
                  </div>

                  <div>
                    <h3 className="text-xs font-semibold text-ink-primary leading-snug">
                      {skill.title}
                    </h3>
                    <div className="text-[11px] text-ink-secondary mt-0.5">
                      Origen: <span className="font-mono text-ink-primary">{skill.origin_domain}</span> ·{" "}
                      <span>{skill.failure_class}</span>
                    </div>
                  </div>

                  <div className="space-y-1.5 text-[11.5px]">
                    <div className="p-2 rounded bg-fail-bg/40 border border-fail-border/70">
                      <div className="font-semibold text-[10px] uppercase tracking-wider text-fail mb-0.5">
                        Qué falló en Sistema A
                      </div>
                      <div className="font-mono text-[10.5px] text-ink-primary line-clamp-3 whitespace-pre-wrap">
                        {skill.origin_traceback_excerpt || skill.failure_class}
                      </div>
                    </div>

                    <div className="p-2 rounded bg-canvas border border-hairline">
                      <div className="font-semibold text-[10px] uppercase tracking-wider text-ink-secondary mb-0.5">
                        Regla Abstracta Aprendida
                      </div>
                      <p className="text-ink-primary leading-relaxed">{skill.abstract_invariant}</p>
                    </div>

                    <div className="p-2 rounded bg-canvas border border-hairline">
                      <div className="font-semibold text-[10px] uppercase tracking-wider text-ink-secondary mb-0.5">
                        Contrato de Prueba Transferible
                      </div>
                      <p className="font-mono text-[10.5px] text-ink-primary leading-relaxed">
                        {skill.transferable_test_blueprint}
                      </p>
                    </div>
                  </div>

                  {isReused && (
                    <div className="text-[10.5px] font-mono text-xfer">
                      Transferido a: {skill.reused_in_domains.join(", ")}
                    </div>
                  )}
                </article>
              );
            })
          )
        ) : events.length === 0 ? (
          <div className="h-full flex flex-col items-center justify-center text-center p-6 text-xs text-ink-secondary space-y-1.5">
            <Activity className="w-6 h-6 text-ink-secondary/60" />
            <div className="font-medium text-ink-primary">Sin eventos SSE activos</div>
            <p>Inicia una ejecución para observar nodos, modelos Groq y latencias en vivo.</p>
          </div>
        ) : (
          <div className="space-y-1.5">
            {events.map((ev, idx) => {
              const timeStr = new Date(ev.timestamp).toLocaleTimeString("es-MX", {
                hour12: false,
                hour: "2-digit",
                minute: "2-digit",
                second: "2-digit",
              });
              const badgeColor =
                ev.status === "failed" || ev.event_type === "run_error"
                  ? "text-fail bg-fail-bg border-fail-border"
                  : ev.status === "retrying"
                  ? "text-learn bg-learn-bg border-learn-border"
                  : ev.status === "passed" || ev.event_type === "skill_saved" || ev.event_type === "run_completed"
                  ? "text-pass bg-pass-bg border-pass-border"
                  : "text-xfer bg-xfer-bg border-xfer-border";

              return (
                <div
                  key={idx}
                  className="bg-surface border border-hairline rounded-md p-2 text-[11px] space-y-1"
                >
                  <div className="flex items-center justify-between gap-1.5">
                    <div className="flex items-center gap-1.5 min-w-0">
                      <span className="font-mono text-[10px] text-ink-secondary tabular-nums">
                        {timeStr}
                      </span>
                      {ev.node && (
                        <span className={`px-1.5 py-0.2 rounded border font-mono text-[10px] font-medium truncate ${badgeColor}`}>
                          {ev.node}
                        </span>
                      )}
                    </div>
                    {ev.latency_ms !== undefined && ev.latency_ms !== null && (
                      <span className="font-mono text-[10px] text-ink-secondary tabular-nums shrink-0">
                        {Math.round(ev.latency_ms)} ms
                      </span>
                    )}
                  </div>
                  <div className="text-ink-primary leading-snug">{ev.message}</div>
                  {ev.model_used && (
                    <div className="font-mono text-[10px] text-ink-secondary">{ev.model_used}</div>
                  )}
                </div>
              );
            })}
            <div ref={streamEndRef} />
          </div>
        )}
      </div>

      {/* Bottom: Omnichannel Wildcard Judge Challenge */}
      <section
        className={`shrink-0 border-t border-hairline bg-surface p-3 space-y-2 transition-colors ${
          isDragging ? "bg-xfer-bg/50 border-xfer" : ""
        }`}
        onDragOver={(e) => {
          e.preventDefault();
          setIsDragging(true);
        }}
        onDragLeave={() => setIsDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setIsDragging(false);
          const dropped = e.dataTransfer.files?.[0];
          if (!dropped) return;
          if (dropped.type.startsWith("image/")) attachImage(dropped);
          else if (dropped.type.startsWith("audio/")) attachAudio(dropped);
        }}
      >
        <div className="flex items-center justify-between">
          <span className="text-xs font-semibold text-ink-primary">
            Reto Multimodal en Vivo del Jurado
          </span>
          <span className="font-mono text-[10px] text-ink-secondary">TXT · IMG · AUD</span>
        </div>

        {/* 3 Quick Domain Chips */}
        <div className="flex flex-wrap gap-1">
          {SUGGESTION_CHIPS.map((chip) => (
            <button
              key={chip}
              type="button"
              disabled={isRunning}
              onClick={() => {
                setTextInput(chip);
                if (hasSkills) handleSubmit(chip);
              }}
              className="text-left px-2 py-1 rounded border border-hairline bg-canvas hover:bg-surface hover:border-xfer-border text-[10.5px] text-ink-primary leading-tight transition-colors disabled:opacity-50"
            >
              {chip}
            </button>
          ))}
        </div>

        <textarea
          rows={2}
          value={textInput}
          onChange={(e) => setTextInput(e.target.value)}
          placeholder="Describe un nuevo dominio, pega logs o adjunta imagen/audio (ej. diagrama, factura o nota de voz)..."
          className="w-full rounded-md border border-hairline bg-canvas px-2.5 py-1.5 text-xs text-ink-primary placeholder:text-ink-secondary focus:outline-none focus:border-ink-primary resize-none"
        />

        {/* Attachments Preview */}
        {(imagePreviewUrl || audioPreviewUrl) && (
          <div className="space-y-1.5">
            {imagePreviewUrl && imageFile && (
              <div className="flex items-center justify-between gap-2 p-1.5 rounded border border-hairline bg-canvas">
                <div className="flex items-center gap-2 min-w-0">
                  <img
                    src={imagePreviewUrl}
                    alt={imageFile.name}
                    className="w-9 h-9 rounded object-cover border border-hairline bg-white shrink-0"
                  />
                  <span className="font-mono text-[10.5px] text-ink-primary truncate">
                    {imageFile.name}
                  </span>
                </div>
                <button
                  type="button"
                  onClick={clearImage}
                  className="p-1 rounded hover:bg-surface text-ink-secondary"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            )}

            {audioPreviewUrl && audioFile && (
              <div className="flex items-center justify-between gap-2 p-1.5 rounded border border-hairline bg-canvas">
                <audio controls src={audioPreviewUrl} className="h-7 flex-1 min-w-0" />
                <button
                  type="button"
                  onClick={clearAudio}
                  className="p-1 rounded hover:bg-surface text-ink-secondary shrink-0"
                >
                  <X className="w-3.5 h-3.5" />
                </button>
              </div>
            )}
          </div>
        )}

        {micNotice && (
          <div className="text-[10.5px] text-learn bg-learn-bg border border-learn-border rounded px-2 py-1">
            {micNotice}
          </div>
        )}

        {/* Hidden Inputs */}
        <input
          ref={imageInputRef}
          type="file"
          accept="image/*"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) attachImage(f);
            e.target.value = "";
          }}
        />
        <input
          ref={audioInputRef}
          type="file"
          accept="audio/*,.mp3,.wav,.webm,.m4a,.ogg"
          className="hidden"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) attachAudio(f);
            e.target.value = "";
          }}
        />

        {/* Omnichannel Controls */}
        <div className="flex items-center justify-between gap-1.5">
          <div className="flex items-center gap-1">
            <button
              type="button"
              disabled={isRunning}
              onClick={() => imageInputRef.current?.click()}
              className="px-2 py-1.5 rounded-md border border-hairline bg-surface hover:bg-canvas text-[11px] font-medium text-ink-primary flex items-center gap-1 disabled:opacity-50"
            >
              <ImagePlus className="w-3.5 h-3.5 text-xfer" />
              <span>Imagen</span>
            </button>

            <button
              type="button"
              disabled={isRunning}
              onClick={toggleRecording}
              className={`px-2 py-1.5 rounded-md border text-[11px] font-medium flex items-center gap-1 disabled:opacity-50 transition-colors ${
                isRecording
                  ? "bg-fail text-white border-fail"
                  : "border-hairline bg-surface hover:bg-canvas text-ink-primary"
              }`}
            >
              {isRecording ? (
                <>
                  <Square className="w-3 h-3 fill-current" />
                  <span className="font-mono tabular-nums">REC {formatTimer(recSeconds)}</span>
                </>
              ) : (
                <>
                  <Mic className="w-3.5 h-3.5 text-fail" />
                  <span>Grabar</span>
                </>
              )}
            </button>

            <button
              type="button"
              disabled={isRunning}
              onClick={() => audioInputRef.current?.click()}
              className="px-2 py-1.5 rounded-md border border-hairline bg-surface hover:bg-canvas text-[11px] font-medium text-ink-primary flex items-center gap-1 disabled:opacity-50"
            >
              <Upload className="w-3.5 h-3.5 text-ink-secondary" />
              <span>Audio</span>
            </button>
          </div>

          <button
            type="button"
            disabled={isRunning || !hasSkills || (!textInput.trim() && !imageFile && !audioFile)}
            title={!hasSkills ? "Aprende skills en Sistema A primero" : ""}
            onClick={() => handleSubmit()}
            className="px-3 py-1.5 rounded-md bg-xfer hover:bg-blue-800 text-white text-xs font-medium flex items-center gap-1.5 disabled:opacity-45 disabled:cursor-not-allowed transition-colors"
          >
            <Send className="w-3.5 h-3.5" />
            <span>Compilar & Probar</span>
          </button>
        </div>
      </section>
    </aside>
  );
};
