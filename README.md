# STRATA — Sistema Multi-Agente Multimodal y Autoprogramable con Aprendizaje Transferible entre Dominios

**STRATA** es un motor de meta-aprendizaje procedimental construido con **LangGraph**, **FastAPI**, **SQLite** y **Groq (Razonamiento + Visión + Whisper)** capaz de procesar entradas reales de **texto, imagen y audio**, ejecutar pruebas adversarias en sandbox aislado con `pytest`, abstraer invariantes agnósticos al dominio y transferirlos automáticamente para compilar y blindar sistemas completamente nuevos.

---

## Arquitectura del Sistema

1. **Enrutador Multimodal Groq (`backend/llm_router.py`):**
   - **Razonamiento, Diagnóstico y Síntesis de Código:** `openai/gpt-oss-120b` vía `ChatGroq` (`temperature=0.1`).
   - **Percepción Visual:** Modelo de Visión de Groq con **autodescubrimiento resiliente** vía `groq.models.list()` ante códigos `404/deprecated`.
   - **Percepción Auditiva:** `whisper-large-v3-turbo` (`verbose_json`) con cálculo real de confianza acústica por segmento.
2. **Grafo 1 — `LearningGraph` (`backend/graphs/learning_graph.py`):**
   - Dominio de origen **`AeroDispatch`** (flota de drones de rescate con entradas reales: API JSON + etiqueta óptica `aero_cargo_label.png` + radio de campo `aero_radio_dispatch.mp3`).
   - Ejecuta `pytest` real, captura fallos por TOCTOU/duplicación cross-canal, mezcla de unidades (`lbs` vs `kg`) y contradicción/baja confianza cross-modal.
   - Destila 3 `ProceduralSkill` verificadas (`SKL-001`, `SKL-002`, `SKL-003`), parchea el sistema con bucle condicional de autorreparación y persiste en SQLite (`backend/procedural_memory.db`).
3. **Grafo 2 — `TransferSynthesisGraph` (`backend/graphs/transfer_graph.py`):**
   - Dominio nuevo por defecto **`GridBalance`** (balanceador de microrred eléctrica y bancos de baterías con `grid_scada_meter.png` en `kW` + voz de operador `grid_operator_voice.mp3` en `MW` + eventos SCADA) **o cualquier dominio libre multimodal del jurado**.
   - Recupera habilidades de SQLite, compila en paralelo **`system_b_baseline.py` (v0 sin memoria)**, **`system_b_evolved.py` (v1 con anotaciones `# [PROVENANCE: SKL-XXX]`)** y **`test_system_b_adversarial.py`**, ejecuta el benchmark A/B real con `pytest` y genera el Mapa de Trazabilidad línea por línea.
4. **Workbench Visual (`frontend/`):**
   - Interfaz *Swiss Precision Engineering Workbench* (React + TypeScript + Vite + Tailwind + `@xyflow/react`) con topología LangGraph en vivo, diff de código con trazabilidad interactiva, consola `pytest` real y barra omnicanal del jurado (texto, imagen drag-and-drop, grabación de micrófono `MediaRecorder` y subida de audio).

---

## Instalación y Arranque

### 1. Configurar Variables de Entorno

Crea `backend/.env` a partir de `backend/.env.example`:

```bash
cp backend/.env.example backend/.env
```

Edita `backend/.env` y coloca tu clave real en `GROQ_API_KEY`.

### 2. Verificación Rápida del Enrutador Multimodal

```bash
backend/.venv/bin/python backend/verify_groq_multimodal.py
```

### 3. Arranque Único (Backend + Frontend)

```bash
chmod +x start.sh
./start.sh
```

- **Frontend (Vite):** `http://0.0.0.0:5173` (consume exclusivamente rutas relativas `/api/...` mediante proxy sin buffering SSE hacia `127.0.0.1:8000`).
- **Backend (FastAPI):** `http://0.0.0.0:8000` (`GET /api/health`).

---

## Guion de 3 Minutos para el Jurado

### 1. Con qué llegamos vs. Qué construimos (0:00 – 0:40)
- **El problema:** Un agente de código estándar puede escribir lógica nominal limpia, pero repite exactamente los mismos errores estructurales en cada proyecto nuevo (condiciones de carrera TOCTOU, deriva de unidades físicas y contradicciones entre texto, imagen y audio).
- **Qué construimos:** **STRATA**, un sistema multi-agente multimodal en LangGraph que **no solo se repara a sí mismo**, sino que convierte sus tracebacks reales en habilidades abstractas persistidas en SQLite y las inyecta con trazabilidad línea por línea en sistemas completamente nuevos.

### 2. Qué aprendió el agente a partir de texto, imagen y audio reales (0:40 – 1:30)
- Ejecutamos **`1. Ejecutar & Aprender (AeroDispatch)`**.
- En tiempo real, el nodo `ingest_multimodal_a` procesa en paralelo la etiqueta óptica (`44.0 LBS` vía Visión) y el reporte de voz de emergencia (`12 kilograms` vía Whisper).
- `execute_chaos_a` corre `pytest` real sobre `AeroDispatch v0` y captura 3 fallos reales: batería negativa por concurrencia (`ThreadPoolExecutor`), sobrecarga silenciosa (`lbs` sin normalizar) y sobrescritura silenciosa de datos conflictivos entre imagen y audio.
- `openai/gpt-oss-120b` diagnostica la causa raíz, destila `SKL-001`, `SKL-002` y `SKL-003`, parchea `AeroDispatch` hasta pasar `4/4` en `pytest` y guarda las habilidades como `VERIFIED` en SQLite.

### 3. Cómo lo reutilizó en un dominio nuevo (`GridBalance`) (1:30 – 2:15)
- Ejecutamos **`2. Compilar & Probar (GridBalance)`** — un dominio totalmente distinto: bancos de baterías industriales en `MW` leyendo medidores SCADA (`4500 kW` en imagen) y notas de voz de operador (`6.2 MW` en audio).
- Sin haber sido programado para microrredes, el agente detecta el isomorfismo estructural, recupera `SKL-001`, `SKL-002` y `SKL-003` desde SQLite y compila dos versiones reales: `system_b_baseline.py` (sin memoria) y `system_b_evolved.py` (con etiquetas `# [PROVENANCE: SKL-XXX]`).
- Abrimos la vista **"Trazabilidad y Diff de Código"** y hacemos clic en una línea resaltada para mostrar exactamente qué fallo de `AeroDispatch` originó esa línea protectora en `GridBalance`.

### 4. Qué mejoró con evidencia cuantitativa + Cierre Interactivo (2:15 – 3:00)
- En **"Benchmark A/B & Consola Pytest"**, mostramos el resultado real de `pytest` sobre ambos archivos: `Baseline v0` pasa solo el flujo nominal (`25%`) y falla ante concurrencia, unidades `kW/MW` y conflicto imagen/audio; `Evolved v1` logra **`100%` en su primera ejecución** (`+75%` de mejora verificada).
- **Cierre en vivo con el jurado:** Invitamos al jurado a escribir un problema nuevo, subir una foto (pizarrón/factura) o grabar una nota de voz con el micrófono en **"Reto Multimodal en Vivo del Jurado"** para ver a STRATA compilar, proteger y verificar un tercer sistema en tiempo real.