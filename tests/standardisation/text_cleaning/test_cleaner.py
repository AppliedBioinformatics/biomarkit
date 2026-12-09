import json
import pytest
from pathlib import Path
from unittest.mock import MagicMock, patch

from biomarkit.standardisation.content_list.schema import (
    ImageSource, ImageContent, ImageBlock,
    ParagraphBlock, ParagraphContent,
    TextSpan, TitleBlock, TitleContent,
)
from biomarkit.standardisation.text_cleaning.cleaner import Cleaner
from biomarkit.text_download.basemodels.publication import Publication

_BBOX = (0, 0, 0, 0)


def make_paragraph(text: str) -> ParagraphBlock:
    return ParagraphBlock(
        type="paragraph",
        content=ParagraphContent(paragraph_content=[TextSpan(type="text", content=text)]),
        bbox=_BBOX,
    )


def make_title(text: str, level: int = 1) -> TitleBlock:
    return TitleBlock(
        type="title",
        content=TitleContent(title_content=[TextSpan(type="text", content=text)], level=level),
        bbox=_BBOX,
    )


def make_cleaner(max_workers: int = 1, **ctx_overrides) -> Cleaner:
    context = dict(
        keep_figures=False, keep_tables=False, keep_inline_latex=True, keep_display_latex=False,
        keep_references=False, keep_page_furniture=False, normalise_imrad=False,
    )
    context.update(ctx_overrides)
    return Cleaner(publications=[], context=context, cache=None, max_workers=max_workers)


# ---------------------------------------------------------------------------
# _normalise_heading
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, expected", [
    # Plain words (no numeric prefix) — returned lowercased as-is.
    ("Methods", "methods"),
    ("Discussion", "discussion"),
    ("Results", "results"),
    ("Background", "background"),
    # Numeric / symbol prefixes are stripped.
    ("II. Methods", "methods"),
    ("§3 Results", "results"),
    ("  Discussion  ", "discussion"),
    ("1.2.3 Background", "background"),
    ("1. Methods", "methods"),
])
def test_normalise_heading(text, expected):
    block = make_title(text)
    assert Cleaner._normalise_heading(block) == expected


# ---------------------------------------------------------------------------
# Section detectors
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text", ["Background", "background", "1. Background"])
def test_is_intro_heading_matches(text):
    assert Cleaner._is_intro_heading(make_title(text))


@pytest.mark.parametrize("text", ["Methods", "Results", "Discussion", "Abstract"])
def test_is_intro_heading_no_match(text):
    assert not Cleaner._is_intro_heading(make_title(text))


@pytest.mark.parametrize("text", [
    "Methods", "Materials and Methods", "Materials & Methods",
    "Methodology", "Experimental Section", "Patients and Methods", "Study Design",
])
def test_is_methods_heading_matches(text):
    assert Cleaner._is_methods_heading(make_title(text))


@pytest.mark.parametrize("text", ["Results", "Introduction", "Discussion"])
def test_is_methods_heading_no_match(text):
    assert not Cleaner._is_methods_heading(make_title(text))


@pytest.mark.parametrize("text", ["Results", "Findings", "Outcomes", "2. Results"])
def test_is_results_heading_matches(text):
    assert Cleaner._is_results_heading(make_title(text))


def test_is_results_and_discussion_heading_matches():
    assert Cleaner._is_results_and_discussion_heading(make_title("Results and Discussion"))
    assert Cleaner._is_results_and_discussion_heading(make_title("Results & Discussion"))


def test_is_results_and_discussion_heading_no_match():
    assert not Cleaner._is_results_and_discussion_heading(make_title("Results"))


@pytest.mark.parametrize("text", [
    "Discussion", "Conclusions and Discussion", "Discussion and Conclusions",
])
def test_is_discussion_heading_matches(text):
    assert Cleaner._is_discussion_heading(make_title(text))


# ---------------------------------------------------------------------------
# _rename_heading
# ---------------------------------------------------------------------------

def test_rename_heading_mutates_block():
    block = make_title("Old Name")
    Cleaner._rename_heading(block, "New Name")
    assert block.content.title_content[0].content == "New Name"
    assert block.content.title_content[0].type == "text"


# ---------------------------------------------------------------------------
# _insert_intro_heading
# ---------------------------------------------------------------------------

def test_insert_intro_heading_renames_existing_title_block():
    blocks = [make_title("Introduction stuff", level=1)]
    result = Cleaner._insert_intro_heading(blocks, 0)
    assert result[0].content.title_content[0].content == "Introduction"
    assert len(result) == 1


def test_insert_intro_heading_inserts_before_non_title_block():
    para = make_paragraph("First paragraph")
    blocks = [para]
    result = Cleaner._insert_intro_heading(blocks, 0)
    assert len(result) == 2
    assert result[0].type == "title"
    assert result[0].content.title_content[0].content == "Introduction"
    assert result[1] is para


# ---------------------------------------------------------------------------
# _trim_to_core_text
# ---------------------------------------------------------------------------

def test_trim_to_core_text_drops_blocks_before_introduction():
    blocks = [make_paragraph("before intro"), make_title("Introduction"), make_paragraph("body")]
    result = Cleaner._trim_to_core_text(blocks)
    assert [_text(b) for b in result] == ["Introduction", "body"]


def test_trim_to_core_text_no_intro_keeps_everything():
    blocks = [make_paragraph("body"), make_title("Methods")]
    assert Cleaner._trim_to_core_text(blocks) == blocks


# ---------------------------------------------------------------------------
# _regex_label / _structured_abstract_end
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("text, label", [
    ("1. Introduction", "introduction"), ("Background", "introduction"), ("Materials and Methods", "methods"),
    ("Results", "results"), ("Results and Discussion", "results"), ("4 Discussion", "discussion"),
    ("Conclusions", "flatten"), ("References", "cut"), ("Acknowledgements", "cut"), ("Cell culture", None),
])
def test_regex_label(text, label):
    assert Cleaner._regex_label(make_title(text)) == label


def test_structured_abstract_end_needs_a_later_introduction():
    # A Conclusions heading with no Introduction after it is the paper's own, not a structured abstract.
    assert Cleaner._structured_abstract_end([make_title("Introduction"), make_title("Conclusions")]) == -1


# ---------------------------------------------------------------------------
# _build_imrad_structure (heading model stubbed: no download)
# ---------------------------------------------------------------------------

def _text(block) -> str:
    content = block.content.title_content if block.type == "title" else block.content.paragraph_content
    return "".join(span.content for span in content)


def _structure(blocks, model_labels=None):
    """Run _build_imrad_structure with a stub heading model that returns model_labels by heading text (None means
    the model is unavailable); returns [(type, text)] of the output and the stub."""
    cleaner = make_cleaner(normalise_imrad=True)
    stub = None
    if model_labels is not None:
        stub = MagicMock()
        stub.classify.side_effect = lambda bl, idx: {i: model_labels[_text(bl[i])] for i in idx}
    with patch("biomarkit.standardisation.text_cleaning.cleaner.load_heading_classifier", return_value=stub):
        result = cleaner._build_imrad_structure(blocks)
    return [(b.type, _text(b)) for b in result], stub


def test_build_imrad_structure_regex_headings_need_no_model():
    blocks = [make_title("1. Introduction"), make_paragraph("i"), make_title("2. Methods"), make_paragraph("m"),
              make_title("3. Results"), make_paragraph("r"), make_title("4. Discussion"), make_paragraph("d")]
    result, stub = _structure(blocks, model_labels={})
    assert [t for kind, t in result if kind == "title"] == ["Introduction", "Methods", "Results", "Discussion"]
    stub.classify.assert_not_called()


def test_build_imrad_structure_model_labels_unplaced_headings():
    blocks = [make_title("Paper title"), make_paragraph("authors"), make_title("Introduction"), make_paragraph("i"),
              make_title("Study area and data"), make_paragraph("m"), make_title("Cell culture"),
              make_paragraph("c"), make_title("Results"), make_paragraph("r"), make_title("Discussion"),
              make_paragraph("d"), make_title("Publisher's note"), make_paragraph("note")]
    labels = {"Paper title": "cut", "Study area and data": "methods", "Cell culture": "flatten",
              "Publisher's note": "cut"}
    result, stub = _structure(blocks, labels)
    assert result == [("title", "Introduction"), ("paragraph", "i"), ("title", "Methods"), ("paragraph", "m"),
                      ("paragraph", "Cell culture"), ("paragraph", "c"), ("title", "Results"), ("paragraph", "r"),
                      ("title", "Discussion"), ("paragraph", "d")]
    assert sorted(stub.classify.call_args.args[1]) == [0, 4, 6, 12]  # only the headings the regexes cannot place


def test_build_imrad_structure_cut_stops_at_next_heading_that_is_not_cut():
    # STAR Methods after the back matter survive: cutting ends at the next kept heading.
    blocks = [make_title("Introduction"), make_paragraph("i"), make_title("Results"), make_paragraph("r"),
              make_title("Acknowledgments"), make_paragraph("thanks"), make_title("Declaration of interests"),
              make_paragraph("none"), make_title("STAR Methods"), make_paragraph("m")]
    result, _ = _structure(blocks, {"Declaration of interests": "cut", "STAR Methods": "methods"})
    assert ("paragraph", "thanks") not in result and ("paragraph", "none") not in result
    assert result[-2:] == [("title", "Methods"), ("paragraph", "m")]


def test_build_imrad_structure_flattens_later_duplicate_section_starts():
    blocks = [make_title("Introduction"), make_paragraph("i"), make_title("Results"), make_paragraph("r"),
              make_title("Results of the field trial"), make_paragraph("f")]
    result, _ = _structure(blocks, {})
    assert ("paragraph", "Results of the field trial") in result


def test_build_imrad_structure_skips_structured_abstract():
    blocks = [make_title("Background"), make_paragraph("a"), make_title("Results"), make_paragraph("b"),
              make_title("Conclusions"), make_paragraph("c"), make_title("Background"), make_paragraph("body")]
    labels = {"Background": "cut", "Results": "cut", "Conclusions": "cut"}  # the model sees the abstract headings
    result, _ = _structure(blocks, labels)
    assert result == [("title", "Introduction"), ("paragraph", "body")]


def test_build_imrad_structure_inserts_introduction_after_abstract():
    # No Introduction heading: the abstract heading is cut with its paragraph, the introduction starts after it.
    blocks = [make_title("Abstract"), make_paragraph("abstract text"), make_paragraph("intro text"),
              make_title("Results"), make_paragraph("r")]
    result, _ = _structure(blocks, {"Abstract": "cut"})
    assert result == [("title", "Introduction"), ("paragraph", "intro text"), ("title", "Results"),
                      ("paragraph", "r")]


def test_build_imrad_structure_keeps_unheaded_introduction():
    # Nature-style: title, then the introduction with no heading. Cutting the title must not cut the text under it.
    blocks = [make_title("Paper title"), make_paragraph("intro text"), make_title("Main finding"),
              make_paragraph("r"), make_title("Methods"), make_paragraph("m")]
    result, _ = _structure(blocks, {"Paper title": "cut", "Main finding": "flatten"})
    assert result == [("paragraph", "intro text"), ("paragraph", "Main finding"), ("paragraph", "r"),
                      ("title", "Methods"), ("paragraph", "m")]


def test_build_imrad_structure_without_model_keeps_unplaced_headings(caplog):
    blocks = [make_title("Introduction"), make_paragraph("i"), make_title("Study area and data"),
              make_paragraph("m"), make_title("Results"), make_paragraph("r")]
    with caplog.at_level("WARNING"):
        result, _ = _structure(blocks, model_labels=None)
    assert ("title", "Study area and data") in result
    assert "could not find the methods heading" in caplog.text


def test_classifier_is_loaded_once():
    cleaner = make_cleaner()
    with patch("biomarkit.standardisation.text_cleaning.cleaner.load_heading_classifier",
               return_value=None) as mock_load:
        assert cleaner._classifier is None
        assert cleaner._classifier is None
    mock_load.assert_called_once()


# ---------------------------------------------------------------------------
# clean_from_json — integration (filesystem patched, no heading model)
# ---------------------------------------------------------------------------

# Document.from_file expects a raw list[list[dict]] — pages of blocks.
_MINIMAL_CONTENT_LIST = [
    [
        {
            "type": "title",
            "bbox": [0, 0, 0, 0],
            "content": {
                "title_content": [{"type": "text", "content": "Background"}],
                "level": 1,
            },
        },
        {
            "type": "paragraph",
            "bbox": [0, 0, 0, 0],
            "content": {
                "paragraph_content": [{"type": "text", "content": "Body text here."}],
            },
        },
    ]
]


def _write_pub(tmp_path: Path) -> Publication:
    pdf = tmp_path / "paper_abc123.pdf"
    pdf.write_bytes(b"%PDF-1.4 %%EOF")
    json_dir = tmp_path / "paper_abc123" / "auto"
    json_dir.mkdir(parents=True)
    json_file = json_dir / "paper_abc123_content_list_v2.json"
    json_file.write_text(json.dumps(_MINIMAL_CONTENT_LIST), encoding="utf-8")
    return Publication(
        doi="10.1016/j.test.2020.01.001",
        title="Test",
        publisher="Test",
        year=2020,
        publication_filepath=pdf,
        content_json_filepath=json_file,
    )


def test_clean_from_json_writes_markdown_file(tmp_path):
    pub = _write_pub(tmp_path)
    cleaner = make_cleaner(normalise_imrad=False)
    markdown = cleaner.clean_from_json(pub)
    assert isinstance(markdown, str)
    assert len(markdown) > 0
    assert pub.final_md_filepath is not None
    assert pub.final_md_filepath.exists()


def test_clean_from_json_does_not_load_model_when_imrad_disabled(tmp_path):
    pub = _write_pub(tmp_path)
    cleaner = make_cleaner(normalise_imrad=False)
    with patch("biomarkit.standardisation.text_cleaning.cleaner.load_heading_classifier") as mock_load:
        cleaner.clean_from_json(pub)
    mock_load.assert_not_called()


def test_clean_all_calls_clean_from_json_for_each_pub(tmp_path):
    p1 = tmp_path / "pub1"
    p2 = tmp_path / "pub2"
    p1.mkdir()
    p2.mkdir()
    pub1 = _write_pub(p1)
    pub2 = _write_pub(p2)
    cleaner = make_cleaner(normalise_imrad=False)
    cleaner.publications = [pub1, pub2]
    with patch.object(cleaner, "clean_from_json", return_value="md") as mock_clean:
        cleaner.clean_all()
    assert mock_clean.call_count == 2


def test_clean_all_parallel_processes_all_pubs(tmp_path):
    pubs = []
    for name in ("pub1", "pub2", "pub3"):
        folder = tmp_path / name
        folder.mkdir()
        pubs.append(_write_pub(folder))
    # Third publication fails: its JSON is missing. It must not stop the others.
    pubs[2].content_json_filepath.unlink()

    cleaner = make_cleaner(max_workers=2, normalise_imrad=False)
    cleaner.publications = pubs
    cleaner.clean_all()

    assert pubs[0].final_md_filepath is not None and pubs[0].final_md_filepath.exists()
    assert pubs[1].final_md_filepath is not None and pubs[1].final_md_filepath.exists()
    assert pubs[2].final_md_filepath is None


def test_clean_from_json_updates_cache(tmp_path):
    import sqlite3
    from biomarkit.text_download.database.database import create_database
    db = tmp_path / "cache.db"
    create_database(db)
    conn = sqlite3.connect(db)
    conn.execute(
        "INSERT INTO cache (doi, downloaded_from, publication_filepath) VALUES (?,?,?)",
        ("10.1016/j.test.2020.01.001", "elsevier", str(tmp_path / "paper_abc123.pdf")),
    )
    conn.commit()
    conn.close()

    pub = _write_pub(tmp_path)
    cleaner = make_cleaner(normalise_imrad=False)
    cleaner.cache = db
    cleaner.clean_from_json(pub)

    conn = sqlite3.connect(db)
    row = conn.execute("SELECT final_md_filepath FROM cache WHERE doi=?",
                       ("10.1016/j.test.2020.01.001",)).fetchone()
    conn.close()
    assert row[0] is not None
    assert row[0].endswith(".md")


@pytest.mark.parametrize("text", [
    "References", "5. References", "Literature Cited", "Acknowledgements", "Acknowledgments",
    "Funding", "Supplementary Material", "Supplementary Information", "Data Availability Statement",
    "Conflicts of Interest", "Declaration of Competing Interest", "Competing interests",
    "Author Contributions", "Abbreviations", "Appendix A", "Appendices",
])
def test_is_end_heading_matches(text):
    assert Cleaner._is_end_heading(make_title(text))


@pytest.mark.parametrize("text", ["Results", "Discussion", "Methods", "Introduction", "Ethics approval"])
def test_is_end_heading_no_match(text):
    assert not Cleaner._is_end_heading(make_title(text))
