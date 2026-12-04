import builtins
import importlib.util
from pathlib import Path
from unittest.mock import MagicMock, patch

from biomarkit.standardisation.content_list.schema import (
    ParagraphBlock, ParagraphContent, TextSpan, TitleBlock, TitleContent,
)
from biomarkit.standardisation.imrad import heading_classifier as hc

_BBOX = (0, 0, 0, 0)
_TRAINING_CODE = Path(__file__).parents[3] / "evals" / "imrad_classifier" / "common.py"


def _title(text):
    return TitleBlock(type="title", content=TitleContent(title_content=[TextSpan(type="text", content=text)], level=2),
                      bbox=_BBOX)


def _paragraph(text):
    return ParagraphBlock(type="paragraph", content=ParagraphContent(paragraph_content=[TextSpan(type="text",
                                                                                                content=text)]),
                          bbox=_BBOX)


def test_question_and_state_match_training_code():
    # The model only works on the exact question and state text it was fine-tuned with.
    spec = importlib.util.spec_from_file_location("imrad_training_common", _TRAINING_CODE)
    training = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(training)
    assert hc.QUESTIONS == training.QUESTIONS
    items = [{"kind": "heading", "text": "Introduction", "level": 1}, {"kind": "paragraph", "text": "x" * 300,
                                                                        "level": 0},
             {"kind": "heading", "text": "Cell culture", "level": 2}]
    assert [hc.heading_state(items, i) for i in (0, 2)] == [training.state(items, i) for i in (0, 2)]


def test_classify_maps_answers_to_block_indices():
    agent = MagicMock()
    agent.predict_batch.return_value = [{"answers": {"label": {"choice": "cut"}}},
                                        {"answers": {"label": {"choice": "flatten"}}}]
    blocks = [_title("Paper title"), _paragraph("authors"), _title("Introduction"), _paragraph("text"),
              _title("Cell culture"), _paragraph("we grew cells")]
    labels = hc.HeadingClassifier(agent).classify(blocks, [0, 4])
    assert labels == {0: "cut", 4: "flatten"}
    states = agent.predict_batch.call_args.args[0]
    assert states[1].startswith("Heading: Cell culture\nLevel: 2\nPosition: heading 3 of 3")
    assert states[1].endswith("Following text: we grew cells")


def test_load_returns_none_without_the_imrad_extra(caplog):
    real_import = builtins.__import__

    def no_laya(name, *args, **kwargs):
        if name == "laya":
            raise ImportError(name)
        return real_import(name, *args, **kwargs)

    with patch("builtins.__import__", side_effect=no_laya), caplog.at_level("WARNING"):
        assert hc.load_heading_classifier() is None
    assert "biomarkit[imrad]" in caplog.text
