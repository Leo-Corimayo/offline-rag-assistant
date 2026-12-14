# Offline Hybrid RAG Assistant

A **100% local, privacy-first Retrieval-Augmented Generation (RAG) system** built with **zero runtime third-party dependencies** (Python 3.10+ standard library + local [Ollama](https://ollama.com/)). Originally designed as a domain-grounded Business Process Reengineering assistant capable of running completely air-gapped without cloud APIs or external CDNs.

> **Note on corpus & language:** The assistant's domain prompts and local UI operate in Spanish (Rioplatense). To respect copyright, the original academic textbook PDF is excluded from this repository and replaced with a synthetic sample corpus (`sample_docs/sample_bpr_guide.md`) so anyone can index and run the full pipeline out of the box.

---

## Key Engineering Highlights

- **Zero-Framework RAG Runtime:** Implemented from scratch using only Python's standard library (`urllib`, `http.server`, `math`, `re`, `ctypes`) — no LangChain, LlamaIndex, or vector-database daemon required. Only `pypdf` is optionally needed when ingesting custom PDFs.
- **Custom Hybrid Retrieval (`asistente/recuperacion.py`):**
  - Combines dense cosine similarity (`bge-m3` embeddings, L2-normalized) with a custom **BM25+** lexical ranker via min-max score fusion (`alpha = 0.58`).
  - **Multi-query expansion** (`asistente/nucleo.py`): merges results across the raw query, a filler-stripped query, and extracted domain/proper-noun terms.
  - **Rare-term literal boost & dominant-cluster filtering** to prevent cross-section noise from contaminating prompts and citations.
- **Deterministic Anti-Hallucination Guardrails:**
  - **Strict document-boundary enforcement:** rejects out-of-scope queries (e.g., Scrum, ISO 9001, Blockchain) with an explicit boundary response instead of hallucinating.
  - **Anti-sycophancy verification:** detects leading or false user assertions (e.g., *"Barbell is 50/50, right?"*) and forces claim verification against retrieved chunks before answering.
  - **Output verification:** checks cited page numbers against retrieved chunks, validates percentages/named entities, and detects multilingual token bleed (Portuguese drift in Spanish 7B outputs) with automatic regeneration.
  - **Opt-in external knowledge isolation:** external knowledge and user-uploaded `.txt`/`.md` sources are disabled by default and explicitly tagged when authorized.
- **Hardware-Aware Local Inference (`asistente/comun.py`):** Detects physical system RAM on Windows and Linux to automatically pick between `qwen2.5:7b-instruct` (>= 12 GB RAM) and `qwen2.5:3b-instruct` (< 12 GB RAM).
- **7-Stage Process State Machine (`asistente/ficha.py`):** Enforces structured elicitation (Scope → AS-IS → Bottlenecks → TO-BE → IS/AI Impact → KPIs → Implementation Plan), extracts structured JSON state per turn, prevents premature redesign skipping, and exports Markdown reports.
- **Dual Local Interfaces:** Zero-CDN browser UI (`127.0.0.1:8765`) and streaming interactive CLI.

---

## Architecture

```mermaid
flowchart LR
    A["Source Corpus (.md / .txt / .pdf)"] --> B["Ingestion & Chunking (construir_indice.py)"]
    B --> C["Local Embeddings (Ollama bge-m3)"]
    C --> D[("Local Index (asistente/indice.json)")]

    U["User Query (Web UI / CLI)"] --> Q["Query Prep & Term Extraction (comun.py)"]
    Q --> R["Hybrid Retriever: Cosine + BM25+ + Literal Boost (recuperacion.py)"]
    D --> R

    R -->|"No grounded chunks"| L["Deterministic Document Boundary Refusal"]
    R -->|"Grounded chunks + citations"| G["Local LLM Inference (Ollama Qwen2.5 7B / 3B)"]
    G --> V["Guardrails: Citation, Entity & Language-Drift Checks (nucleo.py)"]
    V --> S["7-Stage JSON State & Markdown Exporter (ficha.py)"]
    S --> U
```

---

## Evaluation & Benchmarks

The repository includes both fast offline unit tests and a full end-to-end RAG evaluation & benchmarking harness:

- **Offline Unit Tests (`tests/test_unit_offline.py`):** 11 fast stdlib tests verifying BM25+ hybrid scoring, out-of-scope rejection, rare-term boosting, query cleaning, language-drift detection, entity extraction, chunking overlap, sample corpus parsing, and the 7-stage state machine (runs in < 0.05s with no Ollama required).
- **End-to-End Evaluation Suite (`tests/correr_pruebas.py`):** 64 automated checks validated against the full 147-page reference corpus:
  - **16 / 16** hybrid retrieval accuracy cases hitting expected page citations.
  - **4 / 4** out-of-scope rejection cases returning 0 accepted chunks (`IBM Condor`, `Scrum`, `ISO 9001`, `Blockchain`).
  - Anti-sycophancy correction, stage-skip prevention, opt-in custom file ingestion, session isolation, and full 7-stage report generation.
- **Model Benchmark Runner (`tests/benchmark_modelos.py`):** Compares response latency and grounding behavior across `qwen2.5:3b-instruct`, `qwen2.5:7b-instruct`, and `llama3.1:8b`.

---

## Quickstart

### Prerequisites
- Python **3.10+**
- [Ollama](https://ollama.com/) installed locally

### 1. Clone & pull local models

```bash
git clone https://github.com/Leo-Corimayo/offline-rag-assistant.git
cd offline-rag-assistant

ollama pull bge-m3
ollama pull qwen2.5:7b-instruct   # or qwen2.5:3b-instruct for 8 GB RAM machines
```

### 2. Build the local index

Using the included synthetic sample corpus (no `pypdf` needed):

```bash
ollama serve
python asistente/construir_indice.py --sample
```

Or index your own PDF document:

```bash
pip install -r requirements.txt
python asistente/construir_indice.py path/to/your-document.pdf
```

### 3. Run the assistant

**Local Web UI** (opens `http://127.0.0.1:8765/`):
```bash
python asistente/servidor.py
```

**Interactive CLI:**
```bash
python asistente/asistente.py
```

### 4. Run tests

```bash
# Fast offline unit tests (no Ollama required)
python -m unittest discover -s tests -p "test_*.py" -v

# Multi-model benchmark (requires Ollama + built index)
python tests/benchmark_modelos.py qwen2.5:3b-instruct qwen2.5:7b-instruct
```

---

## Configuration

All retrieval, chunking, model, and server settings live in [`asistente/config.json`](asistente/config.json):

| Key | Default | Description |
| --- | --- | --- |
| `ollama_url` | `http://127.0.0.1:11434` | Local Ollama endpoint |
| `modelo_chat` | `qwen2.5:7b-instruct` | Primary chat model (>= 12 GB RAM) |
| `modelo_chat_ligero` | `qwen2.5:3b-instruct` | Lightweight fallback (< 12 GB RAM) |
| `modelo_embeddings` | `bge-m3` | Local multilingual embedding model |
| `hibrido_alpha` | `0.58` | Fusion weight between cosine similarity and BM25+ |
| `umbral_relevancia` | `0.38` | Minimum cosine similarity gate |
| `top_k` | `6` | Maximum chunks passed to generation |
| `tam_fragmento` / `solape_fragmento` | `900` / `140` | Chunk size and character overlap |

---

## Project Structure

```text
offline-rag-assistant/
├── asistente/
│   ├── asistente.py          # Interactive CLI client
│   ├── comun.py              # Config, Ollama HTTP client, RAM detector, grounding utils
│   ├── config.json           # Retrieval, chunking, and model configuration
│   ├── construir_indice.py   # Index builder (synthetic .md/.txt or custom .pdf)
│   ├── extraer_libro.py      # PDF text, page-offset, and TOC extractor
│   ├── ficha.py              # 7-stage process state machine & Markdown report generator
│   ├── nucleo.py             # Core RAG orchestrator, multi-query fusion & guardrails
│   ├── prompt_sistema.txt    # Grounded system instructions
│   ├── recuperacion.py       # Hybrid search (BM25+ + cosine + rare-term literal boost)
│   ├── servidor.py           # Zero-CDN local HTTP server & JSON API
│   └── web/                  # Static HTML/CSS/JS frontend
├── sample_docs/
│   └── sample_bpr_guide.md   # Synthetic sample corpus for out-of-the-box setup
├── tests/
│   ├── test_unit_offline.py  # Fast stdlib unit tests (no Ollama needed)
│   ├── correr_pruebas.py     # End-to-end 64-test RAG evaluation suite
│   ├── benchmark_modelos.py  # Local LLM latency & grounding benchmark
│   ├── casos_recuperacion.json
│   └── datos/
│       └── extra_prueba.txt
├── .gitignore
├── LICENSE
├── requirements.txt
└── README.md
```

---

## License

MIT License — see [LICENSE](LICENSE).
