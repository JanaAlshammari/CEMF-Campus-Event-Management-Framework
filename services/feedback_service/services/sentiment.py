"""Bilingual (Arabic + English) sentiment analysis of feedback comments.

Method: TF-IDF features + multinomial Logistic Regression (scikit-learn).

* Text is normalised first: lower case, Arabic diacritics and tatweel removed, the
  letter variants إ أ آ → ا, ى → ي, ة → ه unified, and stretched letters
  ("رااااائع", "sooooo") shortened, so spelling variations look the same to the model.
* Two kinds of features are combined: character n-grams (2-5 letters inside word
  boundaries), which work for both scripts and tolerate Arabic prefixes/suffixes and
  typos, and word unigrams + bigrams, which capture phrases such as "not worth" or
  "ما استفدت".
* A Logistic Regression classifier gives a probability for each label; the label with
  the highest probability is returned with that probability as its confidence.

The model is trained in memory from `data/sentiment_train.csv` (600 hand-written
comments, 300 Arabic + 300 English, 100 per label per language) the first time it is
needed, which takes under a second. No model file is stored, so there is nothing to
unpickle, and nothing is sent to an outside service. Accuracy is measured on a separate
hand-written test set by `scripts/evaluate_sentiment.py` (results: docs/sentiment_results.md).
"""

import csv
import re
import threading
import unicodedata
from collections.abc import Iterable
from pathlib import Path
from typing import TYPE_CHECKING

if TYPE_CHECKING:  # scikit-learn is imported lazily so service start-up stays fast
    from sklearn.pipeline import Pipeline

LABELS = ("positive", "neutral", "negative")
DATA_DIR = Path(__file__).resolve().parents[3] / "data"
TRAINING_DATA = DATA_DIR / "sentiment_train.csv"
# Chosen by 5-fold cross-validation on the training data only (the test set is never
# used for tuning): C from 1 to 100 all scored within one point; 10 had the lowest spread.
REGULARISATION_C = 10.0

_ARABIC_DIACRITICS = re.compile(r"[ؐ-ًؚ-ٰٟۖ-ۭ]")
_TATWEEL = "ـ"
_STRETCHED = re.compile(r"(.)\1{2,}")

_model: "Pipeline | None" = None
_lock = threading.Lock()


def normalise(text: str) -> str:
    """Bring spelling variants of the same word together (both languages)."""
    text = unicodedata.normalize("NFKC", text).lower()
    text = _ARABIC_DIACRITICS.sub("", text).replace(_TATWEEL, "")
    text = re.sub("[إأآ]", "ا", text).replace("ى", "ي").replace("ة", "ه")
    return _STRETCHED.sub(r"\1\1", text)


def load_dataset(path: Path) -> tuple[list[str], list[str], list[str]]:
    """Read a labelled CSV (`text,label,lang`; lines starting with # are notes).

    Returns the texts, labels and languages.
    """
    with path.open(encoding="utf-8", newline="") as file:
        rows = list(csv.DictReader(line for line in file if not line.startswith("#")))
    unknown = {row["label"] for row in rows} - set(LABELS)
    if unknown:
        raise ValueError(f"{path.name}: unknown label(s) {sorted(unknown)}")
    return [r["text"] for r in rows], [r["label"] for r in rows], [r["lang"] for r in rows]


def build_model(c: float = REGULARISATION_C) -> "Pipeline":
    """An untrained pipeline: character + word TF-IDF features → Logistic Regression."""
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import FeatureUnion, Pipeline

    features = FeatureUnion(
        [
            (
                "chars",
                TfidfVectorizer(
                    analyzer="char_wb",
                    ngram_range=(2, 5),
                    sublinear_tf=True,
                    preprocessor=normalise,
                ),
            ),
            (
                "words",
                TfidfVectorizer(
                    analyzer="word",
                    ngram_range=(1, 2),
                    sublinear_tf=True,
                    preprocessor=normalise,
                    token_pattern=r"(?u)\b\w+\b",  # keep one-letter words such as "I"
                ),
            ),
        ]
    )
    return Pipeline(
        [("features", features), ("classifier", LogisticRegression(C=c, max_iter=2000))]
    )


def get_model() -> "Pipeline":
    """The trained model (trained once per process, on first use; thread-safe)."""
    global _model
    if _model is None:
        with _lock:
            if _model is None:
                texts, labels, _ = load_dataset(TRAINING_DATA)
                _model = build_model().fit(texts, labels)
    return _model


def analyse_many(comments: Iterable[str | None]) -> list[tuple[str | None, float | None]]:
    """Sentiment of several comments at once; blank or missing ones give (None, None)."""
    comments = list(comments)
    results: list[tuple[str | None, float | None]] = [(None, None)] * len(comments)
    filled = [(i, c) for i, c in enumerate(comments) if c is not None and c.strip()]
    if not filled:
        return results
    model = get_model()
    classes = [str(c) for c in model.classes_]  # plain str, not numpy.str_
    for (i, _), probabilities in zip(filled, model.predict_proba([c for _, c in filled])):
        best = int(probabilities.argmax())
        results[i] = (classes[best], round(float(probabilities[best]), 4))
    return results


def analyse(comment: str | None) -> tuple[str | None, float | None]:
    """`(label, confidence)` for one comment: label is positive / neutral / negative and
    confidence the model's probability for it (0.0-1.0). Blank or missing comments give
    `(None, None)`, so they are left out of sentiment counts."""
    return analyse_many([comment])[0]
