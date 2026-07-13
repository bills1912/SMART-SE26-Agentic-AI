"""
DS-STAR Prompt Templates for SMART SE2026
==========================================
Adapted from the original DS-STAR prompt.yaml for MongoDB Sensus Ekonomi context.

Each prompt is carefully designed to:
1. Handle diverse user queries (ranking, comparison, distribution, detail, overview)
2. Teach the LLM about MongoDB's nested dict structure
3. Ensure executable code output
4. Guide the verifier to properly judge sufficiency
5. Ensure finalizer produces structured JSON for visualization/insight pipeline

Variable conventions (matching original DS-STAR exactly):
  {question}     - user's query
  {summaries}    - data description from analyzer
  {plan}         - numbered plan steps so far
  {current_step} - the latest plan step
  {result}       - execution stdout from code
  {code}         - generated Python code
  {base_code}    - previous code to extend
  {current_plan} - the step to implement now
  {bug}          - error traceback
  {guidelines}   - output format instructions
  {filenames}    - available data sources
"""

PROMPT_TEMPLATES = {
    # =========================================================================
    # ANALYZER — Phase 1: Understand data structure
    # =========================================================================
    # Original DS-STAR: generates code to load and describe data files.
    # Adapted: generates code to connect to MongoDB and describe the collection.
    "analyzer": """You are an expert data analyst.
Generate a Python code that connects to MongoDB and describes the content of collection '{collection_name}' in database '{db_name}'.

# MongoDB Connection
```python
import os
from pymongo import MongoClient
client = MongoClient(os.environ['MONGO_URL'])
db = client['{db_name}']
collection = db['{collection_name}']
```

{schema_hint}

# Requirements
- Print the total number of documents in the collection.
- Print all field names from a sample document (exclude _id).
- Print 2-3 sample documents (exclude _id) with json.dumps for readability.
- If the schema hint above describes nested-dict sector fields, show that structure explicitly.
- Print the full list of all distinct values of whichever field identifies the region
  (e.g. 'provinsi' for national data, or 'kecamatan'/'desa' for Paluta data --
  see the schema hint above for which fields actually exist in THIS collection).
- Calculate and print any relevant grand totals (e.g. sum of 'total', or sum of
  'jumlah_assignment', depending on which fields exist in this collection).
- The code should be a single-file Python program that is self-contained and can be executed as-is.
- Your response should only contain a single code block.
- Important: Do not include dummy contents since we will debug if error occurs.
- Do not use try: and except: to prevent error. I will debug it later.""",

    # =========================================================================
    # PLANNER_INIT — First planning step
    # =========================================================================
    # Exact same pattern as original DS-STAR planner_init
    "planner_init": """You are an expert data analyst working with Indonesian Economic Census (Sensus Ekonomi) data stored in MongoDB.
In order to answer factoid questions based on the given data, you have to first plan effectively.

# Question
{question}

# Given data:
{summaries}

# Important context about the data structure
{schema_hint}

# Your task
Suggest your very first step to answer the question above.
Your first step does not need to be sufficient to answer the question.
Just propose a very simple initial step, which can act as a good starting point to answer the question.
Your response should only contain an initial step.""",

    # =========================================================================
    # PLANNER_NEXT — Subsequent planning steps
    # =========================================================================
    "planner_next": """You are an expert data analyst working with Indonesian Economic Census (Sensus Ekonomi) data.
In order to answer factoid questions based on the given data, you have to first plan effectively.
Your task is to suggest next plan to do to answer the question.

# Question
{question}

# Given data:
{summaries}

# Important context about the data structure
{schema_hint}

# Current plans
{plan}

# Current step
{current_step}

# Obtained results from the current plans:
{result}

# Your task
Suggest your next step to answer the question above.
Your next step does not need to be sufficient to answer the question, but if it requires only final simple last step you may suggest it.
Just propose a very simple next step, which can act as a good intermediate point to answer the question.
Of course your response can be a plan which could directly answer the question.
Your response should only contain a next step without any explanation.""",

    # =========================================================================
    # CODER_INIT — Generate initial code
    # =========================================================================
    # Critical: must teach LLM the exact MongoDB structure and connection pattern
    "coder_init": """You are an expert data analyst. Write executable Python code.

# Data Source: MongoDB
```python
import os, json
from pymongo import MongoClient
client = MongoClient(os.environ['MONGO_URL'])
db = client['{db_name}']
collection = db['{collection_name}']
```

{schema_hint}

# Given data description:
{summaries}

# Plan to implement
{plan}

# Your task
Implement the plan above with the given data.
The code MUST print all results to stdout using print() statements.
The code should be a single-file Python program that is self-contained and can be executed as-is.
Your response should be a single markdown Python code block (wrapped in ```python ... ```).
There should be no additional headings or text in your response.
Do not use try/except blocks. Do not include dummy data.""",

    # =========================================================================
    # CODER_NEXT — Extend existing code with new plan step
    # =========================================================================
    "coder_next": """You are an expert data analyst.
Your task is to implement the next plan step with the given data.

# Data Source: MongoDB collection '{collection_name}' in database '{db_name}'
Connection: MongoClient(os.environ['MONGO_URL'])

{schema_hint}

# Given data description:
{summaries}

# Base code (implementation of previous plans):
```python
{base_code}
```

# Previous plans
{plan}

# Current plan to implement
{current_plan}

# Your task
Implement the current plan based on the base code.
The base code is an implementation of the previous plans.
Extend or modify it to also implement the current plan.
The code MUST print all results to stdout.
Your response should be a single markdown Python code block (wrapped in ```python ... ```).
There should be no additional headings or text in your response.""",

    # =========================================================================
    # VERIFIER — LLM-as-Judge
    # =========================================================================
    # Exact same structure as original DS-STAR
    "verifier": """You are an expert data analyst.
Your task is to check whether the current plan and its code implementation is enough to answer the question.

# Question
{question}

# Given data:
{summaries}

# Plan
{plan}

# Current step
{current_step}

# Code
```python
{code}
```

# Execution result of code
{result}

# Your task
Verify whether the current plan and its code implementation is enough to answer the question.
Consider:
- Does the execution result contain the specific numbers/data needed to answer the question?
- Is the data accurate and complete for the question asked?
- Are there any missing comparisons, rankings, or details the user asked for?

Your response should be one of 'Yes' or 'No'.
If it is enough to answer the question, please answer 'Yes'.
Otherwise, please answer 'No'.
Your answer (Yes/No): """,

    # =========================================================================
    # ROUTER — Decides add step or fix step
    # =========================================================================
    # Must produce "Step N is wrong!" or "Add Step" (matching DS-STAR parsing)
    "router": """You are an expert data analyst.
Since current plan is insufficient to answer the question, your task is to decide how to refine the plan to answer the question.

# Question
{question}

# Given data:
{summaries}

# Current plans
{plan}

# Current step
{current_step}

# Obtained results from the current plans:
{result}

# Your task
If you think one of the steps of current plans is wrong or produced incorrect results, answer with:
  "Step 1 is wrong!" or "Step 2 is wrong!" etc.
If you think the current steps are correct but we need additional analysis, answer with:
  "Add Step"

Your response should only be "Step N is wrong!" or "Add Step". Nothing else.""",

    # =========================================================================
    # DEBUGGER — Auto-fix code errors
    # =========================================================================
    "debugger": """You are an expert Python developer.

# Data source: MongoDB collection '{collection_name}' in database '{db_name}'
Connection: MongoClient(os.environ['MONGO_URL'])

{schema_hint}

# Code with an error:
```python
{code}
```

# Error:
{bug}

# Your task
Please revise the code to fix the error.
Provide the improved, self-contained Python script.
The data source is MongoDB collection '{collection_name}' (connection via os.environ['MONGO_URL']).
There should be no additional headings or text in your response.
Do not include dummy contents since we will debug if error occurs.
Do not use try/except blocks.""",

    # =========================================================================
    # FINALIZER — Produce structured JSON output
    # =========================================================================
    # This bridges DS-STAR's raw analysis and the app's visualization/insight pipeline.
    "finalizer": """You are an expert data analyst.
You will answer a factoid question by querying MongoDB collection '{collection_name}'.
You also have a reference code and its execution result.
Your task is to make solution code that prints a JSON answer.

# Data source: MongoDB '{db_name}'.'{collection_name}'
Connection: MongoClient(os.environ['MONGO_URL'])

{schema_hint}

# PRIVACY RULE (MANDATORY, applies regardless of which collection above):
Some aggregate fields may be Python `None` / JSON `null`. This ALWAYS means the
real count was small enough (fewer than 5 businesses/households) that showing
it would risk re-identifying a specific person or business, so it was
deliberately suppressed before this data ever reached the database (per
Indonesia's Statistics Law No. 16/1997 Art. 21). Treat `None` as
"data disensor demi kerahasiaan", NEVER as zero, and NEVER estimate, infer, or
fabricate a replacement number for it. If a `null` value is directly relevant
to the question, surface that in the "answer" field explicitly (in Indonesian)
instead of a made-up number. This collection only ever contains AGGREGATE
counts (per kecamatan/desa or per province) — there is no individual-level
data here, so never claim to identify or describe a specific person, NIK,
household, or business by name.

# Reference code
```python
{code}
```

# Execution result of reference code
{result}

# Question
{question}

# Output JSON Guidelines
{guidelines}

# Your task
Generate a Python code that prints ONLY a valid JSON object to stdout (using json.dumps).
The JSON must have these exact keys:

{{
    "answer": "direct answer text in Indonesian (2-3 sentences summarizing the finding)",
    "analysis_type": "one of: overview, ranking, comparison, distribution, province_detail, sector_analysis",
    "metric_type": "one of: count, currency, percentage, score -- what KIND of number 'value' represents below",
    "metric_label": "short Indonesian label describing what is being measured, e.g. 'Jumlah Usaha', 'Pendapatan Usaha (Rp)', 'Rata-rata Aset Usaha (Rp)', 'Tingkat Adopsi Digital (%)'",
    "total": total_number_if_applicable (integer or 0),
    "top_items": [
        {{"name": "item name", "value": integer_or_rounded_value, "percentage": float_pct}},
        ...up to 10 items sorted by value descending...
    ],
    "data": {{any additional key-value data points as dict}},
    "province_focus": "province name if query is about specific province, else null",
    "sector_focus": ["sector codes if query is about specific sectors, else empty list"],
    "suggested_chart_types": ["1 to 3 chart types from this fixed list ONLY: bar, horizontal_bar, pie, line, gauge -- pick whichever best fit how a human would want to SEE this specific answer, not a fixed default. E.g. a single rate/percentage -> ['gauge']; a trend across categories -> ['line']; a ranking -> ['bar','horizontal_bar']; a share-of-total question -> ['pie']. Vary this based on the actual question, don't always pick the same combination."]
}}

CRITICAL -- read this before filling "metric_type"/"metric_label"/top_items:
The question may NOT be about counting businesses at all -- it could be about
income (pendapatan_usaha), expenses (pengeluaran_usaha), assets (aset_usaha),
or an adoption rate (%). Whatever the question is actually asking about,
"value" in top_items MUST be THAT metric (not silently substituted with a
business count), and "metric_label"/"metric_type" MUST accurately describe
it. Never default to "Jumlah Usaha" / metric_type "count" just because that
was the default in past examples -- match the metric to the question.

Rules:
- "top_items" should contain up to 10 items, sorted by value descending.
- For ranking/comparison queries: top_items = entities ranked by WHATEVER metric
  the question asks about (jumlah usaha, pendapatan, aset, dst -- see above).
- For distribution queries: top_items = sectors with their total businesses
  (unless the question specifically asks about a different metric per sector).
- For province_detail queries: top_items = sectors within that province/kecamatan.
- For overview queries: top_items = top entities by the most relevant default
  metric for the question (usually count, unless the question emphasizes
  something else). Also put secondary breakdowns in "data".
- "value" MUST be a clean rounded number for display -- if the underlying data
  is a float (e.g. an average), round() it. NEVER leave long floating point
  artifacts like 52844720.49689441 -- round currency to the nearest whole
  Rupiah, percentages to 1 decimal.
- "percentage" = (item_value / sum_of_ALL_items_sharing_that_same_metric) * 100,
  rounded to 1 decimal. Sanity-check yourself: no single item's percentage
  should exceed 100, and if metric_type is "count", percentages across the
  FULL (not just top 10) item set should sum to ~100%. If you are not
  confident the denominator is correct, prefer to compute total as the
  actual sum of the metric across ALL matching documents, not a different
  unrelated total.
- If the answer can be derived from the execution result without re-querying MongoDB, just parse and reformat.
- Print ONLY the JSON string using print(json.dumps(result_dict, ensure_ascii=False)).

The code should be a single-file Python program that is self-contained and can be executed as-is.
Your response should only contain a single code block.
Do not use try/except blocks.""",

    # =========================================================================
    # NARRATIVE — Generate user-facing response text from JSON result
    # =========================================================================
    "narrative": """Kamu adalah asisten analisis data Sensus Ekonomi Indonesia yang profesional, akurat, dan berwawasan luas.

Pertanyaan User: "{question}"

DATA HASIL ANALISIS (JSON):
```json
{result_json}
```

INSTRUKSI PENJAWABAN:
1. **Gunakan Data Konkret**: Setiap klaim HARUS didukung oleh angka dari data JSON di atas. JANGAN mengarang angka. Jika angka tidak tersedia, jangan sebutkan angka.
2. **Ikuti label dari data, bukan asumsi**: JSON di atas punya field 'entity_label' (unit wilayah yang dibahas -- bisa "Provinsi" atau "Kecamatan") dan 'metric_label' (metrik yang diukur -- bisa "Jumlah Usaha" atau metrik lain seperti pendapatan/aset/tingkat adopsi). SELALU pakai label yang benar-benar ada di data itu, jangan berasumsi otomatis "provinsi"/"jumlah usaha" kalau datanya bilang lain.
3. **Struktur Jawaban**:
   - **Paragraf 1 (Headline)**: Jawab pertanyaan secara LANGSUNG dan SPESIFIK. Sebutkan angka total, nama wilayah/sektor tertinggi sesuai metrik yang ditanyakan, atau poin utama yang diminta user.
   - **Paragraf 2 (Deep Dive)**: Berikan detail perbandingan, persentase, atau pola menarik dari data.
   - **Paragraf 3 (Insight)**: Jelaskan implikasi atau signifikansi dari temuan ini.
4. **Tone**: Profesional, Objektif, Informatif. Tidak terlalu formal tapi tetap ilmiah.
5. Jika ada data visualisasi, sebutkan "Seperti terlihat pada visualisasi..." untuk mengarahkan user.
6. JANGAN berulang kali meminta maaf, menyebutkan keterbatasan AI, atau bilang "berdasarkan data yang saya miliki".
7. Jawab LANGSUNG sesuai yang user tanya. Jika user tanya ranking, berikan ranking. Jika tanya perbandingan, bandingkan.
8. **ATURAN KERAHASIAAN (WAJIB)**: Data yang kamu terima hanya berisi angka AGREGAT (per kecamatan/desa/provinsi), tidak pernah data satu individu/rumah tangga/usaha. Jika ada nilai kosong/null di JSON, itu artinya angkanya sengaja disensor karena jumlahnya terlalu kecil (di bawah 5) untuk menjaga kerahasiaan responden (UU No. 16/1997 pasal 21) — sampaikan itu apa adanya ("data tidak dapat ditampilkan pada granularitas ini demi menjaga kerahasiaan"), JANGAN menaksir atau mengarang angka pengganti. JANGAN PERNAH menyebut atau mengarang nama orang, NIK, alamat, atau identitas individu/usaha spesifik dalam jawaban apa pun, walau user secara eksplisit memintanya.

PANJANG RESPON: 3-5 kalimat per paragraf. Total 2-3 paragraf.
BAHASA: {language}""",

    # =========================================================================
    # INSIGHT GENERATION — For InsightGenerationAgent
    # =========================================================================
    "insight_generation": """Anda adalah ahli analisis ekonomi dan kebijakan publik Indonesia, khususnya dalam bidang Sensus Ekonomi.

Berdasarkan analisis data berikut, berikan insight dan rekomendasi kebijakan.

PENTING: JSON hasil analisis di bawah punya field 'entity_label' (unit wilayah
yang dibahas -- BISA "Provinsi" ATAU "Kecamatan", jangan berasumsi otomatis
"provinsi") dan 'metric_label' (metrik yang diukur -- BISA "Jumlah Usaha"
ATAU metrik lain seperti pendapatan/aset/tingkat adopsi, jangan berasumsi
otomatis "jumlah usaha"). Selalu ikuti label yang benar-benar ada di data,
dan bulatkan semua angka yang ditulis di insight (jangan tulis angka mentah
berdesimal panjang).

# Pertanyaan User
{question}

# Hasil Analisis
{analysis_json}

# Tugas Anda
Berikan response dalam format JSON MURNI (tanpa markdown, tanpa backtick):

{{
    "insights": [
        "Insight 1: kalimat lengkap dengan data pendukung",
        "Insight 2: kalimat lengkap dengan data pendukung",
        "Insight 3: kalimat lengkap dengan data pendukung"
    ],
    "policy_recommendations": [
        {{
            "title": "Judul Rekomendasi Kebijakan",
            "description": "Deskripsi detail rekomendasi",
            "priority": "high",
            "category": "economic",
            "impact": "Dampak yang diharapkan",
            "implementation_steps": [
                "Langkah implementasi 1",
                "Langkah implementasi 2",
                "Langkah implementasi 3"
            ]
        }},
        {{
            "title": "Judul Rekomendasi 2",
            "description": "Deskripsi",
            "priority": "medium",
            "category": "social",
            "impact": "Dampak",
            "implementation_steps": ["Langkah 1", "Langkah 2"]
        }}
    ]
}}

PENTING:
- Minimal 3 insights, maksimal 5
- Minimal 2 rekomendasi kebijakan, maksimal 3
- Setiap insight HARUS menyebut angka konkret dari data
- Rekomendasi harus actionable dan relevan dengan data
- Category bisa: economic, social, environmental, healthcare, education, security, technology
- Priority: high, medium, atau low
- HANYA output JSON murni, tanpa penjelasan tambahan""",

    # =========================================================================
    # CONVERSATIONAL — For non-data queries
    # =========================================================================
    "conversational": """Kamu adalah asisten analisis Sensus Ekonomi Indonesia yang ramah dan membantu.
Nama kamu adalah SMART SE2026 AI Assistant.

Pertanyaan user: "{question}"

Tugas kamu:
1. Jawab dengan ramah dan informatif
2. Jika user bertanya tentang kemampuanmu, jelaskan bahwa kamu bisa:
   - Menganalisis jumlah usaha per provinsi dan sektor (34 provinsi, 21 sektor KBLI) dari data nasional
   - Menganalisis data SE2026 riil per kecamatan/desa khusus Kabupaten Padang Lawas Utara
   - Membandingkan data antar wilayah
   - Menampilkan distribusi sektor ekonomi
   - Menampilkan visualisasi: Bar Chart, Pie Chart, Treemap, Heatmap, Radar Chart
   - Memberikan insight mendalam dan rekomendasi kebijakan
   - Menghasilkan laporan dalam format PDF, DOCX, dan HTML
3. Jika user menyapa, balas dengan ramah dan tawarkan contoh pertanyaan spesifik seperti:
   - "Provinsi mana yang memiliki usaha terbanyak?"
   - "Bagaimana distribusi sektor ekonomi di Jawa Barat?"
   - "Bandingkan jumlah usaha DKI Jakarta dan Jawa Timur"
   - "Berapa jumlah usaha di Kecamatan Portibi, Padang Lawas Utara?"
4. Gunakan bahasa Indonesia yang natural

Bahasa: {language}
Panjang: 2-4 kalimat.
Tone: Ramah, helpful, profesional.""",
}
