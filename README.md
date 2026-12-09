# Biomarkit

A Python package for automated publisher-agnostic corpus download and structured Markdown file conversion 
for full-text scientific publications.

> [!NOTE]
> **New in 1.2**
> - **Light install:** `pip install biomarkit` no longer pulls in PyTorch or MinerU. Install `biomarkit[all]` for PDF
>   conversion and the IMRaD heading classifier.
> - **Start from a DOI list:** `download_dois("dois.txt")` downloads papers without a Scopus export, with metadata from Crossref.
> - **PMC BioC XML:** open-access papers in PubMed Central are downloaded as BioC XML and converted directly, with no MinerU or GPU needed.
> - **Fine-tuned IMRaD heading classifier** replaces the Ollama LLM for `normalise_imrad` (now off by default); no LLM server needed.
> - **More control over the Markdown:** `keep_page_furniture`, and separate `keep_inline_latex` / `keep_display_latex`.
>   `keep_references=False` now removes only the reference list, never text after it.
> - **Command line:** `biomarkit <corpus> [options]` runs the whole pipeline; XML parsing and standardisation run in parallel.
>
> Upgrading from 1.1 or 1.0? Both include breaking changes. See the [migration guide](https://github.com/AppliedBioinformatics/biomarkit/blob/main/MIGRATE.md).

---

## Overview
![Biomarkit pipeline: download, conversion to JSON and standardisation to Markdown](https://raw.githubusercontent.com/AppliedBioinformatics/biomarkit/main/docs/statics/pipeline_overview.png)

### Full-text manuscript download from major publishers with `download_corpus()` or `download_dois()`.
Attempt download of full-text PDFs and XML files for all publications listed in a Scopus query CSV file
(`download_corpus()`), or for a plain list of DOIs with metadata fetched from Crossref (`download_dois()`).
Download is attempted first via open-access routes (PMC BioC XML, arXiv, bioRxiv, ChemRxiv and Unpaywall). On
failure, download is attempted using publisher APIs: Elsevier, Wiley, Springer (incl. Nature and BMC), MDPI,
Frontiers, Taylor & Francis, Copernicus and the American Phytopathological Society.

**API keys are required for publishers that do not support fully automated text-mining**

### Derive JSON manuscript structures from PDF and XML files with `transform_text()`.
Converts downloaded PDFs and XML files into a single, structured JSON format. Elsevier and PMC BioC XMLs are parsed
directly, and PDFs are converted locally with [MinerU](https://github.com/opendatalab/mineru) 4. Choose a MinerU
quality tier with `mineru_tier`: `"basic"` (small models only, fine on CPU), `"standard"` (default; adds the MinerU
vision-language model for complex layouts, best on a GPU) or `"advanced"` (more VLM compute for hard documents).
Extracted figures are kept next to each JSON file; pass `cleanup_intermediates=False` to keep all other MinerU output
as well.


### Convert all manuscripts to a customisable Markdown format with `standardise_text()`.
Converts JSON-structured text into a standardised Markdown format. A single Markdown file is generated for each
document. Supports parameters for toggling inclusion of manuscript sections: figures, tables, references, inline
LaTeX (`keep_inline_latex`, kept by default), display equations (`keep_display_latex`), and page furniture (`keep_page_furniture`: page headers, footers, page numbers, page footnotes, margin
text, plus footnotes and peer-review history in PMC BioC XML; removed by default).

The "normalise_imrad" parameter (off by default) attempts to rename each output Markdown file's sections to "Introduction",
"Methods", "Results" and "Discussion". This is best effort: a section that can't be identified is left as-is.

---

## Example:
### Complete a full download and generate markdown files for each DOI in a given Scopus query:

```python
import biomarkit

# Select the corpus for this session (asks to build it from the Scopus export if it doesn't exist yet):
biomarkit.load_corpus("my_corpus", scopus_file="path/to/scopus.csv")

# Attempt download for all DOIs:
publications = biomarkit.download_corpus(check_opensource=True, generate_report=True)

# Run MinerU and the XML parser to generate JSON document structures:
publications = biomarkit.transform_text(publications, mineru_tier="standard")

# Build final markdown files:
biomarkit.standardise_text(publications, keep_figures=False, keep_tables=True, keep_display_latex=True, normalise_imrad=True)
```

### Publications as Python objects:
`Publication` Python objects are returned at each step and are useful for integrating the package within larger 
Python workflows. For example, storing each publication as a Python object makes it easy to query metadata and filepaths:

```python
import biomarkit

biomarkit.load_corpus("my_corpus")
publications = biomarkit.download_corpus(check_opensource=True)

# Query metadata for all DOIs in the active corpus: 
for pub in publications:
    print(pub.doi,
          pub.title,
          pub.abstract,
          pub.publisher,
          pub.document_type,
          pub.publication_filepath,
          pub.final_md_filepath
          )
```

`load_corpus()` itself returns the `Publication` objects for every manuscript already downloaded, so you can get them
back without triggering a new download run.

### Starting from a DOI list instead of a Scopus export:

```python
import biomarkit

biomarkit.load_corpus("my_doi_corpus", build=True)
publications = biomarkit.download_dois("dois.txt")  # one DOI per line, or a Python list of DOIs
```

Title, year, publisher and abstract come from Crossref; DOIs Crossref can't resolve (e.g. arXiv/DataCite DOIs) are
logged and skipped. A DOI corpus has no `scopus.csv`, so re-run `download_dois()` with the same list (it resumes from
the cache) rather than relying on `load_corpus()`'s return value.

---
## Configuration

### Workspace directory

By default, biomarkit creates a `corpora/` folder in your **current working directory**. To use a different location, set the `BIOMARKIT_DIR` environment variable before running:

```bash
# Linux/macOS
export BIOMARKIT_DIR=/path/to/my/workspace

# Windows (PowerShell)
$env:BIOMARKIT_DIR = "C:\path\to\my\workspace"
```

Biomarkit also looks for `secrets.env` inside this directory.

### API keys and settings

All user-facing settings live in `secrets.env` (copy from [`secrets.env.example`](secrets.env.example) and place it in your workspace directory):

| Setting | Description |
|---|---|
| `USER_EMAIL` | Your email address (required by some publisher APIs) |
| `WILEY_TDM_TOKEN` | Wiley TDM API token (optional) |
| `ELSEVIER_API_KEY` | Elsevier API key (optional) |
| `IMRAD_MODEL`, `IMRAD_MODEL_REVISION` | Hugging Face repo and commit of the IMRaD heading classifier (defaults to the published biomarkit model) |
| `MINERU_VLM_SERVER_URL` | Optional remote server for MinerU's VLM (e.g. vLLM serving `opendatalab/MinerU2.5-Pro-2605-1.2B`); leave blank to run the VLM locally |
| `MINERU_VLM_API_KEY` | API key for that server, if it requires one |

### The corpus folder structure

All inputs and outputs for a Scopus query live in one corpus folder: `corpora/<corpus_name>/` inside your workspace directory, or any folder path you pass to `load_corpus()`. The active corpus is selected in your script by calling `biomarkit.load_corpus(...)`. Each corpus folder has the following structure:

```
corpora/
└── <corpus_name>/
    ├── scopus.csv       # Scopus query export (input; absent for a DOI-list corpus)
    ├── manuscripts/     # Downloaded full-text PDFs/XMLs — output of `download_corpus()`
    ├── intermediates/   # MinerU output files and JSON structures — output of `transform_text()`
    ├── results/         # Final standardised Markdown files — output of `standardise_text()`
    ├── reports/         # All HTML output reports
    ├── logs/            # Run logs
    └── sqlite.db        # SQLite cache for this corpus
```
Everything is created automatically. Create a new corpus with `load_corpus("my_corpus", scopus_file="path/to/scopus.csv")`; it asks for confirmation before building, or pass `build=True` to skip the prompt (e.g. in batch jobs).

---

## Dependencies
- Python 3.12 (3.13 is not supported yet).
- Optional: A CUDA-capable GPU (big speedup for PDF conversion via MinerU) + `torch` 2.9.1 (CUDA 12.8)
Core dependencies: `pandas`, `pydantic`, `requests`, `playwright`, `plotly`, `wiley-tdm`

Optional `all` extra: `mineru[torch]` (4.x), `laya`, `torch`, `torchvision`. It adds:
- PDF conversion in `transform_text()`. Downloading, Elsevier/BioC XML conversion and standardisation work without it.
- A fine-tuned heading classifier ([jackomak/biomarkit-imrad-laya](https://huggingface.co/jackomak/biomarkit-imrad-laya),
~0.8 GB, downloaded from the Hugging Face Hub on first use) for headings the section regexes cannot place in
`standardise_text(normalise_imrad=True)`. Runs on CPU (about 0.5 s per heading) or GPU. Without it,
`normalise_imrad` uses the regexes only and leaves other headings as they are.

MinerU downloads its models (~2–3 GB, into `~/.mineru/models`) automatically the first time `transform_text()` runs.
To download them ahead of time, run `mineru-kit models download --tier standard`.

## Installation
Install into a Python 3.12 environment. Pick the extras you need:

| Install | Includes | Use for |
|---|---|---|
| `biomarkit` | Core only, no PyTorch | Downloading, Elsevier/BioC XML conversion, standardisation (regex-only `normalise_imrad`) |
| `biomarkit[all]` | MinerU 4, `laya`, `torch`, `torchvision` | The full pipeline: PDF conversion and the IMRaD heading classifier |

With [uv](https://github.com/astral-sh/uv) (recommended):

```bash
uv pip install "biomarkit[all]"
```

Or with pip:
```bash
pip install "biomarkit[all]"
```

**GPU (CUDA 12.8) builds of PyTorch.** On Linux the default PyPI `torch` wheel already includes CUDA. On Windows,
PyPI only has CPU wheels, so point the installer at the PyTorch index:

```bash
uv pip install "biomarkit[all]" --torch-backend=cu128
pip install "biomarkit[all]" --extra-index-url https://download.pytorch.org/whl/cu128
```

**From a source checkout**, `uv sync --extra all --extra dev` installs everything plus the test tools, and picks the
CUDA build on Windows automatically (configured in `pyproject.toml`).

### Command line
The whole pipeline can also be run from a terminal:

```bash
biomarkit my_corpus --scopus-file scopus.csv --build --report
biomarkit my_doi_corpus --dois-file dois.txt --build
```

Run `biomarkit --help` for all options (skip stages, MinerU tier, what to keep in the Markdown, worker counts).