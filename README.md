# IC-Challenger Quick Review: a local Pre-DD challenge assistant for investors

English | [中文](README.zh-CN.md)

Holding a counterparty's IM, business plan or summary financials, and need to decide whether the deal is worth pursuing before the first meeting? This folder runs an evidence-based quick review of the materials inside an agent app on your own computer.

**It does not replace formal due diligence, nor legal, tax or accounting advice.** It helps you surface the questions that matter most before you invest more time.

> The workflow and all deliverables are in Simplified Chinese. It is built for investors in mainland China (corporate strategic investors, RMB PE/VC funds).

## Why this tool

The author is an investment director at a Fortune Global 500 company with 20 years of hands-on M&A experience, and previously served as an M&A advisor at PwC Financial Advisory.

Two things hurt most before a first meeting: a flaw you failed to spot, and a badly put question that damages trust. The six challenge dimensions, the data reliability grading and the discussion phrasing in this tool come from the questions investment committees kept asking over those years.

## What it does

- Searches the web for external evidence behind every challenge.
- Numbers are computed by scripts, never by the model's mental arithmetic. Every number marked as calculated comes with a receipt from the current run.
- Challenges the materials point by point across six dimensions: business model, investment thesis, financial red flags, valuation sanity, team and execution, external environment and compliance red flags.
- Checks what the materials say about the company and its team against public business registration records, social-insurance headcounts, tender award notices, official certification lists and the other companies held by the controlling shareholder, and flags where they don't match.
- Argues against its own findings first, then an "investment director" step makes the final call, so you don't get a one-sided view.

Each run delivers three documents, each as Markdown plus PDF:

| File | Format |
|---|---|
| Quick review | Markdown + PDF |
| Issue list (external evidence index and calculation details appended) | Markdown + PDF |
| First-meeting discussion guide | Markdown + PDF |

## How to use it

1. Download the latest zip from this repository's Releases page and unzip it (or use Code → Download ZIP).
2. Open the folder in an agent app that reads `AGENTS.md` and can run Python on your computer.
3. Configure a model (see "Model setup" below).
4. Put the materials in `inputs/`, or drag them into the chat.
5. Tell the agent, for example: 「帮我快评 `<file name>`，输出到 `<folder>`。」 ("Quick-review `<file name>` and write the output to `<folder>`.")

If you don't name an output location, results go to `outputs/<report name>-<date>/`; you can name any folder in the chat instead. During the run the agent asks you to confirm the output folder and tells you that searches use the target company's name and the names of founders and other key people by default, to check whether the company and team information is genuine. If confidentiality requires it, say which of the two not to use; that one is then searched anonymously, using only the industry and public comparable companies.

When the review finishes, the agent relays the tool's completion message: temporary files have been cleaned up and every output is in the folder you chose.

## Model setup

The tool ships without a model; the agent app calls the model you configure.

Configure the model in your agent app. Most apps accept an OpenAI-compatible API with three fields: the Base URL from your provider, the API key and the model name. Which model to pick and what it costs depend on your provider.

**Small local models have limited capability and cannot get the most out of this tool; use a mainstream open-source large model.** When the materials are PDFs or slides saved as images, the model must be able to read images.

## Commands

You don't need to type these commands; the agent calls them following `AGENTS.md`. To check something yourself, run `python tools/ic.py <command>` in this folder. If `python` is unavailable, try `python3` or `py -3`.

| Command | What it does | When the agent calls it |
|---|---|---|
| `selfcheck` | Checks the Python version and Edge location to see whether PDFs can be produced | At the start of every run |
| `run init` | Creates the output folder and the temporary run folder, and reserves the six deliverable file names | After you confirm the output folder |
| `run stage-done` | Registers a finished stage and fingerprints its file | Right after each stage file is written (reliability grading, the six dimensions, self-rebuttal) |
| `run status` | Shows which stages can be skipped | When resuming an interrupted run |
| `calc <calc name>` | Deterministic calculation; prints a receipt and a ready-to-paste citation | Whenever a growth rate, ratio, multiple or other derived number is needed |
| `calc list` | Lists every available calculation | When unsure whether a calculation exists |
| `extract` | Converts PDF, DOCX, PPTX and TXT to text (including chart values and speaker notes from slides); pages whose content is an image are exported as images for the agent to transcribe | When reading your report (every run; the agent never needs to install a parser) |
| `extract --verify` | Checks every number in the agent's image-page transcript against Windows' built-in text recognition | After image pages are transcribed |
| `render` | Converts the quick review, issue list and discussion guide to PDF | After all three Markdown files are written |
| `run finalize` | Verifies the deliverables are complete and every calculation citation has a receipt, then appends the calculation details, regenerates the issue-list PDF, cleans up and prints the completion message | Last step |
| `run sweep` | Removes leftover temporary run folders | After `run finalize` reports a cleanup failure, or when you ask |

## Where your data goes

- **Model provider**: the materials are sent to the model provider configured in your agent app.
- **Search service**: search queries are sent to the agent app's search service. Non-public numbers and internal project code names from the report never go into a query; company names (the target, customers, suppliers, competitors) are searched for public information online to check whether the claims in the materials are true. Key people's names are also searched by default; you can ask the agent not to use the target's name or key people's names.
- **This tool**: makes no network connections of its own and cleans up only the temporary files it creates.
- **Outside this tool's cleanup**: the agent app's saved conversations and caches. If you are bound by confidentiality, first confirm that your model provider and search service are acceptable.

## Calculation definitions

Every calculation is defined in `prompts/calc-spec.md` for you to check. These definitions are a first version, pending review.

## Requirements

- Native Windows with Python 3.10 or later, either bundled with the agent app or already installed.
- PDFs are produced with the built-in Edge browser. Without Edge it falls back to HTML, and the agent tells you.
- Nothing else to install.

## FAQ

**The agent says the calculation tool cannot run.** No quick review is produced this time, and it will not fall back to mental arithmetic. The agent first looks for an installed Python in the usual places and says this only when it finds none. Install Python for Windows from python.org (tick "Add python.exe to PATH" if the installer offers it), restart the agent app, and try again.

**The PDF became HTML.** Edge is unavailable or printing failed. The HTML opens in any browser with the same content.

**The materials are PDFs or slides saved as images.** The agent transcribes them page by page from the images, then checks the numbers against Windows' built-in text recognition; numbers that don't match are looked at again, and those still unconfirmed go into the "unverified" notes. Some office-scanner encodings cannot be read; the agent tells you which pages. On English Windows without Chinese text recognition, numbers cannot be checked automatically: add Chinese under Settings → Time & language → Language.

**A report with the same name already exists.** The agent lists the conflicting files. Choose another folder, or agree to a run-number suffix on the file names.

**The run was interrupted.** When you start again, the agent finds the unfinished run and asks whether to resume or start over.

## Scope

Quick review only. No full due-diligence process, valuation models, document request lists, or legal and tax opinions.

Please raise questions and suggestions in this repository's Issues.
