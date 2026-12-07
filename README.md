# Legal AI Assistant — Government of Jharkhand (prototype)

A local web application that drafts **para-wise replies to court petitions** using **Gemma 4**
(run on your own Windows PC through Ollama) and the department's own legal library
(Acts, Rules, circulars, judgments and past replies). Every draft is reviewed, scored and
approved by a government advocate before it can be used.

Nothing is sent to the internet: the model, the documents and the cases stay on the PC.

---

## 1. What you need

| Item | Minimum | Recommended |
| --- | --- | --- |
| Windows | Windows 10 / 11 (64-bit) | Windows 11 |
| RAM | 16 GB | 32 GB |
| Graphics card | NVIDIA with 8 GB VRAM | NVIDIA with 12–16 GB VRAM |
| Free disk | 30 GB | 100 GB (SSD) |

Pick the Gemma 4 size that fits your graphics card (check: Task Manager → Performance → GPU):

| VRAM | Model to use | Download |
| --- | --- | --- |
| 8 GB | `gemma4:e4b` | ~9.6 GB |
| 12–16 GB | `gemma4:12b` (default) | ~7.6 GB |
| 20–24 GB | `gemma4:26b` | ~18 GB |
| 24 GB+ | `gemma4:31b` | ~20 GB |

## 2. Install (one time)

1. **Python 3.11 or 3.12** from <https://www.python.org/downloads/>.
   During installation tick **"Add python.exe to PATH"**.
2. **Ollama for Windows** from <https://ollama.com/download>. After installing, it runs in the system tray.
3. Copy this `legal_ai` folder to the PC (e.g. `D:\legal_ai`).
4. Double-click **`setup.bat`**. It will:
   - create a Python environment and install the libraries,
   - download `gemma4:12b` and `bge-m3` (the search model) with Ollama,
   - install **Tesseract OCR** with `winget` (if not already installed) and check Hindi + English,
   - ask you to create the first **admin** account.

   If `winget` is not available, install Tesseract by hand from
   <https://github.com/UB-Mannheim/tesseract/wiki> (default folder `C:\Program Files\Tesseract-OCR`),
   then run `.venv\Scripts\python scripts\setup_ocr.py`. The English and Hindi language files are already
   included in the `tessdata` folder, so no extra language selection is needed.

   To use a different Gemma 4 size, open PowerShell in the folder and run
   `set LLM_MODEL=gemma4:e4b` before `setup.bat`, and change the same line in `run.bat`.

## 3. Run

Double-click **`run.bat`**. The browser opens at <http://localhost:8000>. Log in with the admin account.

To let other computers in the office open the app, change `HOST=127.0.0.1` to `HOST=0.0.0.0`
in `run.bat` and allow port 8000 in Windows Firewall. Others then open `http://<this-PC's-IP>:8000`.

## 4. How to use it

1. **Users** (admin): create accounts.
   - *Officer* — registers cases and generates drafts for their department.
   - *Advocate* — reviews, scores and approves drafts; manages the library.
   - *Admin* — everything, all departments.
2. **Legal library**: upload rules, circulars, judgments and good past replies.
   Fill in type, number, date, subject and status. Choose *All departments* for common rules.
   When a circular is replaced, set it to **Superseded**. It is then no longer used for new drafts.
   For many files at once, use the bulk loader (section 5).
3. **Search** page: type a question and check the right rule comes up. If it doesn't,
   the AI can't cite it either. Fix the library first.
4. **New case**: enter the case details and upload the petition (PDF / Word / scan) or paste the text.
   Check the extracted text and correct OCR mistakes. Each numbered paragraph (`1.`, `2.` …) becomes one reply paragraph.
5. **Generate draft**: Gemma 4 drafts a reply for each paragraph, citing library documents as [S1], [S2]…
   Takes roughly 10–60 seconds per paragraph, depending on the GPU.
6. **Review** (advocate): edit each reply, set the stance, give a score
   (*Usable as is / Usable with edits / Rewrite needed*), add comments, then **Save review**.
   Orange warnings show possible problems, e.g. a citation not found in the library.
7. **Approve reply**: possible only when every paragraph is scored. Then **Download Word**.
8. **Evaluation** page: overall scores. Use these numbers in the evaluation report.

## 5. Bulk loading the library

Put the files in a folder, and make a CSV (in Excel → *Save as CSV UTF-8*) like `sample_metadata.csv`:

```
file,title,doc_type,number,doc_date,authority,subject,status,language,department
rules\pension_rules.pdf,Jharkhand Pension Rules,Rule,,,Finance Department,Pension,In force,English,
circulars\promotion_45_2019.pdf,Promotion to Assistant Registrar,Circular,45/2019,2019-06-12,Cooperative Department,Promotion,In force,Hindi,Cooperative Department
```

Then in PowerShell, in the app folder:

```
.venv\Scripts\activate
python scripts\ingest_folder.py D:\LegalAI\data\raw D:\LegalAI\data\metadata.csv
```

`department` must match a department name exactly, or be blank for "all departments".

## 6. Settings

Settings are in `config.py`. Most can also be set in `run.bat` with `set NAME=value`.

| Setting | Default | Meaning |
| --- | --- | --- |
| `LLM_MODEL` | `gemma4:12b` | Gemma 4 model used for drafting |
| `EMBED_MODEL` | `bge-m3` | Multilingual search model |
| `NUM_CTX` | `16384` | Context size; lower it (8192) if the PC runs out of memory |
| `TOP_K` | `5` | Library extracts given to the model per paragraph |
| `OCR_MODE` | `tesseract` | `tesseract` / `auto` (Tesseract, else Gemma 4 vision) / `gemma` / `off` |
| `TESSERACT_CMD` | `C:\Program Files\Tesseract-OCR\tesseract.exe` | Tesseract location (other usual folders are found automatically) |
| `TESSERACT_LANG` | `eng+hin` | Keep English first: `hin+eng` drops the digit "1" in dates and numbers |
| `OCR_DPI` | `300` | Scan resolution used for OCR; 300 is best for small print |
| `OCR_WORKERS` | half the CPU cores (max 4) | Pages read at the same time |
| `DATA_DIR` | `.\data` | Database, uploads and exported files |

## 7. Scanned documents (Tesseract OCR)

- Any PDF page without selectable text is treated as scanned and read with Tesseract (English + Hindi).
  Typed pages in the same PDF are read directly, so mixed files are fine.
- Pages are read in parallel. As a rough guide, 3–8 seconds per page, so a 100-page scanned file takes
  about 5–15 minutes. Progress shows on the Library page ("OCR: 40/100 scanned pages read") or on the case page.
- **Always check the extracted petition text** on the case page before generating, especially
  dates, amounts and order numbers. Correct any mistakes and click *Save text*.
- For the best results, scan at 300 dpi, black-and-white or greyscale, with the page straight.
- For higher accuracy (slower), download the "best" language models once:
  `.venv\Scripts\python scripts\setup_ocr.py --best`
- The dashboard shows a warning if Tesseract or the Hindi language file is missing.

## 8. How it works

```
Petition → text (OCR if scanned) → split into numbered paragraphs
   → for each paragraph: hybrid search of the library (meaning + exact words),
     only "In force" documents of this department + common documents
   → Gemma 4 gets: instructions + top 5 extracts [S1..S5] + the paragraph → JSON reply
   → citation check: flags sources not provided and case citations not found in the library
   → advocate edits, scores, approves → Word file
```

| Folder / file | Purpose |
| --- | --- |
| `app/main.py` | Web pages and actions |
| `app/drafting.py` | Paragraph splitting, prompt, Gemma 4 call, citation check |
| `app/library.py` | Chunking, embeddings, hybrid search |
| `app/extract.py` | PDF / Word text extraction, finds scanned pages |
| `app/ocr.py` | Tesseract OCR (Hindi + English), parallel page reading |
| `tessdata/` | Tesseract English + Hindi language files |
| `scripts/setup_ocr.py` | Checks Tesseract; `--best` downloads more accurate language files |
| `app/export.py` | Word export |
| `app/db.py` | SQLite database (`data\legal_ai.db`) |
| `app/templates`, `app/static` | Screens and styling |

## 9. Backup and safety

- Back up the whole `data` folder regularly. It holds the database, uploads and exports.
- Use strong passwords. Deactivate users who leave.
- This is a **prototype for 1–5 users on one PC**. For department-wide use, move it to a
  government server (State Data Centre / NIC) with a GPU, HTTPS and PostgreSQL.
- AI drafts can be wrong. The app never files anything; an advocate must approve every reply.

## 10. Troubleshooting

| Problem | Fix |
| --- | --- |
| "Ollama is not running" | Start Ollama from the Start menu. |
| "Missing model" | `ollama pull gemma4:12b` and `ollama pull bge-m3` in PowerShell |
| Drafting is very slow | Run `ollama ps`. If it shows CPU instead of GPU, use a smaller model (`gemma4:e4b`) or lower `NUM_CTX`. |
| No paragraphs detected | Edit the petition text so each paragraph starts with `1.`, `2.`, … |
| "Tesseract is not installed" | `winget install -e --id UB-Mannheim.TesseractOCR`, then restart run.bat |
| "language data missing: hin" | Check the `tessdata` folder has `hin.traineddata`, or run `scripts\setup_ocr.py` |
| OCR mistakes in dates or numbers | Keep `TESSERACT_LANG=eng+hin`, scan at 300 dpi, try `setup_ocr.py --best` |
| Port 8000 busy | `set PORT=8080` in `run.bat` |
"# Legal-AI-Cooperative" 
