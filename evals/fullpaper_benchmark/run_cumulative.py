"""
Render the full-paper benchmark with standardise_text()'s options switched off one after another (Supplementary
Table 20): from everything kept, through the defaults, to inline LaTeX off and IMRaD normalisation on.

    uv run python evals/fullpaper_benchmark/run_cumulative.py   # biomarkit environment (imrad extra); after run_flags.py

Reuses run_flags.py's cached conversions and writes ../parser_benchmark/preds/flags/<pdf|bioc>/cum_<n>_<step>/<id>.md.
"""
import pandas as pd

import biomarkit as bmk
from biomarkit.config import get_corpus
from biomarkit.standardisation.text_cleaning.cleaner import Cleaner
from biomarkit.text_transformation.converters.bioc2json import BioCXmlTransformer
from biomarkit.text_transformation.converters.mineru_pdf_to_md import MinerUPdfTransformer
from run_flags import OUT, ROOT, publication

ALL_KEPT = {"keep_figures": True, "keep_tables": True, "keep_references": True, "keep_page_furniture": True,
            "keep_display_latex": True, "keep_inline_latex": True, "normalise_imrad": False}
# Each step changes one more option; after step 5 the options equal standardise_text()'s defaults.
STEPS = [("all_kept", {}), ("references", {"keep_references": False}), ("figures", {"keep_figures": False}),
         ("tables", {"keep_tables": False}), ("boilerplate", {"keep_page_furniture": False}),
         ("display_latex", {"keep_display_latex": False}), ("inline_latex", {"keep_inline_latex": False}),
         ("imrad", {"normalise_imrad": True})]

if __name__ == "__main__":
    bmk.load_corpus(ROOT / "corpus")
    manifest = pd.read_csv(ROOT / "manifest.csv", dtype=str).fillna("")
    routes = {"pdf": {}, "bioc": {}}
    for r in manifest[manifest.selected == "yes"].itertuples():
        pdf = ROOT / "pdfs" / ("manual" if r.pdf_source == "manual" else "") / f"{r.id}.pdf"
        routes["pdf"][r.id] = publication(r, pdf)
        routes["bioc"][r.id] = publication(r, get_corpus().download_dir / f"bioc_{r.id}.xml")
    MinerUPdfTransformer(publication_list=list(routes["pdf"].values()), mineru_tier="standard").transform_all()
    BioCXmlTransformer(publication_list=list(routes["bioc"].values())).transform_all()

    flags = dict(ALL_KEPT)
    for n, (step, change) in enumerate(STEPS):
        flags.update(change)
        cleaner = Cleaner([], dict(flags), cache=None)
        for route, pubs in routes.items():
            out = OUT / route / f"cum_{n}_{step}"
            out.mkdir(parents=True, exist_ok=True)
            for i, p in pubs.items():
                if p.content_json_filepath:
                    (out / f"{i}.md").write_text(cleaner.clean_from_json(p), encoding="utf-8")
        print(f"step {n} {step}: {flags}")
