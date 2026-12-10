"""Light NLP preparation & entity cues (Darshan Neve - Backend / Output).

Uses spaCy when available for sentence splitting, dates, amounts, and negation words.
Falls back cleanly to deterministic Python regex/rules when spaCy is not installed,
preserving exact character positions against the untouched original_text.
"""

from dataclasses import dataclass, field
import re
from typing import List, Optional, Tuple


@dataclass
class TextSegment:
    text: str
    normalized: str
    start: int
    end: int


@dataclass
class NlpSignals:
    segments: List[TextSegment] = field(default_factory=list)
    dates: List[Tuple[str, int, int]] = field(default_factory=list)
    amounts: List[Tuple[str, int, int]] = field(default_factory=list)
    negation_cues: List[Tuple[str, int, int]] = field(default_factory=list)
    uncertainty_cues: List[Tuple[str, int, int]] = field(default_factory=list)
    spacy_active: bool = False
    nlp_engine: str = "regex_fallback"


class LightNlpHelper:
    """Prepares original text without modifying it, keeping exact character offsets."""

    NEGATION_PATTERN = re.compile(
        r"\b(not required|no need|do not|don't|dont|without|exclude|excluding|never|not needed|no\s+[a-z]+|nahi|nahin|mat|bina)\b",
        re.IGNORECASE,
    )
    UNCERTAINTY_PATTERN = re.compile(
        r"\b(maybe|perhaps|possibly|might|could|probably|flexible|tbd|not sure|if possible|asap|soon|quickly|modern|simple|fast|like\s+[a-z]+|shayad|jaldi|thoda|pata\s+nahi)\b",
        re.IGNORECASE,
    )
    AMOUNT_PATTERN = re.compile(
        r"(?:(?:rs\.?|inr|usd|\$|€|£|₹)\s*\d[\d,]*(?:\.\d+)?|\d[\d,]*(?:\.\d+)?\s*(?:rs\.?|inr|usd|rupees|dollars|k)\b)",
        re.IGNORECASE,
    )
    DATE_PATTERN = re.compile(
        r"\b(?:\d{1,2}[/-]\d{1,2}(?:[/-]\d{2,4})?|(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\s+\d{1,2}(?:,?\s*\d{4})?|(?:by\s+)?(?:monday|tuesday|wednesday|thursday|friday|saturday|sunday)|next\s+(?:week|month)|this\s+(?:week|friday)|in\s+\d+\s+(?:days?|weeks?|months?)|asap|soon|quickly|urgent|immediately|kal|aaj|parso|agle\s+haft[ae]|is\s+haft[ae])\b",
        re.IGNORECASE,
    )

    def __init__(self) -> None:
        self._nlp = None
        self._spacy_active = False
        self._engine_name = "regex_fallback"
        self._load_spacy()

    def _load_spacy(self) -> None:
        try:
            import spacy  # type: ignore

            try:
                self._nlp = spacy.load("en_core_web_sm")
                self._spacy_active = True
                self._engine_name = "spacy:en_core_web_sm"
            except Exception:
                nlp = spacy.blank("en")
                if "sentencizer" not in nlp.pipe_names:
                    nlp.add_pipe("sentencizer")
                self._nlp = nlp
                self._spacy_active = True
                self._engine_name = "spacy:blank_en_sentencizer"
        except ImportError:
            self._nlp = None
            self._spacy_active = False
            self._engine_name = "regex_fallback"

    @property
    def spacy_active(self) -> bool:
        return self._spacy_active

    @property
    def nlp_engine(self) -> str:
        return self._engine_name

    @staticmethod
    def normalize_for_matching(text: str) -> str:
        """Create a separate normalized copy strictly for matching, never for display."""
        return re.sub(r"\s+", " ", text.lower()).strip()

    def _split_sentences_fallback(self, original_text: str) -> List[TextSegment]:
        segments: List[TextSegment] = []
        # Split on sentence-ending punctuation or newlines while preserving exact offsets
        pattern = re.compile(r"[^\n.!?]+(?:[.!?]+|$)")
        for match in pattern.finditer(original_text):
            raw = match.group(0)
            leading_ws = len(raw) - len(raw.lstrip())
            trailing_ws = len(raw) - len(raw.rstrip())
            start = match.start() + leading_ws
            end = match.end() - trailing_ws
            if end > start:
                snippet = original_text[start:end]
                segments.append(
                    TextSegment(
                        text=snippet,
                        normalized=self.normalize_for_matching(snippet),
                        start=start,
                        end=end,
                    )
                )
        return segments

    def analyze(self, original_text: str) -> NlpSignals:
        """Analyze untouched original_text and return segments + linguistic cues."""
        signals = NlpSignals(
            spacy_active=self._spacy_active,
            nlp_engine=self._engine_name,
        )

        if self._nlp is not None:
            doc = self._nlp(original_text)
            for sent in doc.sents:
                raw = sent.text
                leading_ws = len(raw) - len(raw.lstrip())
                trailing_ws = len(raw) - len(raw.rstrip())
                start = sent.start_char + leading_ws
                end = sent.end_char - trailing_ws
                if end > start:
                    snippet = original_text[start:end]
                    signals.segments.append(
                        TextSegment(
                            text=snippet,
                            normalized=self.normalize_for_matching(snippet),
                            start=start,
                            end=end,
                        )
                    )
            for ent in getattr(doc, "ents", ()):
                if ent.label_ in ("DATE", "TIME"):
                    signals.dates.append((ent.text, ent.start_char, ent.end_char))
                elif ent.label_ == "MONEY":
                    signals.amounts.append((ent.text, ent.start_char, ent.end_char))
        else:
            signals.segments = self._split_sentences_fallback(original_text)

        # Supplement with deterministic regex cues so rules always work even without spaCy NER
        seen_dates = {(s, e) for _, s, e in signals.dates}
        for m in self.DATE_PATTERN.finditer(original_text):
            if (m.start(), m.end()) not in seen_dates:
                signals.dates.append((m.group(0), m.start(), m.end()))

        seen_amounts = {(s, e) for _, s, e in signals.amounts}
        for m in self.AMOUNT_PATTERN.finditer(original_text):
            if (m.start(), m.end()) not in seen_amounts:
                signals.amounts.append((m.group(0), m.start(), m.end()))

        for m in self.NEGATION_PATTERN.finditer(original_text):
            signals.negation_cues.append((m.group(0), m.start(), m.end()))

        for m in self.UNCERTAINTY_PATTERN.finditer(original_text):
            signals.uncertainty_cues.append((m.group(0), m.start(), m.end()))

        return signals


nlp_helper = LightNlpHelper()
