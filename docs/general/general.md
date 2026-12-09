# Documentation for general usage.

----
## Installation and Setup.
Biomarkit needs Python 3.12. The easiest way to install the package is using
[uv](https://docs.astral.sh/uv/getting-started/installation/):
```bash
uv pip install "biomarkit[all]"                          # Linux (CUDA torch from PyPI)
uv pip install "biomarkit[all]" --torch-backend=cu128    # Windows with an NVIDIA GPU
```
The `[all]` extra installs MinerU and PyTorch for PDF conversion and the IMRaD heading classifier. Leave it off for
a light install if you only download papers, convert Elsevier or BioC XML or standardise existing content lists. With pip on Windows, use
`--extra-index-url https://download.pytorch.org/whl/cu128` in place of `--torch-backend`. See the
[README](../../README.md#installation) for the full table of install options.
### Workspace directory and secrets.env.
By default, biomarkit creates a `corpora/` folder in your **current working directory** and looks for `secrets.env`
there too. To use a different location, set the `BIOMARKIT_DIR` environment variable before running your script:

```bash
# Linux/macOS
export BIOMARKIT_DIR=/path/to/my/workspace

# Windows (PowerShell)
$env:BIOMARKIT_DIR = "C:\path\to\my\workspace"
```

Copy the template [secrets.env.example](/secrets.env.example) file to your workspace directory, rename it to
`secrets.env`, and fill in your API keys. This file stores API keys for downloading papers from specific publishers,
as well as other settings including your email address (required by some APIs such as
[Unpaywall](https://unpaywall.org/)).

## Generating a new corpus for download.
Biomarkit takes a [SCOPUS](https://www.scopus.com/pages/home#basic) search export in .CSV format as an input. If you are
unfamiliar with the process of generating this file, follow the instructions below:

1) Write your SCOPUS query - tips available [here](https://www.scopus.com/standard/help.uri?topic=11365&anchor=tips).
2) Run your search [here]([https://www.scopus.com/search/form.uri?display=advanced]). Using the advanced search tool.
3) On the result page, add any additional filters you wish to apply using the right-hand column, then click this box to 
select all results:
![1.png](../statics/1.png)
4) Next to the select-all button, click "Export", then select "CSV", then tick the boxes as shown below:
![2.png](../statics/2.png)
5) Wait for your export to complete (may take some time for large queries).
6) In Python, run the function below to generate a new `biomarkit` corpus: 

```python
import biomarkit
biomarkit.load_corpus("my_new_corpus", scopus_file="/path/to/my/scopus_export.csv")
```

If the corpus doesn't exist yet, `load_corpus()` asks whether to build it:
```
Corpus not found at /path/to/corpora/my_new_corpus. Build a new corpus there? [y/N]
```
Answering `y` generates the folder structure below and copies your Scopus export into it as `scopus.csv`. A corpus can
be given by name, in which case it is built inside the `corpora/` folder of your workspace directory, or as a full
folder path (e.g. `load_corpus("/data/corpora/my_new_corpus", ...)`).

```
./corpora/
└── <my_new_corpus>/
    ├── scopus.csv       # Scopus query export (input — copied in from scopus_file)
    ├── manuscripts/     # Downloaded full-text PDFs/XMLs  output of `download_corpus()`
    ├── intermediates/   # Intermediate MinerU output files and JSON structures - output of `transform_text()`
    ├── results/         # Final Markdown files - output of `standardise_text()`
    ├── reports/         # All HTML output reports.
    ├── logs/            # Run logs
    └── sqlite.db        # SQLite cache for this corpus
```

### Starting from a list of DOIs instead.
If you don't have a Scopus export, build an empty corpus and download from a DOI list. `download_dois()` takes a text
file (one DOI per line; blank lines and `#` comments are skipped; `https://doi.org/` and `doi:` prefixes are stripped)
or a Python list, and fetches title, year, publisher and abstract from [Crossref](https://api.crossref.org):

```python
import biomarkit
biomarkit.load_corpus("my_doi_corpus", build=True)
publications = biomarkit.download_dois("dois.txt", check_opensource=True, generate_report=True)
```

DOIs Crossref can't resolve (e.g. arXiv or DataCite DOIs) are logged and skipped. It takes the same
`check_opensource`, `generate_report` and `infer_publisher_from_doi` parameters as `download_corpus()`. A DOI corpus
has no `scopus.csv`, so `load_corpus()` returns an empty list for it: re-run `download_dois()` with the same list to
get the publications back (downloaded papers are loaded from the cache, not downloaded again).

### Running in batch jobs.
The build prompt only appears when Python is running interactively (a terminal or a Jupyter notebook). In
non-interactive runs, such as HPC batch jobs, cron or piped scripts, a missing corpus raises an error instead. Pass
`build=True` to build without asking, or `build=False` to never build:

```python
biomarkit.load_corpus("my_new_corpus", scopus_file="/path/to/scopus_export.csv", build=True)
```

### Selecting and switching between corpora.
`load_corpus()` also sets the "active" corpus for the rest of the Python session. `download_corpus()`,
`transform_text()` and `standardise_text()` all read from and write to the active corpus, so every script should start
with a call to `load_corpus()`. Calling a pipeline function before then raises an error. To switch to another corpus,
call `load_corpus()` again with a different name or path:

```python
import biomarkit
biomarkit.load_corpus("corpus_a")
biomarkit.download_corpus()

biomarkit.load_corpus("corpus_b")   # everything from here on uses corpus_b
biomarkit.download_corpus()
```

`load_corpus()` also returns a `Publication` object for each manuscript that has already been downloaded (see
[below](#loading-a-previously-downloaded-corpus-with-load_corpus)).

## Attempt download of all full-texts for your corpus.
Once your corpus is set up, download is handled automatically, and once a manuscript is downloaded successfully, it is 
saved in the corpus cache file (sqlite.db) to ensure that download is not repeated if the download_corpus() function is 
called again or restarted.

To begin downloading full-text files for a corpus, run the following command: 
```python
import biomarkit
biomarkit.load_corpus("my_new_corpus")
publications = biomarkit.download_corpus(check_opensource=True, generate_report=True)
```

### Parameters for download_corpus().
Setting `check_opensource=False` will skip checking open-source download availability for each publication using websites 
such as BioRxiv and Unpaywall and attempt to download the full-text directly from publisher-specific routes. This can
save alot of time but is likley to reduce the total number of successful downloads.

Setting `infer_publisher_from_doi=False` turns off publisher inference from DOI prefixes. By default, papers whose
Scopus export has no publisher, or a publisher name biomarkit doesn't recognise, get a publisher guessed from the
first part of their DOI (e.g. `10.1016/...` is Elsevier and `10.1007/...` is Springer), so they can still be
downloaded through that publisher's API. A recognised publisher from Scopus is never overridden. Papers whose
publisher can't be determined are still attempted through the open-access routes. Only rows missing a DOI, title or
year are skipped.

Setting `generate_report=True` will generate a HTML report that plots various metrics associated with the
success/failure rates of the function. This includes information such as the total percentage of successful downloads.
All reports for a corpus are saved inside the corpus `/reports` folder.

### Publication Python objects returned by download_corpus().
The `download_corpus()` function will return a list of publication objects along with the filepath for the full-text
manuscript (if applicable). By default, these PDF/XML files are stored inside the corpus `/manuscripts` folder. To map
each folder to the associated DOI, you can query the sqlite.db cache, or use the Python `Publication` objects returned 
by the function. For example:

```python
import biomarkit
biomarkit.load_corpus("my_new_corpus")
publications = biomarkit.download_corpus()

# Get the abstract, title and DOI for each publication.
for publication in publications:
    print(publication.abstract)
    print(publication.title)
    print(publication.doi)

# Get the full-text filepath for each publication.
for publication in publications:
    print(publication.publication_filepath)
```

### Loading a previously downloaded corpus with load_corpus().
If you have already run `download_corpus()` and want to get the `Publication` objects back without starting another
download run, use the list returned by `load_corpus()`. It reads the corpus cache (sqlite.db) and returns one
`Publication` object for each successfully downloaded manuscript. Metadata comes from `scopus.csv`, and the
`publication_filepath`, `content_json_filepath` and `final_md_filepath` fields are filled in wherever those files
already exist. No downloading or conversion is performed.

```python
import biomarkit
publications = biomarkit.load_corpus("my_new_corpus")
publications = biomarkit.transform_text(publications, mineru_tier="standard")
```

Unlike `download_corpus()`, publications that have not been downloaded are not included in the returned list. For a
newly built corpus the list is empty.

### A Suggestion for maximising download performance.
For downloading full-text manuscripts, we recommend running the software from an institutional IP (if applicable). This 
often leads to a higher number of successful paper downloads, as institutional IPs are more likely to be able to have
access to full-texts of some manuscripts (particularly when downloading directly from publishers).

## Generate JSON document structures for a corpus.
Once you have downloaded your full-text manuscripts, you can begin document conversion by generating a JSON document
structure file for each manuscript. PDF files are converted with [MinerU](https://github.com/opendatalab/mineru) 4
(layout analysis, OCR, formula and table recognition), which needs the `all` extra. Elsevier and PMC BioC XML files
are parsed by built-in parsers and need no extra or GPU. To generate the JSON document structure files for all
publications in the active corpus, run the following code:

```python
import biomarkit

if __name__ == "__main__":
    biomarkit.load_corpus("my_new_corpus")
    publications = biomarkit.download_corpus()
    publications = biomarkit.transform_text(publications, mineru_tier="standard", generate_report=True)
```

XMLs are parsed in parallel worker processes (`xml_workers`, default: all CPU cores but one; `1` parses
sequentially). On Windows and macOS these workers re-import your script, so call `transform_text()` under
`if __name__ == "__main__":` as above. `mineru_batch_size` sets how many PDFs each MinerU worker process converts
(default: all of them in one process); each finished batch is cached before the next starts.

This begins the process of generating the intermediate JSON structure files. Depending on the size of your corpus, 
this may take a long time. All outputs from this function are stored in the `/intermediates` folder. This includes all
JSON structure files, as well as other useful MinerU output files, such as raw Markdown text, extracted figures, and
MinerU's intermediate JSON, which are useful for developers. By default these are deleted as each PDF is converted,
keeping only the JSON structure file and the `images/` folder it links to. Pass `cleanup_intermediates=False` to keep
everything.

### Choosing a MinerU tier.
The `mineru_tier` parameter trades speed for quality:

* `"basic"` - small models only (layout, OCR, formulas, tables). The fastest option, and practical without a GPU.
* `"standard"` (default) - adds the MinerU vision-language model (VLM) for complex layouts. Best run on a GPU.
* `"advanced"` - spends more VLM compute on difficult documents. Slowest.

MinerU picks the device and the VLM engine itself. See [GPU integration](general.md#gpu-integration) for details.

The first run downloads MinerU's models into `~/.mineru/models`. To download them ahead of time (e.g. before running
on a machine without internet access), run `mineru-kit models download --tier standard`.

Caching via the `sqlite.db` file is also enabled for this function, meaning that heavy computation does not need to be
repeated if the pipeline is restarted and manuscript JSON structures have already been generated.

The `generate_report=True` parameter will generate a HTML report that records various metrics associated with the 
success/failure rates of the function.

## Generate the final Markdown files for a corpus.
Once you have generated JSON document structure files for all manuscripts in your corpus, you can generate the final
structured markdown files with:

```python
import biomarkit
biomarkit.load_corpus("my_new_corpus")
publications = biomarkit.download_corpus()
publications = biomarkit.transform_text(publications, mineru_tier="standard", generate_report=True)
publications = biomarkit.standardise_text(publications, 
                                          keep_figures=False, 
                                          keep_tables=True, 
                                          keep_references=False, 
                                          keep_display_latex=False, 
                                          normalise_imrad=True)
```

Running the `standardise_text()` function will generate structured Markdown files for each manuscript. These outputs can
be customised to your needs using the set parameters:

* `keep_figures` - If True, figure lines will be included within the final Markdown file. If false, figure lines will
be removed and replaced with a <figure_removed> tag.
* `keep_tables` - If True, tables will be rendered within the final Markdown file. If false, table blocks will be
removed and replaced with a <table_removed> tag.
* `keep_display_latex` - If True, display (standalone) equations will be rendered within the final Markdown file. If
False (default), each is replaced with a <latex_removed> tag.
* `keep_inline_latex` - If True (default), inline LaTeX within sentences, headings, lists and algorithms is kept. If
False, each inline equation is replaced with a <latex_removed> tag. Inline LaTeX often carries units, symbols or
statistics, so it is kept by default.
* `keep_references` - If True, references will be rendered within the final Markdown file. If False (default), each
reference list is replaced with a <references_removed> tag. The "References" heading and all other text are kept.
* `keep_page_furniture` - If True, page headers, footers, page numbers, page footnotes, margin text and tables of contents
are rendered as plain text (for PMC BioC XML: footnotes and published peer-review history). If False (default), they
are removed.
* `max_workers` - Number of publications standardised concurrently (default 4; `1` for sequential).

### Removing paper boilerplate with `normalise_imrad` flag.
`normalise_imrad` - If set to True (default False), every heading is labelled as the start of the Introduction, Methods,
Results or Discussion, as a heading to flatten into body text (subsections, Conclusions, figure titles, run-in
headings), or as front/back matter to cut together with its content (title, abstract, acknowledgements, funding,
declarations, references). Section-start headings are renamed to `# Introduction`, `# Methods`, `# Results` and
`# Discussion`, and everything before the Introduction is removed. Headings are labelled by regex first and by the
heading classifier otherwise (see [here](general.md#imrad-heading-classifier)). This is best effort: a section that
cannot be found is logged and left with its original heading.

## GPU integration.
We strongly recommend running biomarkit on a computer with access to a GPU. GPU integration allows the MinerU OCR tool 
to perform both faster and more accurate OCR on PDF documents with [MinerU](https://opendatalab.github.io/MinerU/).
For more information see [here](https://github.com/opendatalab/mineru#local-deployment).

To allow Python access to an onboard NVIDIA GPU, ensure that a CUDA-capable version of PyTorch is installed within your
Python environment. The install commands [above](#installation-and-setup) do this. To swap a CPU-only build in an
existing environment for the CUDA one:
```bash
pip install --force-reinstall torch==2.9.1 torchvision==0.24.1 --index-url https://download.pytorch.org/whl/cu128
```

To check torch and Python are are able to recognise and access an NVIDIA GPU:
```python
import torch
available = torch.cuda.is_available()
if available:
    print(f"GPU recognised: {torch.cuda.get_device_name(0)} ({torch.cuda.device_count()} device(s))")
```

MinerU uses the GPU automatically when one is available, both for its small models and for the VLM in the
`"standard"` and `"advanced"` tiers. By default the VLM runs with llama.cpp, which needs no extra setup. Without a GPU,
use `mineru_tier="basic"`; the VLM tiers still work on CPU but are very slow.

MinerU's own settings (model folder, model source, VLM engine) live in `~/.mineru/config.yaml`. See the
[MinerU documentation](https://opendatalab.github.io/MinerU/) for the available options.

### Using a remote VLM server.
To offload the VLM to another machine, run an OpenAI-compatible server (e.g. vLLM) serving
`opendatalab/MinerU2.5-Pro-2605-1.2B`, then set `MINERU_VLM_SERVER_URL` (and `MINERU_VLM_API_KEY` if the server needs
one) in `secrets.env`. The `"standard"` and `"advanced"` tiers then send VLM requests to that server; the small models
still run locally.

## IMRaD heading classifier.
Headings the regexes cannot place are labelled by a fine-tuned [Laya](https://huggingface.co/convaiinnovations/laya)
classifier, [jackomak/biomarkit-imrad-laya](https://huggingface.co/jackomak/biomarkit-imrad-laya). Install it with
the `all` extra (`pip install "biomarkit[all]"`). The weights (~0.8 GB) are downloaded from the Hugging Face Hub
the first time `standardise_text()` runs and are then read from the Hugging Face cache, so later runs work offline.
It runs on a GPU when one is available and otherwise on CPU (about 0.5 s per heading).

Without the extra, or if the model cannot be downloaded, `normalise_imrad` falls back to the regexes and logs a
warning. To use another checkpoint, set `IMRAD_MODEL` (Hugging Face repo or local folder) and `IMRAD_MODEL_REVISION`
in `secrets.env`.

**Note**: `download_corpus()` and `transform_text()` do not use the classifier.



