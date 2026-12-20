<h1 align="center">Life Index | 人生索引</h1>

<p align="center"><em>"Your life, indexed."</em></p>

<p align="center"><strong>An Agent-Native personal life archive ——</strong></p>

<p align="center"><strong>Not a knowledge base, not Agent memory. The digital legacy you leave to the future.</strong></p>

<div align="center">

<p align="center"><strong>English</strong> | <a href="./README.md">简体中文</a></p>

</div>

<p align="center">
  <a href="https://github.com/DrDexter6000/life-index/actions/workflows/backstop.yml"><img src="https://img.shields.io/github/actions/workflow/status/DrDexter6000/life-index/backstop.yml?branch=main&label=Backstop%20(advisory)" alt="Backstop CI (advisory)"></a>
  <img src="https://img.shields.io/badge/Retrieval-Keyword_+_Index_Tree_+_Entity_Graph-78206E" alt="Retrieval: Keyword + Index Tree + Entity Graph, no Vector RAG">
  <img src="https://img.shields.io/badge/python-≥3.11-3776AB?logo=python&logoColor=white" alt="Python ≥3.11">
  <a href="./LICENSE"><img src="https://img.shields.io/badge/license-AGPL--3.0-blue" alt="License"></a>
</p>

<p align="center">
  <img src="./assets/life_index_readme.png" alt="Your Digital Legacy" width="600">
</p>

<p align="center">
  <a href="#a-day-with-life-index-just-talk-to-alfred">Daily Flow</a>  •
  <a href="#quick-start">Quick Start</a>  •
  <a href="#why-life-index-exists">Why It Exists</a>  •
  <a href="#four-promises--data-safety-guarantees">Data Safety & Promises</a>  •
  <a href="https://github.com/DrDexter6000/life-index-gui">Visual GUI</a>  •
  <a href="#vision--architecture">Vision & Architecture</a>  •
  <a href="#design-decisions">Design Decisions</a>
</p>

---

## TL;DR

Life Index is an **agent-native, local-first** personal life archive — it stores your everyday words, photos, and memories verbatim as plain Markdown readable in any text editor 50 years from now, while turning your host AI Agent into a personal archivist who records, organizes, and recalls on your behalf.

- **Capture verbatim, synthesize nightly**: Send quick thoughts or photos to your steward **Alfred** — stored word-for-word as plain Markdown and indexed immediately for instant search. An optional nightly schedule distills the day's fragments into a Day Digest with location, weather, mood, and historical backlinks.
- **Auditable recall, zero bundled LLM**: Core search runs offline on **SQLite FTS5 + Entity Graph (alias & kinship expansion) + rebuildable directory navigation** at zero token cost. Semantic reasoning and multi-hop synthesis stay in your host Agent (**no bundled LLM, no embedding model, no in-tool Vector RAG** — [why?](#design-decisions)).
- **Data safety enforced in code**: Create-only writes (never silently overwrite), byte-level `.revisions/` snapshots before edits, isolated append-only notes that never touch original text, verbatim quote checks on digests, reversible `.trash/` quarantine, and data stored separately at `~/Documents/Life-Index/`.
- **CLI-first + optional thin MCP**: Full capability over CLI; optional 6-tool MCP projection (`pip install "life-index[mcp]"`) where only `fragment_add` can write and all maintenance/destructive actions stay CLI-only.

```bash
# Capture a verbatim fragment (zero LLM, zero network, not a single word rewritten)
life-index fragment add --data '{"text":"Finally wrapped up the search cleanup today."}'
# On Windows PowerShell with non-ASCII text, pass a UTF-8 (no BOM) file via --data-file note.json

# Offline deterministic recall (Keyword + Entity Graph expansion, auditable coverage)
life-index search --query "Tuan Tuan"
```

---

## A Day With Life Index: Just Talk to Alfred

The defining experience shift in 2.0 is **Alfred** — your personal life-archive steward (renamable anytime) who maintains your lasting instructions and evolving profile alongside your journals.

Right after installation and skill sync, **onboarding seamlessly hands the baton to Alfred** — he greets you in person, reports whether you are starting fresh or bringing an existing archive, and walks you through picking your **interaction style** (warm companion vs. quiet boundary, never pushing a default) and setting up your **nightly review schedule** (when supported by your host; manual trigger otherwise). From then on, the skill works globally in any ordinary chat: just say **`Hello Alfred`** (or prefix `/life-index` if automatic matching ever misses):

| What you say (one entry point; Alfred is renamable) | Automatic experience mode | What happens under the hood |
| :--- | :--- | :--- |
| **"Hello Alfred, note this…"**<br>*(quick thoughts, photos, attachments)* | **Fragment Stream (default high-frequency)** | Stored **verbatim** without rewriting a word and **indexed immediately for instant search**; local original photos / GUI uploads preserve EXIF capture time & GPS (if a chat app strips EXIF, the tool flags it); your nightly schedule distills the day into a Day Digest with location, weather, mood, and backlinks |
| **"Hello Alfred, write a journal…"**<br>*(full prose, reflection, backfilling a day)* | **Structured Journal (full metadata)** | Creates a titled entry with location, weather, tags, mood, and related-entry suggestions, keeping search and navigation indexes fresh immediately |
| **"Hello Alfred, how many times have I gone home since moving here — and how did my mindset shift?"** | **Fuzzy Recall & Cross-Year Synthesis** | Life Index supplies non-truncating deterministic recall, Entity Graph expansion, and directory navigation while your Agent interprets fuzzy intent, gathers clues across years, and cites **exact source entries** so you can verify every line |

<details>
<summary>💬 Illustrative day: what everyday interaction looks like (click to expand)</summary>

<br>

*(Illustrative dialogue; real responses include exact journal file paths and source citations.)*

- **☀️ Capture on the fly (verbatim fragments + original attachments)**
  > **You**: "Hello Alfred, note this: just walked around the old town with my kid — bright sunshine, she laughed her head off splashing in the creek." *(attaches local original photos)*  
  > **Alfred**: Saved verbatim as today's fragment (keeping each photo's original capture time and location cues), without rewriting a single word.

- **🌙 Nightly synthesis (configured during first-meeting onboarding, or triggered manually)**
  > **Alfred**: "Picked up 3 fragments today and drafted your Day Digest — location, weather, and mood are at the top to check, and I linked it to last summer's first creek trip. Ready to save?"

- **🔍 Ask fuzzy, open-ended questions anytime (cross-year clues, grounded in sources)**
  > **You**: "Hello Alfred, since moving here for work, how many times have I gone back home — and how did my state of mind shift each time?"  
  > **Alfred**: Cross-checked your fragments and journals across the last two years, listed all 4 trips with timelines and your verbatim quotes, and attached the source path for every entry so you can verify directly.

</details>

> 🎨 Want a magazine-style visual reader or mobile lossless photo capture with live location? The companion visual layer is evolving in [`life-index-gui`](https://github.com/DrDexter6000/life-index-gui).

<details>
<summary>🎨 Visual GUI (click to expand live hero demo & separate public repo)</summary>

<br>

CLI Core is the foundation; the GUI is the human experience layer built on that foundation. The current public GUI overview, real interface screenshots, mobile access, and quick start live in the separate public repository [`life-index-gui`](https://github.com/DrDexter6000/life-index-gui).

The GUI does not replace the CLI and does not add its own intelligence layer; AI+ only performs handoff and evidence presentation, while intelligence still belongs to your host agent. The executable GUI 2.0 consumer contract (version handshake, reader-first gating, capability projection) lives at [`docs/GUI_2_0_CONTRACT.md`](./docs/GUI_2_0_CONTRACT.md).

<p align="center">
  <a href="https://github.com/DrDexter6000/life-index-gui">
    <img src="https://raw.githubusercontent.com/DrDexter6000/life%2Dindex%2Dgui/main/public/launch/life%2Dindex%2Dgui%2Dhero%2Dscreen%2Den.webp" alt="Life Index GUI hero screen animation in English mode" width="760">
  </a>
  <br>
  <em>GUI hero screen rendered against sanitized fictional demo entries. More screenshots and quick start live in the GUI public repo.</em>
</p>

</details>

---

## Quick Start

**Prerequisites**: **Python 3.11+**; for natural-language use, any host Agent that can run CLI commands or skills (or MCP). `sync-skill` auto-detects `.claude`, `.codex`, `.hermes`, and `.agents` skill roots; other hosts can pass `--host-skill-dir` explicitly or connect via optional MCP. Your data stays completely separate at **`~/Documents/Life-Index/`** (override via `LIFE_INDEX_DATA_DIR`).

### Option 1: 3-Step CLI Quick Start (working in 3 minutes)

```bash
# 1. Install (zero LLM, zero heavy model dependencies)
pip install life-index
# Optional: install the thin 6-tool MCP projection (launch via: python -P -m tools.mcp_projection)
# pip install "life-index[mcp]"

# 2. Record your first verbatim fragment and search it right away
#    (On Windows PowerShell with non-ASCII text, pass a UTF-8 no-BOM file with --data-file)
life-index fragment add --data '{"text":"First fragment in Life Index"}'
life-index search --query "First fragment"

# 3. Sync the skill into your host Agent (then greet "Hello Alfred" in any chat)
life-index sync-skill --install --host-home ~ --json
```

### Option 2: Hand Installation to Your Agent (recommended for non-technical users)

> 💡 Copy and paste the prompt below directly to your Agent. Its strict wording exists for one reason: to make sure installation and upgrades follow a read-only diagnostic plan and **never delete your existing journals or disturb your Python environment**. Once synced, the Agent hands off to Alfred automatically.

<details>
<summary>🗣️ Click to expand: agent installation prompt (powered by AGENT_ONBOARDING.md)</summary>

<br>

Paste the following to your Agent (Claude Code, Codex, Hermes, or any host that can read docs and run commands):

```text
Please read and strictly follow `AGENT_ONBOARDING.md` in this repository to complete Life Index installation, initialization, and verification:
https://github.com/DrDexter6000/life-index/blob/main/AGENT_ONBOARDING.md

Requirements:
1. Read `AGENT_ONBOARDING.md` first; if there is no Life Index command or checkout locally yet, obtain a runnable `bootstrap` via Section 3A
2. Run `life-index bootstrap --json` or, inside a checkout, `python -m tools bootstrap --json`
3. Before recreating `.venv`, running `health`, adopting a checkout, deleting any directory, or classifying fresh install / upgrade / repair, read the bootstrap JSON first
4. If a local checkout is discovered, assess it with bootstrap's `--checkout-path` / `--checkout-origin` rules; adopt it only when `safe_to_adopt: true`
5. Handle `needs_human` first, then follow `execution_policy` and `safe_next_steps` in order; do not treat "clean slate" / "fresh install" / "start from scratch" as permission to delete existing journal data
6. All Python/CLI commands must use the virtual environment path specified by the document
7. If any step fails, stop immediately and report the exact error
8. Report back clearly in English per the document, and once skill sync succeeds, hand off to Alfred for first-meeting onboarding
```

</details>

<details>
<summary>⌨️ Common commands & editable source install (click to expand)</summary>

<br>

```bash
# Editable install from source (developers)
git clone https://github.com/DrDexter6000/life-index.git
cd life-index
python3 -m venv .venv
.venv/bin/pip install -e .    # Windows: .venv\Scripts\pip install -e .
```

| Action | Command |
| :--- | :--- |
| Full command list / per-command help | `life-index --help` / `life-index <command> --help` |
| Version + commit | `life-index --version` |
| Verbatim fragment / structured journal | `life-index fragment add` / `life-index write` |
| Search / one-call read-only briefing | `life-index search --query "..."` / `life-index brief --view session` |
| Day Digest & logical backlinks | `life-index digest write` / `life-index digest link` |
| Photo EXIF timeline import / single probe | `life-index import --source media.photo_timeline` / `life-index attachment inspect` |
| Repair both SQLite and navigation indexes | `life-index index` (full rebuild: `--rebuild`) |
| Generate human-readable Markdown indexes on demand | `life-index generate-index` |
| Complete restorable local backup (plaintext + SHA-256 manifest) | `life-index backup --dest <dir> --full` |
| Launch optional 6-tool MCP server (stdio) | `python -P -m tools.mcp_projection` (requires `life-index[mcp]`) |
| Run unit tests | `python -m pytest tests/unit/ -v` |

> **Safe debugging**: for manual testing or smoke checks, always set a temporary `LIFE_INDEX_DATA_DIR` sandbox instead of touching real user data. To remove only the delivered agent skill without touching journals, run `life-index sync-skill --uninstall --host-home ~`.

</details>

<details>
<summary>🔍 Troubleshooting (click to expand)</summary>

<br>

**Skill trigger is unreliable** → start with `"/life-index" + intent` or `Hello Alfred` (e.g. `/life-index note this: ...`)

**Garbled non-ASCII text on Windows PowerShell** → Windows PowerShell 5.1 pipes default to non-UTF-8; write a UTF-8 (no BOM) JSON file and pass `--data-file <file>`, or use MCP `fragment_add`

**Tool error (`ModuleNotFoundError`)** → make sure you use `.venv/bin/python` (not system Python); inside a host skill directory, read its `LAUNCHER.json` (`AGENT_ONBOARDING.md` lives in the repository, not the skill directory, and is for install/upgrade/repair diagnosis); or run `life-index bootstrap --json` to classify the install

**Fresh install shows degraded health** → for a brand-new / empty-data install, a pre-init `degraded` is expected, not a failure; if `safe_next_steps` includes index or skill-artifact commands, run them in order and re-run health

**A legacy integration still passes `--semantic*`** → it is a compatibility no-op; it will not install a model, build a vector index, or change results. Core retrieval is Keyword + Index Tree + Entity Graph; for "search by meaning," let your host Agent rewrite the query and run multi-pass retrieval

**Upgrading to a new version** → run `life-index bootstrap --json` first and follow `execution_policy` and `safe_next_steps`; always re-run `life-index sync-skill` from the upgraded install afterward

</details>

---

## Why Life Index Exists

Everyone is building memory for AI.

Your knowledge base manages what you have learned. Your Agent remembers what you just said. The whole industry is racing to make information more efficient and AI more capable.

**But who is paying attention to what you, as a human being, are quietly losing?**

> Your Notion stores knowledge — but it did not record the moment your heart skipped the first time you saw her.
> Your Agent remembers last week's decision — until a scoring rule decides it is "no longer relevant."
> That decision that changed your life ten years ago — do you still remember how it felt?

| | **Life Index** | **Knowledge Base** (Notion / Obsidian) | **Agent Memory** (Mem0 / Zep, etc.) |
| :--- | :--- | :--- | :--- |
| **Core question** | "How did I feel back then?" | "What do I know right now?" | "What did I just say?" |
| **How it evolves** | **Append-only — every mental growth ring remains** | Continuously refactored and rewritten as thinking evolves | Scored, compressed, and evicted over time |
| **Shelf life** | **Permanent — engineered as legacy** | Long-term, organized around current knowledge | Short-lived working context |
| **Relation to Agents** | **Deterministic atomic tool layer built for Agents** (enum errors, quote checks, zero bundled LLM) | Built primarily for human editing (Obsidian is also local Markdown, without immutable-original & Agent contracts) | Compresses memory inside the Agent loop (cloud or self-hosted), prioritizing task utility over verbatim history |

Life Index guards one thing: **keeping the fragments of your life searchable, traceable, and never silently overwritten.**

### A Father's Starting Point

This is the first repository I ever created on GitHub.

I am an ordinary father with no programming background — even this README was written with AI's help. I did not create Life Index to show off technical skill. I created it because I urgently needed **a dedicated place for the fragments of a life**.

For me, Life Index becomes real late at night: I stumble onto photos of my daughter when she was two, and that complicated feeling — happiness braided with loss — can finally be pinned down. Not just her smile, but my heartbeat as her father, the light on the balcony, and the sharp awareness that *this moment is already passing*. These records may one day become a **digital family letter**: perhaps when I am gone, she will open these files like an old book and find not only her father's love, but also the mistakes, lessons, and hard-won judgment of a life lived before her.

<details>
<summary>📎 What does a real entry look like? (click to expand)</summary>

```yaml
---
schema_version: 3
title: "Missing the Diaper Hero"
date: 2026-03-04T19:43:02
location: "Chongqing, China"
weather: "Cloudy (scattered clouds, passing showers) 18.5°C / 12.0°C"
mood: ["longing", "warmth", "melancholy"]
entities: []
people: ["Tuan Tuan"]
tags: ["parenthood", "memory", "growth", "bittersweet"]
project: "LifeIndex"
topic: ["think", "create"]
abstract: "Looking at old photos of my daughter Tuan Tuan, missing the diaper hero around age two, and feeling the passage of time and fatherly love."
links: []
attachments: [{"filename": "2yo_Tuantuan.jpg", "rel_path": "../../../attachments/2026/03/2yo_Tuantuan.jpg", "description": "Tuan Tuan at age two"}]
---

# Missing the Diaper Hero

While looking through old files, I saw photos of Tuan Tuan when she was little, around age two, still our diaper hero.

Suddenly I felt a wave of sadness. I miss that tiny child so much. I wish I could see her again, just once, and feel that small warm bundle in my arms again.

After age three, Tuan Tuan is still the most important, most precious being in my universe.
But truly, that diaper hero who once stole my soul has grown up. The time that belonged to me and that baby is gone for good.

I want our family to stay forever in the days when Tuan Tuan was two — and I also want her to grow up and see a wider, more beautiful world.
Anyway, little one, Dad misses you.

![Tuan Tuan at age two](../../../attachments/2026/03/2yo_Tuantuan.jpg)
```

<p align="center">
  <img src="./assets/2yo_Tuantuan.jpg" alt="Tuan Tuan at age two" width="400">
  <br>
  <em>— the little one who stole my heart</em>
</p>

</details>

---

## Four Promises & Data Safety Guarantees

Around **writing a life + searching a life**, we make four promises locked in the [CHARTER](./CHARTER.md) — only ever strengthened, never weakened — backed directly by code and automated gates:

| | Promise | In one line |
| :---: | :--- | :--- |
| **P1** | **Growth Rings** | Every entry stays; edits keep byte-level revisions and notes never alter original text. |
| **P2** | **Complete Without LLM · Stronger With** | CLI Core records and searches with zero LLM calls; Agent orchestration only makes it stronger. |
| **P3** | **Plain Markdown Forever** | If Life Index disappears tomorrow, your data still opens in any text editor. |
| **P4** | **Engineered for 50 Years** | It began as a father's letter to his daughter, engineered to outlive its author. |

### How Your Data Is Protected in Code (Auditable, Not Just Slogans)

- **Physical anti-overwrite**: `fragment add` and `write` stage to a same-directory temp file, `fsync`, and publish via create-only `os.link` so existing entries are never overwritten; `edit` runs a lossless round-trip serialization guard (`E0202` fail-closed) and archives prior bytes into `.revisions/` before replacing.
- **Zero-edit fragment notes**: When you clarify or correct a fragment later, `fragment note` leaves your original words byte-for-byte untouched and appends an isolated note block with a random boundary; search even reports `matched_in: "original" | "note" | "both"`.
- **Anti-hallucination hard gate on digests**: `digest write` verifies every quote attributed to a fragment exists **verbatim** in that fragment (rejecting with `E0904` otherwise), requires explicit `written_by` attribution on AI-proposed descriptive fields, and keeps digests strictly isolated from the verbatim FTS pool.
- **Reversible cleanup, fault injection & machine-enforced no-LLM**: No CLI command physically deletes your journals; maintenance quarantines items into `.trash/maintenance/` with SHA-256 restore. The write pipeline is backed by 20+ fault-injection scenarios, 380+ test files, and an AST-level static no-LLM gate (`.github/scripts/check_l2_no_llm.py`).
- **Four honest boundaries to know upfront**:
  1. **Plaintext backup & encryption responsibility**: `life-index backup` creates **plaintext copies + a SHA-256 recovery manifest** (use `life-index backup --dest <dir> --full` for verified complete disaster recovery; unmanifested incremental/legacy backup directories also restore present standing documents, `entity_graph.yaml`, and `.revisions/`, without SHA-256 manifest verification). **The tool does not encrypt backups** — encrypt locally before syncing anywhere to the cloud.
  2. **Offline boundary**: `fragment add` and `search` are 100% offline (`search` may refresh rebuildable `.index/` only, never touching source data). `write` queries Open-Meteo when location is set without weather, `bootstrap`/`upgrade` check PyPI versions, and `source_url` downloads remote attachments — set `LIFE_INDEX_NO_NET=1` to disable weather and version network calls.
  3. **Schema migration boundary**: `edit`, `digest`, `alfred.md`, `user_profile.md`, and `migrate --apply` all preserve pre-rewrite bytes under `.revisions/`; `migrate --apply` drops retired v2 fields during deterministic schema upgrades, so running `backup --full` first is still recommended.
  4. **Human-readable index cleanup boundary**: `INDEX.md`, `index_YYYY.md`, `index_YYYY-MM.md`, and `by-topic/` are never auto-deleted and preserve human-written review prose; `Entities/*.md` are regenerable entity profile pages whose stale pages may be pruned on explicit `generate-index`.

<details>
<summary>Open · Constraint carriers and falsification conditions</summary>

<br>

**P1 · Growth Rings**

> Agent memory evicts by score; knowledge bases overwrite as thinking evolves. Life Index chooses a third path: **append, do not replace**. A belief you held five years ago — even one you later outgrew — is still a ring of yours.
> · **Constraint**: [CHARTER](./CHARTER.md) §1.2 plain-text permanence
> · **Falsification**: any `edit_journal` operation that loses prior content is a breach.

**P2 · Complete Without LLM · Stronger With**

> The industry habit is to publish a polished **end-to-end + LLM-synthesized** score, making it look like the retrieval system's own ability. Life Index does the opposite — **CLI Core proves its own floor; LLM enhancement is explicit opt-in**: search results come from deterministic code (auditable, reproducible, zero-token, fully offline); switching between Claude / GPT / DeepSeek / a local Llama changes nothing on the CLI Core side. **The LLM is frosting, not foundation; the foundation already stands.**
> · **Constraint**: [CHARTER](./CHARTER.md) §1.5 + §1.9 + §1.10 + §1.11 (§1.11 is in the §5.3 non-weakenable list)
> · **Current verification surface**: 20+ CLI commands · automated unit, contract, and integration test suite · public synthetic token-match blocker (sentinel on scan path + full recall-first contract suite) · private quality eval is advisory evidence only
> · **Falsification**: (a) a default L2 retrieval path adds precision-threshold truncation that drops token-match candidates; (b) any default-path module implicitly bundles an LLM / initializes a provider client / reads an API key; (c) the default path introduces an embedding model or vector-index build — any one is a breach.

**P3 · Plain Markdown Forever**

> The SQLite indexes under `.index/` and the navigation projection under `.life-index/index-b/` are all rebuildable. Your journals, attachments, entity graph, and standing documents open in any text editor with no Life Index present. **Software may vanish; the data does not.**
> · **Constraint**: [CHARTER](./CHARTER.md) §1.1 + §1.2 + §1.6 (all in the §5.3 non-weakenable list)
> · **Falsification**: user-originated content is stored only in a non-Markdown format, or `.index/` and `.life-index/index-b/` cannot be fully rebuilt from source data.

**P4 · Engineered for 50 Years**

> CHARTER §5.3's non-weakenable list binds every future maintainer — they may only make the promises **stricter**, never looser.
> · **Constraint**: [CHARTER](./CHARTER.md) §5.3 unmodifiable clauses
> · **Falsification**: §5.3 itself, or any of §1.1, §1.2, §1.6, §1.11, is weakened.

</details>

> *Even if Life Index remains a lonely repository with one developer, one user, and zero stars forever, I will keep working on it. Because that user is me, and what it preserves is what I want to leave for my daughter.*

### What We Deliberately Don't Do

**✕ Cloud storage · ✕ Rich-text editing · ✕ Real-time collaboration · ✕ Bundled LLM / embedding model · ✕ In-tool Vector RAG · ✕ AI that thinks for you**

For the reasoning behind these trade-offs, see → [Design Decisions](#design-decisions).

---

## Vision & Architecture

### Vision: From Life Fragments to a Digital Persona

Life Index begins as a father's journal, but it does not end there. As you keep recording — one year, five years, twenty years — those fragments grow into **rings of mind**:

```
One entry today → one year of emotional trajectory → ten years of life narrative · complete growth rings → a digital persona unlike anyone else's
```

Decades from now, once the records are dense enough, they may help answer one question:

> **"If Dad were still here, how would he see this?"**

That is not science fiction — it is the long horizon of Life Index. And the first step, a reliable life archive that belongs to you, **already exists.**

<details>
<summary>A monologue about the soul (click to expand)</summary>

<br>

> From the moment we are born, the brain is a carbon-based multimodal system slowly shaped by time.
>
> It spends a lifetime collecting fragmented training data through five sensory channels,
> doing unsupervised learning in the dreamscapes of memory,
> and tuning the weights between synapses until an emergent phenomenon called "the soul" begins to exhibit self-awareness.
>
> Life Index is not an Agent memory system, and it is not a knowledge base.
> It is a digital transcription of the long carbon-based computation we call a human soul.
>
> If enough fragments are gathered, perhaps one day
> that core, engraved with the memory of a whole life,
> will hatch a silicon soul and keep walking toward the far edge of time.

</details>

### Four Layers: The Deeper You Go, the Longer It Lasts

```
┌──────────────────────────────────────┐
│          Interface Layer             │
│    Natural language (Agent)   GUI    │   <- how you interact
│    1-3 year lifespan, UX-driven      │
└──────────┬───────────────┬───────────┘
           │               │
           │    ┌──────────▼──────────┐
           │    │ Intelligence Layer  │   <- only when "thinking" is needed (your host Agent)
           │    │ Recall orchestration│
           │    │ LLM reasoning       │
           │    └──────────┬──────────┘
           │               │
           ▼               ▼
┌──────────────────────────────────────┐
│           CLI Core (SSOT)            │
│    Write · Search · Index · Entity   │   <- single authority for operations
│    Deterministic, direct, no Agent   │
│    5-10 year lifespan                │
└──────────────────┬───────────────────┘
                   │
                   ▼
┌──────────────────────────────────────┐
│    ~/Documents/Life-Index/           │
│    Plain Markdown + YAML + Graph     │   <- your digital legacy (source of truth)
│    Journals/ · attachments/ · .revisions/ │
│    Readable by any text editor       │
│    50 year lifespan                  │
└──────────────────────────────────────┘
```

**One rule: don't ask an Agent what deterministic code can settle; ask an Agent only when thought is required.** Deterministic operations (writing, searching by tag/keyword/entity, browsing the timeline) call CLI Core directly; operations that need "thinking" (open-ended recall orchestration, memoir synthesis, digital persona) go through the Intelligence Layer — and that layer is **your host Agent**, not intelligence built into Life Index.

### Two Things × Two Layers

| | **L2 · CLI Core**<br>Deterministic · zero LLM · zero token | **L3 · Agentic Enhancement**<br>Your Agent · your LLM · your API key |
| :--- | :--- | :--- |
| **✍️ write**<br>record life | Verbatim fragments (`fragment add`), isolated notes (`fragment note`) & structured revisions<br>Day Digest quote verification & logical backlinks (`digest write` / `link`)<br>Lossless attachments, EXIF extraction, optional weather lookup (`LIFE_INDEX_NO_NET=1` disables) & live index updates | Day Digest drafting & `related_entries` link judgment<br>Sentiment / entity / tag suggestions<br>Editing and reflection suggestions |
| **🔍 search**<br>retrieve life | FTS5 keyword search (`retrieval_coverage.v1`, non-truncating) & read-only `backlinked_by` queries<br>Rebuildable directory navigation (auto-fresh on writes)<br>Entity Graph alias & kinship deterministic expansion<br>One-call physically read-only `brief --view session` / `day` | Query rewrite / intent detection<br>Multi-pass retrieval orchestration<br>Evidence filtering / summary / explanation<br>Source-cited answers & reports |

> *The intelligence is yours; the memory is yours; Life Index is the protocol layer where they meet.*

### Roadmap

**CLI Core's current stable line** is in daily personal use; the current package version is owned by `life-index --version` and [CHANGELOG.md](./CHANGELOG.md). **The foundation is laid; the GUI experience layer evolves in its own public repository over the executable [GUI 2.0 integration contract](./docs/GUI_2_0_CONTRACT.md).**

<details>
<summary>🧱 The foundation already built (CLI Core, click to expand)</summary>

<br>

| Capability | Status | Notes |
| :--- | :---: | :--- |
| Verbatim fragments + isolated notes + revisions | ✅ | `fragment add` / `note` leave original words untouched; `write` / `edit` guard round-trip fidelity and archive `.revisions/` |
| Day digests + logical backlinks | ✅ | `digest write` verbatim quote verification + `written_by` attribution; `digest link` / `candidates` & read-only `backlinked_by` |
| One-call read-only briefing (`brief`) | ✅ | `brief --view session` / `day` returns session-start / end-of-day facts with zero writes, zero locks, zero subprocesses |
| Live dual-projection indexing + unified repair | ✅ | Writes keep SQLite (`.index/`) and rebuildable navigation trees (`.life-index/index-b/`) fresh; one `life-index index` repairs both |
| Optional thin MCP projection (6 tools) | ✅ | `life-index[mcp]` (`python -P -m tools.mcp_projection`): only `fragment_add` writes; `health` / `journal_get` / `brief` / `attachment_inspect` are physically read-only; `search` refreshes `.index/` only |
| Photo EXIF timeline import & probe | ✅ | `import --source media.photo_timeline` extracts JPG/PNG/HEIC EXIF into day-grouped archives; `attachment inspect` probes local or archived files read-only |
| Recall-first search + Entity Graph expansion | ✅ | Non-truncating candidate retrieval; kinship/role expansion, dynamic tokenizer dictionary injection, single-char suppression, FTS5 escaping |
| Data doctor + reversible quarantine + backup | ✅ | `maintenance audit` / `verify`; `.trash/maintenance/` SHA-256 restore; plaintext full/incremental backup + SHA-256 manifest (complete restore via `--full`) |
| One-page diagnostic onboarding (`bootstrap`) | ✅ | Read-only diagnosis emitting `execution_policy` & `safe_next_steps`; `sync-skill` delivers skills and `LAUNCHER.json` |
| Cross-platform design & gate coverage | ✅ | Designed for Windows / macOS / Linux (Python 3.11+); authoritative local `scripts/gate.py` tests Windows + WSL Linux, GitHub advisory Backstop runs Linux |

</details>

<details>
<summary>🔭 Future modules (click to expand)</summary>

<br>

On top of a solid CLI Core + GUI, more modules will grow — each a combination of **stable record format + deterministic retrieval + Entity Graph enrichment + host-Agent orchestration**:

| Module | Codename | Description |
| :--- | :--- | :--- |
| Visual photo rings (GUI) | **Light Rings** | Build cross-year visual maps and magazine reviews in the GUI on top of the CLI's EXIF timeline |
| Social history import | **Retrograde** | Parse official platform export zips and bring 20 years of posts into Life Index |
| Childhood memory entry | **Time Traveler** | Those precious childhood fragments can be recorded now |
| Memoir generation | **Memoir Engine** | Weave fragmented journals into a coherent narrative; your life, as a book |
| Digital persona | **Digital Soul** | The ultimate capability after decades of records — "If Dad were still here..." |

</details>

<details>
<summary>🕰️ 50-year survivability (click to expand)</summary>

<br>

Fifty years spans at least three hardware generations, several operating-system eras, and possibly the rest of my own life. Asking a one-person project to survive that long is almost arrogant. But Life Index makes the promise precisely by admitting the arrogance:

- **The data layer** keeps the promise with Markdown + YAML — if the name "Life Index" disappears, your journals still open in any text editor.
- **The contract layer** keeps the promise with external constraints — [CHARTER §5.3](./CHARTER.md) locks data sovereignty, plain-text permanence, backward compatibility, and recall-first retrieval into a non-weakenable list.
- **The author layer** is the weakest part — I cannot pretend I will live 50 years, but as long as I write code, the charter's zeroth rule holds: the charter outranks the code, and outranks me.

**Fifty years does not mean "I promise to live that long." It means "today's me has placed constraints on future me."**

</details>

---

## Design Decisions

> A few of Life Index's key trade-offs — none of them technical debt, all **evidence-backed, architecturally consistent, deliberate choices**.

<details>
<summary>🧭 Why no in-tool vector RAG (click to expand)</summary>

<br>

Many people's first question about Life Index: it's a personal retrieval system in 2026 — why is the default search still keyword, not vector semantics?

It is a deliberate choice, with four layers of reasoning:

**① Architecture — intelligence belongs to the host Agent; the tool does deterministic primitives only.**
Life Index gives the host Agent auditable, reproducible, zero-token, offline deterministic primitives; "understanding meaning" belongs to an ever-stronger host Agent. Stuffing semantics inside the tool inserts a silently fallible probabilistic layer between the Agent and the data.

**② Retrieval — recall-first keyword floor; vectors stay out of the default path.**
The retrieval layer's promise is "don't miss any fragment of your life" ([CHARTER §1.11](./CHARTER.md)), requiring **recall-first** behavior: faithfully return every token-match candidate without relevance-threshold truncation. Vector retrieval is inherently noisy and pulls against recall-first.

**③ Verification — the public blocker protects recall-first without publishing private-corpus fingerprints.**
The repository's synthetic token-match blocker prevents deletion of real matches alongside the full recall-first contract suite. Local/private quality eval remains advisory evidence for observing ranking behavior and never overrides Core truth.

**④ Engineering — lighter, faster, offline install.**
In-tool semantic retrieval used to pull a ~**1.3 GB** ML stack (torch + CUDA) and drag first-time install to ~**16 minutes**. That dependency stack has been removed completely; default install is instant and offline. `--semantic*` flags remain only as compatibility no-ops.

</details>

<details>
<summary>🤖 Agent-Native & AaaU: Agent as a User (click to expand)</summary>

<br>

> Agent-First means "remembering Agents later." Agent-Native means "the system speaks an Agent's tongue from line one." **AaaU (Agent as a User)** goes one step further: **since your host Agent operates the CLI every day on your behalf, treat the Agent's ergonomics as a real UX discipline.**

Life Index has two users: you decide what matters and what stays, while your host Agent calls the CLI daily to capture, organize, retrieve, and audit. Rather than bolting AI onto a human CLI:

- **Defaults and guidance over memorization**: rules the Agent once had to memorize are pushed into sensible defaults, one-call read-only briefings (`brief`), a lean progressive-disclosure `SKILL.md`, and enum error codes that state what to do next.
- **Friction fixed in the tool, not patched in prompts**: every rough edge surfaced in real journaling (bloated context, redundant index upkeep, Windows PowerShell encoding traps, extra round-trips) is fixed directly in the CLI. **Your Agent starts where ours left off, while a human still owns the memories, sets the direction, and decides what stays.**
- **Built-in ethical restraint**: interaction style choices never mark a recommended default, option-card clicks never fabricate fake user fragments, and casual chat is never silently archived.

We give Agents **precise, low-friction machine interfaces**, and give humans **natural-language conversation and a magazine-grade visual experience**.

</details>

<details>
<summary>📐 Three design lines (click to expand)</summary>

<br>

```
Prefer simple features over complex systems.
Prefer manual maintenance over automation traps.
Prefer reliability over performance.
```

Vector-threshold tuning, heavy model installs, and silent summary overwrites all easily become the "automation trap" of the second line. Keyword + Entity Graph + rebuildable directory navigation is simple, auditable, and reproducible.

</details>

<details>
<summary>🔒 Data Sovereignty & Directory Layout: Must Back Up vs. Rebuildable (click to expand)</summary>

<br>

Life Index is local-first and keeps program and data completely separated under your user directory:

```
~/Documents/Life-Index/
│
│  -- Must back up (source of truth; survives without Life Index) --
├── Journals/                    # Fragments, structured journals & day digests (YYYY/MM/)
│   └── 2026/03/...
├── attachments/                 # Original photos, videos, voice notes (lossless bytes)
├── entity_graph.yaml            # People / places / topics entity graph & aliases
├── alfred.md / user_profile.md  # Optional standing steward & user profiles
├── .revisions/                  # Byte-level snapshots before revisions
├── .trash/maintenance/          # Reversible quarantine (SHA-256 restore)
├── .life-index/config.yaml      # Optional user config (and ingest ledgers)
│
│  -- Rebuildable at any time (derived state) --
├── .index/ & .cache/            # SQLite FTS5, relation graph & metadata cache (auto-fresh)
├── .life-index/index-b/         # Rebuildable directory navigation projection (auto-fresh)
└── INDEX.md / by-topic/ / Entities/  # On-demand human Markdown (`generate-index`)
```

Delete `.index/`, `.cache/`, or `.life-index/index-b/` at any time and run `life-index index --rebuild` to rebuild all retrieval and navigation projections cleanly (**do not delete the entire `.life-index/` folder, as it also holds your optional `config.yaml`**).

> **Backup reminder**: run `life-index backup --dest <dir> --full` to create a complete restorable plaintext backup with a SHA-256 recovery manifest. **The tool does not encrypt backups** — encrypt locally before uploading to any third-party cloud service.

</details>

---

## Documentation

| Document | When to read |
| :--- | :--- |
| **[CHARTER.md](./CHARTER.md)** | **Project constitution — invariants and non-weakenable promises** |
| **[SKILL.md](./SKILL.md)** | Agent skill definition, triggers, and daily workflows |
| **[AGENT_ONBOARDING.md](./AGENT_ONBOARDING.md)** | Agent install, upgrade, repair, and handoff guide |
| **[CHANGELOG.md](./CHANGELOG.md)** | Release history and upgrade compatibility notes |
| **[API.md](./docs/API.md)** | CLI parameters, response envelopes, and error contracts |
| **[GUI_2_0_CONTRACT.md](./docs/GUI_2_0_CONTRACT.md)** | Executable GUI 2.0 → CLI integration contract |
| **[ARCHITECTURE.md](./docs/ARCHITECTURE.md)** | Implementation architecture, data formats, and ADRs |
| **[ENTITY_GRAPH.md](./docs/ENTITY_GRAPH.md)** | Entity Graph operating and alias-expansion contract |
| **[VERSIONING.md](./docs/VERSIONING.md)** | Versioning and release policy |

## Contributing

Life Index is driven by real daily use, and the idea has outgrown "a father writing logs for his daughter." If you are a creator, therapist, family historian, agent-native engineer, or quantified-self practitioner, contributions are welcome:

- **Module development** — each [future module](#roadmap) is a self-contained unit following [CHARTER §1.9](./CHARTER.md) agent-native principles with no bundled LLM.
- **Open an Issue** — share your use case, report a bug, or propose a module direction.
- **Translation / share your story** — help more people read this in their own language; if Life Index helped preserve a moment that mattered, we would love to hear it.

## License

[GNU Affero General Public License v3.0](./LICENSE) (`AGPL-3.0-only`) — your life data belongs to you.

Plain-language summary: local use, personal journaling, and running Life Index on your own machine are unaffected. If you offer a hosted or networked derivative service based on a modified version, AGPL requires you to publish the corresponding service source and modifications.

---

> *"I want our family to stay forever in the days when Tuan Tuan was two — and I also want her to grow up and see a wider, more beautiful world.*  
> *Anyway, little one, Dad misses you."*  
> *— from the first Life Index entry, March 4, 2026*
>
> *Tuan Tuan, this one is for you. This is not a record of her growth. It is a record of my love for her.*
