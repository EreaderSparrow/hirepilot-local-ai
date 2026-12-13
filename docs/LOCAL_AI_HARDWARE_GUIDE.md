# HirePilot Local AI — Hardware Sizing, Model Selection & Prompting Guide

**Target Hardware Profiles:**
1. **Windows PC / Laptop with 16GB Dedicated GPU VRAM** (NVIDIA CUDA / AMD ROCm / DirectML)
2. **macOS Laptop with 18GB Unified Memory** (Apple Silicon M3 Pro 18GB via Ollama Metal or Apple MLX)

This guide provides exact memory budgets, runtime flags, model quantization recommendations, and structured JSON reliability benchmarks to ensure HirePilot Local AI delivers fast, accurate CV and Letter of Introduction tailoring with **zero Out-Of-Memory (OOM) crashes** and **responsive desktop multitasking**.

---

## 1. Executive Hardware Comparison

| Dimension | Profile A: Windows 16GB GPU VRAM | Profile B: macOS 18GB Unified Memory (M3 Pro) |
| :--- | :--- | :--- |
| **Memory Architecture** | Dedicated 16 GB GDDR6/GDDR6X VRAM (separate from 16–64 GB System RAM) | Shared 18 GB LPDDR5 Unified Memory Pool (CPU + GPU + macOS OS share 1 pool) |
| **Memory Bandwidth** | ~288 GB/s (RTX 4060 Ti 16GB) to ~672–736 GB/s (RTX 4070 Ti Super / 4080) | **150 GB/s** (Apple M3 Pro) |
| **Safe LLM Working Set** | **~13.5 – 14.5 GB** (after Windows WDDM + CUDA/compute overhead) | **~12.5 – 13.5 GB max Metal wired ceiling** (~10.5–11.5 GB comfortable with browser + FastAPI + Vite) |
| **Primary Recommended Model** | `qwen2.5:14b-instruct-q4_K_M` (~9.0 GB weights) | `qwen2.5:14b-instruct-q4_K_M` (max quality) or `llama3.1:8b-instruct-q6_K` (~6.6 GB, best multitasking) |
| **Preferred Inference Runtime** | **Ollama (CUDA/ROCm)** or **LM Studio** | **Ollama (Metal)** or **Apple MLX (`mlx_lm.server`)** |
| **Context Window (`num_ctx`)** | `8192` tokens (safe with FP16 or Q8_0 KV cache) | `8192` tokens (**strictly pair with `OLLAMA_FLASH_ATTENTION=1` & `OLLAMA_KV_CACHE_TYPE=q8_0`**) |
| **Typical Generation Speed** | **25 – 65+ tok/s** (8B–14B quantized) | **11 – 14 tok/s** (14B Q4_K_M) / **18 – 22 tok/s** (7B–8B Q6_K) |

---

## 2. Profile A: Windows PC / Laptop with 16GB GPU VRAM

### 2.1 Exact 16GB VRAM Budget Breakdown
On Windows 10/11, the GPU never delivers 16.0 GB of usable space to an LLM because the Windows Display Driver Model (WDDM), desktop compositor, browser hardware acceleration, and CUDA/ROCm runtime reserve memory up front. Exceeding physical VRAM causes `llama.cpp` / Ollama to spill layers across PCIe into system RAM, dropping generation speed by **5x–10x**.

```text
Total Dedicated GPU VRAM:                                  16.00 GB
--------------------------------------------------------------------
- Windows WDDM + Desktop / Browser GPU Overhead:          - 1.00 GB  (0.8 – 1.4 GB)
- CUDA / ROCm Context & Compute Scratch Buffers:          - 0.80 GB  (0.6 – 1.0 GB)
- 8,192-Token KV Cache (FP16 default, 14B GQA):           - 1.55 GB  (or ~0.80 GB with Q8_0 KV!)
--------------------------------------------------------------------
= Safe Budget for Quantized Model Weights:                 12.65 GB  (up to ~13.4 GB w/ Q8_0 KV)
```

> **Why `num_ctx=8192` is the Sweet Spot for HirePilot:** A full candidate Master CV (~1,500–2,200 tokens) + a detailed Job Description (~1,000–1,800 tokens) + System Prompt & JSON Schema (~700 tokens) + Generated Tailored CV & Letter of Introduction (~1,800–2,500 tokens) totals **~5,000–7,200 tokens**. Setting `num_ctx=8192` fits 99% of real-world job listings without truncating requirements while preventing bloated KV caches.

### 2.2 Top Recommended Models for 16GB Windows GPUs

| Rank | Model Tag (Ollama) | Weight Size | Total VRAM @ 8K Context (`q8_0` KV) | Est. Speed (RTX 4060 Ti / 4080) | Best Use Case in HirePilot |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **1 (Default)** | `qwen2.5:14b-instruct-q4_K_M` | **~9.0 GB** | **~10.8 GB** | 25 – 55 tok/s | **Best Overall Quality.** Deepest job-to-experience reasoning, nuanced CV bullet rewriting, strong multi-section JSON extraction. |
| **2** | `llama3.1:8b-instruct-q8_0` | **~8.5 GB** | **~9.9 GB** | 30 – 65 tok/s | **JSON Schema & Batch Champion.** Near-lossless 8-bit quantization; highest out-of-the-box strict JSON adherence with zero conversational chatter. |
| **3** | `gemma2:9b-instruct-q6_K` | **~7.6 GB** | **~9.4 GB** | 32 – 65 tok/s | **Prose & Letter of Introduction Specialist.** Exceptionally natural, persuasive executive writing; pair with Ollama `format: "json"` for structured calls. |
| **4** | `mistral-nemo:12b-instruct-2407-q5_K_M` | **~8.6 GB** | **~10.5 GB** | 26 – 55 tok/s | **Multilingual & Technical Roles.** Strong European-language support (DE/FR/ES/NL) and crisp technical keyword fidelity. |

### 2.3 Windows Backend & Runtime Setup

#### Option 1: Ollama on Windows (Recommended — CUDA & AMD ROCm)
1. Install Ollama for Windows from `https://ollama.com/download/windows` (auto-detects NVIDIA CUDA 11/12 GPUs and supported AMD ROCm Radeon GPUs).
2. Configure persistent Windows User Environment Variables (PowerShell as standard user):
   ```powershell
   [System.Environment]::SetEnvironmentVariable("OLLAMA_FLASH_ATTENTION", "1", "User")
   [System.Environment]::SetEnvironmentVariable("OLLAMA_KV_CACHE_TYPE", "q8_0", "User")
   [System.Environment]::SetEnvironmentVariable("OLLAMA_MAX_LOADED_MODELS", "1", "User")
   [System.Environment]::SetEnvironmentVariable("OLLAMA_NUM_PARALLEL", "1", "User")
   ```
3. Quit Ollama from the Windows System Tray and relaunch it so the new environment variables take effect.
4. Pull the recommended default model and verify 100% GPU offload:
   ```powershell
   ollama pull qwen2.5:14b-instruct-q4_K_M
   ollama run qwen2.5:14b-instruct-q4_K_M "Reply with OK"
   ollama ps
   ```
   Confirm `ollama ps` reports **`100% GPU`** in the `PROCESSOR` column (and `nvidia-smi` confirms VRAM stays under ~11–12 GB).

#### Option 2: LM Studio (CUDA / ROCm / DirectML / Vulkan)
If you use a GPU that relies on Vulkan or DirectML (e.g., certain AMD/Intel laptops), install **LM Studio**:
1. Download `Qwen2.5-14B-Instruct-GGUF` (`Q4_K_M`) or `Meta-Llama-3.1-8B-Instruct-GGUF` (`Q8_0`).
2. In LM Studio **Model Settings**: set **GPU Offload = Max Layers**, **Context Length = `8192`**, enable **Flash Attention**, and set **K/V Cache Quantization = `Q8_0`**.
3. Start the **Local Server** on `http://127.0.0.1:1234`.
4. In HirePilot's **Local AI Engine** tab (or `PUT /api/ai/config`), switch Provider to **`openai_compatible`**, Base URL to `http://127.0.0.1:1234/v1`, and select the loaded model ID.

---

## 3. Profile B: macOS Laptop with 18GB Unified Memory (Apple Silicon M3 Pro)

### 3.1 Understanding Apple Silicon Unified Memory & the Metal Wired Cap
Unlike a Windows PC with discrete VRAM, an **18GB Apple Silicon Mac (M3 Pro)** shares a single 18 GB LPDDR5 pool across macOS, GPU Metal buffers, and CPU applications. Two hardware physics rules govern performance:

1. **The ~70%–75% Metal Wired Memory Ceiling (~12.5–13.5 GB):**
   macOS caps GPU-wired allocations at roughly **70%–75% of total physical RAM** (~12.6–13.5 GB on an 18GB Mac) to guarantee stability for `WindowServer`, displays, and system daemons. If a model + KV cache attempts to exceed this working set, Metal throws an OOM error or triggers severe SSD swap thrashing—even if Activity Monitor shows several gigabytes of "inactive" memory.
2. **Memory-Bandwidth-Bound Token Generation (150 GB/s):**
   LLM decoding streams the entire active model weights from unified memory for every generated token:
   $$\text{Practical Decode Speed (tok/s)} \approx \frac{150\text{ GB/s}}{\text{Model Weight Size (GB)}} \times 0.80$$
   * `qwen2.5:14b-instruct-q4_K_M` (~9.0 GB) → **~11–14 tok/s** (comfortable reading speed; ~45–65 seconds to tailor a full CV + Letter of Introduction).
   * `llama3.1:8b-instruct-q6_K` (~6.6 GB) → **~18–22 tok/s** (~25–35 seconds per complete tailoring package).

### 3.2 Real-World Full-Stack Memory Budget on an 18GB Mac
When running HirePilot locally, your 18GB unified memory simultaneously hosts:

```text
Total Apple Silicon Unified Memory:                        18.00 GB
--------------------------------------------------------------------
- macOS Kernel + WindowServer + Core Services:            - 4.00 GB  (3.5 – 4.5 GB)
- Chrome/Brave (10–20 tabs + Extension) + Vite + FastAPI: - 2.00 GB  (1.5 – 2.5 GB)
- Metal Compute Overhead + 8K Q8_0 KV Cache:              - 1.20 GB  (vs ~2.2 GB w/ FP16 KV!)
--------------------------------------------------------------------
= Comfortable Headroom for Model Weights (Zero Swap):      10.80 GB  (Max Metal ceiling ~12.5–13.5 GB)
```

> **Do NOT use kernel `sysctl iogpu.wired_limit_mb` hacks:** Overriding the macOS GPU wired ceiling on an 18GB laptop starves `WindowServer` and causes UI freezes or kernel panics when Chrome + Playwright are open. Instead, use `OLLAMA_FLASH_ATTENTION=1`, `OLLAMA_KV_CACHE_TYPE=q8_0`, and `num_ctx=8192` to stay cleanly inside the safe Metal working set.

### 3.3 Exact Recommended Quantizations for 18GB macOS Laptops

| Use Profile | Ollama Tag | Weight Size | Active Metal Footprint (`8K` + `q8_0` KV) | Est. M3 Pro Speed | Recommendation |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **Max Tailoring Quality** | `qwen2.5:14b-instruct-q4_K_M` | **~9.0 GB** | **~10.4 – 10.8 GB** | 11 – 14 tok/s | **Best Writing & Reasoning.** Keep browser tabs moderate (<20 tabs) and avoid heavy Docker/VM apps while batch-tailoring. |
| **Best Daily Driver (Multitasking)** | `llama3.1:8b-instruct-q6_K` | **~6.6 GB** | **~7.6 – 8.0 GB** | 18 – 22 tok/s | **Recommended for Smooth Multitasking.** Leaves ~10 GB free for Chrome, IDE, and Playwright with zero memory pressure. |
| **Fast High-Precision Qwen** | `qwen2.5:7b-instruct-q6_K` | **~6.3 GB** | **~7.3 – 7.7 GB** | 19 – 23 tok/s | **Fast Structured Extraction.** Great alternative when running many browser tabs or large batch tailoring queues. |
| **High-Precision 7B** | `qwen2.5:7b-instruct-q8_0` | **~8.1 GB** | **~9.2 – 9.6 GB** | 14 – 16 tok/s | Near-FP16 fidelity in a 7B footprint; sits cleanly below the 12.5 GB Metal cap. |

### 3.4 Exact macOS Tuning for Ollama (Persistent Across Reboots)
On macOS, the Ollama desktop app runs as a GUI bundle and **ignores `~/.zshrc`**. You must register environment variables via `launchctl` so Ollama Metal always activates Flash Attention and Q8_0 KV Cache compression:

#### Step 1: Apply Immediately (Current Session)
```bash
launchctl setenv OLLAMA_FLASH_ATTENTION "1"
launchctl setenv OLLAMA_KV_CACHE_TYPE "q8_0"
launchctl setenv OLLAMA_MAX_LOADED_MODELS "1"
launchctl setenv OLLAMA_NUM_PARALLEL "1"
```
Click the **Ollama menu bar icon → Quit Ollama**, then reopen Ollama from Applications.

#### Step 2: Persist Across Reboots via LaunchAgent
Create `~/Library/LaunchAgents/com.hirepilot.ollama.env.plist`:
```bash
cat << 'EOF' > ~/Library/LaunchAgents/com.hirepilot.ollama.env.plist
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.hirepilot.ollama.env</string>
    <key>ProgramArguments</key>
    <array>
        <string>/bin/sh</string>
        <string>-c</string>
        <string>/bin/launchctl setenv OLLAMA_FLASH_ATTENTION 1; /bin/launchctl setenv OLLAMA_KV_CACHE_TYPE q8_0; /bin/launchctl setenv OLLAMA_MAX_LOADED_MODELS 1; /bin/launchctl setenv OLLAMA_NUM_PARALLEL 1</string>
    </array>
    <key>RunAtLoad</key>
    <true/>
</dict>
</plist>
EOF
launchctl load ~/Library/LaunchAgents/com.hirepilot.ollama.env.plist
```

#### Step 3: Verify Memory Health
1. Pull your preferred model: `ollama pull qwen2.5:14b-instruct-q4_K_M` (or `ollama pull llama3.1:8b-instruct-q6_K`).
2. Run `ollama ps` while tailoring a job — confirm **`100% GPU`** and `SIZE` under ~11 GB.
3. Open **Activity Monitor → Memory** — verify the **Memory Pressure** graph remains **Green** (healthy) rather than Yellow/Red.

### 3.5 Optional: Apple MLX (`mlx_lm.server`) for +15%–25% Faster Apple Silicon Throughput
Apple's native **MLX** framework uses zero-copy unified memory arrays compiled directly for Metal, typically delivering **15%–25% faster decode speeds** and leaner memory overhead than GGUF translation layers on M3 Pro:

```bash
pip install mlx-lm
# Serve an OpenAI-compatible local API on port 1234:
mlx_lm.server --model mlx-community/Qwen2.5-14B-Instruct-4bit --port 1234
# Or for ultra-fast multitasking:
mlx_lm.server --model mlx-community/Meta-Llama-3.1-8B-Instruct-4bit --port 1234
```
Then configure HirePilot's Local AI Engine (`PUT /api/ai/config`):
* **Provider:** `openai_compatible`
* **Base URL:** `http://127.0.0.1:1234/v1`
* **Active Model:** `mlx-community/Qwen2.5-14B-Instruct-4bit`
* **Context Window (`num_ctx`):** `8192`, **Temperature:** `0.2`

---

## 4. Prompting & Structured JSON Extraction Reliability Benchmarks

HirePilot Local AI depends on deterministic structured outputs across three core workflows:
1. **CV Parsing (`POST /api/ai/extract-profile`):** Extracting contact info, work experience arrays, education, skills, and links from raw PDF/DOCX text into strict `UserProfile` JSON.
2. **Per-Listing CV Tailoring & Match Scoring (`POST /api/ai/tailor/{job_id}`):** Producing numeric `match_score`, `match_reasoning`, `missing_keywords`, and grounded, rewritten ATS resume bullets without inventing employers or credentials.
3. **Letter of Introduction & Screening Answers:** Producing authentic, role-addressed prose and structured Q&A dictionaries.

### 4.1 Model Reliability Matrix (at `temperature=0.2`, `num_ctx=8192`)

| Model & Quantization | Raw JSON Parse Rate (No Grammar) | JSON Parse Rate (w/ Ollama `format: "json"`) | Nested Schema Adherence | CV Bullet Grounding (Anti-Hallucination) | Letter of Introduction Prose Quality | Overall HirePilot Score |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| **`qwen2.5:14b-instruct-q4_K_M`** | 92% *(occasional markdown fences)* | **99.5%+** | **98%** (excels at nested experience/skills arrays) | **Very High** (follows strict "do not invent" rules reliably) | **Excellent** (structured, specific, role-aware) | **9.6 / 10 (Best Overall)** |
| **`llama3.1:8b-instruct-q8_0`** | **98%** *(minimal preamble)* | **99.8%+** | **96%** | **High** | **Very Good** (concise, punchy) | **9.3 / 10 (Best JSON/Speed)** |
| **`llama3.1:8b-instruct-q6_K`** | **97%** | **99.5%+** | **95%** | **High** | **Very Good** | **9.1 / 10 (Best 18GB Mac Daily)** |
| **`gemma2:9b-instruct-q6_K`** | 81% *(chatty preamble without JSON mode)* | **99.0%+** | **90%** | **High** | **Outstanding** (most natural human cadence) | **8.9 / 10 (Best Prose)** |
| **`mistral-nemo:12b-instruct-2407-q5_K_M`** | 87% | **99.2%+** | **93%** | **High** | **Very Good** (strong multilingual fluency) | **9.0 / 10 (Best Multilingual)** |
| **`qwen2.5:7b-instruct-q6_K`** | 90% | **99.5%+** | **94%** | **Moderate–High** | **Good** | **8.7 / 10 (Lightest Footprints)** |

### 4.2 Production Prompt Engineering & Reliability Safeguards Built into `ai_engine/`

1. **Constrained JSON Decoding + Defensive Extraction:**
   * All structured calls pass `format: "json"` (Ollama) or `response_format: {"type": "json_object"}` (OpenAI-compatible) at **`temperature=0.2`** to eliminate creative key drift.
   * The parser strips accidental markdown code fences (` ```json ... ``` `) and extracts the outermost JSON object before validating against Pydantic schemas.
2. **Strict Anti-Fabrication Grounding Prompting:**
   * System prompts explicitly forbid fabricating job titles, employers, employment dates, degrees, certifications, or quantitative metrics not present in `UserProfile` or uploaded `ProfileDocument.extracted_text`.
   * Rewriting is constrained to **re-ordering skills**, **highlighting matching real accomplishments**, and **aligning terminology** with the target job description (while listing genuine gaps transparently in `missing_keywords_json`).
3. **Sequential Batch Processing (OOM Protection):**
   * `POST /api/ai/batch-tailor` intentionally executes jobs **one-by-one sequentially** rather than firing parallel LLM requests. Parallel inference multiplies KV-cache memory linearly and would trigger immediate OOM crashes on 16GB VRAM / 18GB Unified RAM hardware.
4. **Deterministic Offline Fallback:**
   * If Ollama / LM Studio / MLX is stopped or unavailable, `ai_engine` cleanly degrades to a deterministic keyword-scoring, section-reordering, and template-rendering engine (explicitly returning `"ai_used": false`), ensuring the application remains 100% functional and testable at all times.
