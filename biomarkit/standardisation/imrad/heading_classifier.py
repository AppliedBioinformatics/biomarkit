"""Fine-tuned Laya classifier for the headings the Cleaner's regexes cannot place (biomarkit[imrad] extra)."""
import logging
import threading
from typing import Optional

from biomarkit.config import IMRAD_MODEL, IMRAD_MODEL_REVISION
from biomarkit.standardisation.content_list.schema import ParagraphBlock, TitleBlock

# The question and state format the model was trained on (evals/imrad_classifier/common.py). Keep them identical.
QUESTIONS = {"label": {"type": "choice",
                       "instructions": "What should be done with this heading from a converted research paper?",
                       "criteria": {"introduction": "the heading that starts the Introduction or Background section",
                                    "methods": "the heading that starts the Materials and Methods section",
                                    "results": "the heading that starts the Results (or Results and Discussion) "
                                               "section",
                                    "discussion": "the heading that starts the Discussion section",
                                    "flatten": "any other heading in the main text: subsection, conclusion, figure or "
                                               "table title, run-in heading or sentence typed as a heading",
                                    "cut": "front or back matter: title, authors, abstract, keywords, journal "
                                           "furniture, acknowledgements, funding, declarations, data availability, "
                                           "supplementary material, references"}}}


def heading_state(items, i):
    """Laya state for heading i. items: [{"kind": "heading"|"paragraph", "text", "level"}] in reading order."""
    heads = [j for j, it in enumerate(items) if it["kind"] == "heading"]
    k = heads.index(i)
    prev_h = items[heads[k - 1]]["text"] if k else ""
    next_h = items[heads[k + 1]]["text"] if k + 1 < len(heads) else ""
    para = next((it["text"] for it in items[i + 1:] if it["kind"] == "paragraph"), "")
    return (f"Heading: {items[i]['text']}\nLevel: {items[i]['level']}\n"
            f"Position: heading {k + 1} of {len(heads)}, {round(100 * i / len(items))}% through the paper\n"
            f"Previous heading: {prev_h}\nNext heading: {next_h}\nFollowing text: {para[:200]}")


class HeadingClassifier:
    """Labels headings as introduction / methods / results / discussion (section starts), flatten or cut."""

    def __init__(self, agent):
        self.agent = agent
        self._lock = threading.Lock()  # one model shared by the Cleaner's worker threads

    def classify(self, blocks, indices) -> dict[int, str]:
        """Labels for the TitleBlocks at `indices`, with each state built from the whole block list."""
        items, position = [], {}
        for i, block in enumerate(blocks):
            if isinstance(block, TitleBlock):
                position[i] = len(items)
                items.append({"kind": "heading", "text": block.content.text, "level": block.content.level})
            elif isinstance(block, ParagraphBlock):
                text = "".join(s.content for s in block.content.paragraph_content if isinstance(s.content, str))
                items.append({"kind": "paragraph", "text": text, "level": 0})
        states = [heading_state(items, position[i]) for i in indices]
        with self._lock:
            answers = self.agent.predict_batch(states, QUESTIONS, batch_size=32)
        return {i: a["answers"]["label"]["choice"] for i, a in zip(indices, answers)}


def load_heading_classifier() -> Optional[HeadingClassifier]:
    """The classifier, downloading the weights from the Hugging Face Hub on first use; None (regex only) if the
    imrad extra is not installed or the model cannot be loaded."""
    try:
        import laya
        import torch
    except ImportError:
        logging.warning("IMRaD heading model unavailable: install it with pip install 'biomarkit[imrad]'. Headings "
                        "the regexes cannot place will be left as they are.")
        return None
    try:
        logging.info(f"Loading IMRaD heading model {IMRAD_MODEL} (downloaded once, ~0.8 GB)")
        agent = laya.Agent(IMRAD_MODEL, revision=IMRAD_MODEL_REVISION,
                           device="cuda" if torch.cuda.device_count() else "cpu")
    except Exception as e:
        logging.warning(f"IMRaD heading model could not be loaded ({e}). Headings the regexes cannot place will be "
                        f"left as they are.")
        return None
    return HeadingClassifier(agent)
