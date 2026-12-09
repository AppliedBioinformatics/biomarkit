import logging
import os
import re
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Dict, List, Optional

from tqdm import tqdm

from biomarkit.text_download.basemodels.publication import Publication
from biomarkit.text_download.utils.generics import progress_split_bar
from biomarkit.standardisation.content_list.schema import (
    Document, TitleBlock, TitleContent, TextSpan, ParagraphBlock, ParagraphContent,
)
from biomarkit.standardisation.content_list.filters import (
    remove_boilerplate,
    remove_figures,
    remove_display_latex,
    remove_inline_latex,
    remove_references,
    remove_tables,
)
from biomarkit.standardisation.content_list.renderer import render
from biomarkit.standardisation.imrad.heading_classifier import HeadingClassifier, load_heading_classifier
from biomarkit.config import get_corpus
from biomarkit.text_download.database.database import update_final_md_filepath, _to_relative

# Strips leading section numbering (e.g. "1.", "II.", "§3") before matching heading text.
# Roman numeral chars (IVXivx) are only stripped when followed by a non-alpha character so
# that words like "Introduction" or "Results" are not accidentally truncated.
_SECTION_PREFIX_RE = re.compile(r'^(?:[\d\s.\-–—\xa7]+|[IVXivx]+(?=[^a-zA-Z]))*')
_INTRO_RE = re.compile(r'^(introduction|background)\b')
_METHODS_RE = re.compile(
    r'^(methods|materials\s+(?:and|&)\s+methods|methodology'
    r'|experimental(?:\s+section)?|patients\s+and\s+methods|study\s+design)\b'
)
_RESULTS_RE = re.compile(r'^(results|findings|outcomes)\b')
_RESULTS_AND_DISCUSSION_RE = re.compile(r'^results\s+(?:and|&)\s+discussion\b')
_DISCUSSION_RE = re.compile(
    r'^(discussion|conclusions?\s+and\s+discussion|discussion\s+and\s+conclusions?)\b'
)
_CONCLUSION_RE = re.compile(r'^(conclusions?|concluding\s+remarks)\b')
_ABSTRACT_RE = re.compile(r'^(abstract|summary)\b')
# Output names of the four section starts.
_SECTION_NAMES = {"introduction": "Introduction", "methods": "Methods", "results": "Results",
                  "discussion": "Discussion"}
# Back-matter headings that mark the end of the core text. Ethics statements are deliberately excluded because
# they are often a Methods subsection.
_END_RE = re.compile(
    r'^(references|bibliography|literature\s+cited|acknowledge?ments?|funding'
    r'|supplementary\s+(?:materials?|information|data)|data\s+availability'
    r'|conflicts?\s+of\s+interests?|declaration\s+of\s+competing\s+interests?|competing\s+interests?'
    r'|author\s+contributions?|abbreviations|appendix|appendices)\b'
)


class Cleaner:
    def __init__(
        self,
        publications: List[Publication],
        context: Dict,
        cache: Optional[Path] = None,
        max_workers: int = 4,
    ):
        self.publications = publications
        self.cache = cache
        self.max_workers = max_workers
        self._heading_model: Optional[HeadingClassifier] = None
        self._heading_model_loaded = False
        self.keep_figures = context["keep_figures"]
        self.keep_tables = context["keep_tables"]
        self.keep_inline_latex = context["keep_inline_latex"]
        self.keep_display_latex = context["keep_display_latex"]
        self.keep_references = context["keep_references"]
        self.keep_page_furniture = context["keep_page_furniture"]
        self.normalise_imrad = context["normalise_imrad"]

    def _truncate_core_text(self, blocks):
        pass

    @property
    def _classifier(self) -> Optional[HeadingClassifier]:
        """One heading model per Cleaner, loaded on first use; None means regex only."""
        if not self._heading_model_loaded:
            self._heading_model = load_heading_classifier()
            self._heading_model_loaded = True
        return self._heading_model

    # --- Shared heading helpers ---

    @staticmethod
    def _normalise_heading(block: TitleBlock) -> str:
        return _SECTION_PREFIX_RE.sub("", block.content.text.lower()).strip()

    @staticmethod
    def _rename_heading(block: TitleBlock, name: str) -> None:
        block.content.title_content = [TextSpan(type="text", content=name)]

    # --- Section detectors ---

    @staticmethod
    def _is_intro_heading(block: TitleBlock) -> bool:
        return bool(_INTRO_RE.match(Cleaner._normalise_heading(block)))

    @staticmethod
    def _is_methods_heading(block: TitleBlock) -> bool:
        return bool(_METHODS_RE.match(Cleaner._normalise_heading(block)))

    @staticmethod
    def _is_results_heading(block: TitleBlock) -> bool:
        return bool(_RESULTS_RE.match(Cleaner._normalise_heading(block)))

    @staticmethod
    def _is_results_and_discussion_heading(block: TitleBlock) -> bool:
        return bool(_RESULTS_AND_DISCUSSION_RE.match(Cleaner._normalise_heading(block)))

    @staticmethod
    def _is_discussion_heading(block: TitleBlock) -> bool:
        return bool(_DISCUSSION_RE.match(Cleaner._normalise_heading(block)))

    @staticmethod
    def _is_end_heading(block: TitleBlock) -> bool:
        return bool(_END_RE.match(Cleaner._normalise_heading(block)))

    @staticmethod
    def _structured_abstract_end(blocks) -> int:
        """Index of the Conclusions heading that closes a structured abstract, or -1 if there is none.

        Structured-abstract subheadings (Background, Methods, Results, Conclusions) match the section regexes, so
        headings up to the first Conclusions heading are skipped when an Introduction heading follows it.
        """
        headings = [(i, b) for i, b in enumerate(blocks) if isinstance(b, TitleBlock)]
        end = next((i for i, b in headings if _CONCLUSION_RE.match(Cleaner._normalise_heading(b))), None)
        if end is not None and any(i > end and Cleaner._is_intro_heading(b) for i, b in headings):
            return end
        return -1

    @staticmethod
    def _regex_label(block: TitleBlock) -> Optional[str]:
        """Label from the section regexes, or None if none match. A merged Results and Discussion heading is a
        results start; a Conclusions heading is flattened into the Discussion."""
        if Cleaner._is_end_heading(block):
            return "cut"
        for test, label in ((Cleaner._is_intro_heading, "introduction"), (Cleaner._is_methods_heading, "methods"),
                            (Cleaner._is_results_heading, "results"), (Cleaner._is_discussion_heading, "discussion")):
            if test(block):
                return label
        if _CONCLUSION_RE.match(Cleaner._normalise_heading(block)):
            return "flatten"
        return None

    # --- Block insertion helpers (introduction only — other sections never insert) ---

    @staticmethod
    def _make_introduction_heading(bbox) -> TitleBlock:
        return TitleBlock(
            type="title",
            content=TitleContent(
                title_content=[TextSpan(type="text", content="Introduction")],
                level=1,
            ),
            bbox=bbox,
        )

    @staticmethod
    def _insert_intro_heading(blocks, index: int) -> list:
        intro_block = blocks[index]
        if isinstance(intro_block, TitleBlock):
            Cleaner._rename_heading(intro_block, "Introduction")
            return blocks
        new_heading = Cleaner._make_introduction_heading(intro_block.bbox)
        return blocks[:index] + [new_heading] + blocks[index:]

    @staticmethod
    def _flatten_heading(block: TitleBlock) -> ParagraphBlock:
        return ParagraphBlock(type="paragraph", content=ParagraphContent(paragraph_content=block.content.title_content),
                              bbox=block.bbox)

    @staticmethod
    def _trim_to_core_text(blocks) -> list:
        intro_idx = next(
            (i for i, b in enumerate(blocks)
             if isinstance(b, TitleBlock) and b.content.text == "Introduction"),
            None,
        )
        return blocks[intro_idx:] if intro_idx is not None else blocks

    # --- IMRAD structure methods ---
    def _label_headings(self, blocks) -> dict[int, Optional[str]]:
        """Label every heading: the regexes first (skipping a structured abstract's subheadings), the heading model
        for the rest. None means unplaced (no model, or the model could not be loaded); the heading is kept."""
        abstract_end = self._structured_abstract_end(blocks)
        labels = {i: self._regex_label(b) if i > abstract_end else None
                  for i, b in enumerate(blocks) if isinstance(b, TitleBlock)}
        unplaced = [i for i, label in labels.items() if label is None]
        if unplaced and self._classifier is not None:
            labels.update(self._classifier.classify(blocks, unplaced))
        return labels

    @staticmethod
    def _leading_cut_headings(labels) -> list[int]:
        """The run of cut headings (title, abstract, keywords...) before the first heading that is not cut."""
        lead = []
        for i in sorted(labels):
            if labels[i] != "cut":
                break
            lead.append(i)
        return lead

    def _find_introduction_start(self, blocks, labels) -> Optional[int]:
        """Where to insert an Introduction heading when no heading starts it: the second paragraph after an Abstract
        heading that ends the front matter (its text runs straight into the introduction), or None when there is no
        such Abstract heading to anchor on."""
        lead = self._leading_cut_headings(labels)
        if not lead or not _ABSTRACT_RE.match(self._normalise_heading(blocks[lead[-1]])):
            return None
        stop = next((i for i in sorted(labels) if i > lead[-1]), len(blocks))
        paragraphs = [i for i in range(lead[-1] + 1, stop) if isinstance(blocks[i], ParagraphBlock)]
        return paragraphs[1] if len(paragraphs) > 1 else None

    def _build_imrad_structure(self, blocks) -> list:
        """Rename the first heading of each section to Introduction / Methods / Results / Discussion, flatten other
        headings into paragraphs, remove cut headings with their content (up to the next heading that is not cut),
        and trim everything before the Introduction."""
        labels = self._label_headings(blocks)
        seen = set()
        for i in sorted(labels):
            if labels[i] in _SECTION_NAMES:
                if labels[i] in seen:
                    labels[i] = "flatten"  # only the first heading starts a section
                seen.add(labels[i])
        if "introduction" not in seen:
            index = self._find_introduction_start(blocks, labels)
            if index is None:
                # Without an anchor, cutting the front matter would also cut the unheaded introduction (e.g. Nature
                # papers: title, then text). Drop those headings but keep their text.
                logging.warning("[Cleaner] build_imrad_structure: could not find the Introduction; front matter kept")
                for i in self._leading_cut_headings(labels):
                    labels[i] = "drop"
            else:
                blocks = self._insert_intro_heading(blocks, index)
                labels = {(i + 1 if i >= index else i): label for i, label in labels.items()}
                labels[index] = "introduction"
        for section in ("methods", "results"):
            if section not in seen:
                logging.warning("[Cleaner] build_imrad_structure: could not find the %s heading", section)

        out, cutting = [], False
        for i, block in enumerate(blocks):
            if isinstance(block, TitleBlock):
                label = labels.get(i)
                cutting = label == "cut"
                if label in _SECTION_NAMES:
                    self._rename_heading(block, _SECTION_NAMES[label])
                elif label == "flatten":
                    block = self._flatten_heading(block)
                elif label == "drop":
                    continue
            if not cutting:
                out.append(block)
        return self._trim_to_core_text(out)

    def clean_from_json(self, pub: Publication):
        """
        Cleans and processes a publication's content from its JSON structure file into markdown format.

        The method processes the content of a given publication's JSON file by first applying transformations such as
        removing page furniture, references, figures, tables, and LaTeX, based on user preferences.
        Additionally, it supports optional restructuring of content into the IMRaD (Introduction, Methods, Results,
        and Discussion) structure.

        Processed content is rendered into markdown format, saved to a specified directory,
        and updates the publication's cache with the markdown file path if caching is enabled.

        Parameters:
            pub (Publication): The publication object containing paths and metadata required
                for processing its content.

        Returns:
            str: The final processed content in markdown format.
        """
        json_path = Path(pub.content_json_filepath)
        doc = Document.from_file(json_path)

        blocks = doc.blocks()

        # Optional filters depending on user preferences.
        if not self.keep_page_furniture:
            blocks = remove_boilerplate(blocks)
        if not self.keep_references:
            blocks = remove_references(blocks)
        if not self.keep_figures:
            blocks = remove_figures(blocks)
        if not self.keep_tables:
            blocks = remove_tables(blocks)
        if not self.keep_display_latex:
            blocks = remove_display_latex(blocks)
        if not self.keep_inline_latex:
            blocks = remove_inline_latex(blocks)

        if self.normalise_imrad:
            blocks = self._build_imrad_structure(blocks)

        stem = Path(pub.publication_filepath).stem
        final_md_dir = get_corpus().final_md_dir
        final_md_dir.mkdir(parents=True, exist_ok=True)
        output_path = final_md_dir / f"{stem}.md"

        # Compute relative path from the output .md to the auto/ images folder
        # so image links work in any markdown renderer without absolute paths.
        images_dir = Path(os.path.relpath(json_path.parent, output_path.parent))

        # Render final markdown from the blocks, save it and update cache accordingly.
        markdown = render(blocks, images_dir=images_dir)
        output_path.write_text(markdown, encoding="utf-8")

        # Add to cache.
        pub.final_md_filepath = output_path
        if self.cache:
            update_final_md_filepath(pub.doi, _to_relative(str(output_path), self.cache), self.cache)

        return markdown

    def clean_all(self):
        """
        Cleans all publication objects in self.publications

        This method iterates through a collection of publications and initiates
        a cleaning operation for each publication by calling the `clean_from_json`
        method.

        Args:
            None

        Returns:
            None
        """
        total = len(self.publications)
        success, failed = 0, 0

        # Load the shared heading model before the workers start so they don't race to create it.
        if self.normalise_imrad:
            _ = self._classifier

        with tqdm(total=total, desc="Standardising", unit="pub", leave=True, dynamic_ncols=True) as bar, \
                ThreadPoolExecutor(max_workers=self.max_workers) as pool:
            futures = {pool.submit(self.clean_from_json, publication): publication
                       for publication in self.publications}
            for future in as_completed(futures):
                publication = futures[future]
                try:
                    future.result()
                except Exception as e:
                    failed += 1
                    bar.write(f"[WARN] skipped {publication.doi}: {e}")
                else:
                    if publication.final_md_filepath is not None:
                        success += 1
                    else:
                        failed += 1
                bar.update(1)
                bar.set_postfix_str(progress_split_bar(success, failed, total))