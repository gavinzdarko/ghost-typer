"""AI-powered human-realistic typos, misspellings, and grammar errors.

Uses Claude to generate contextually appropriate errors that mimic
a real teenager's typing — grammar mistakes, punctuation errors,
textese leaks, and misspellings. No hardcoded word lists or patterns.
"""

from __future__ import annotations

import json
import logging
import os
import re
import unicodedata
from difflib import SequenceMatcher
from typing import Optional

import anthropic
from dotenv import load_dotenv

logger = logging.getLogger(__name__)

# Unicode 17 Sentence_Terminal, excluding the decimal-sensitive ASCII period.
# https://www.unicode.org/Public/17.0.0/ucd/PropList.txt
_SENTENCE_TERMINALS = (
    r"\u0021\u003f\u0589\u061d-\u061f\u06d4\u0700-\u0702\u07f9\u0837\u0839\u083d-\u083e"
    r"\u0964-\u0965\u104a-\u104b\u1362\u1367-\u1368\u166e\u1735-\u1736\u17d4-\u17d5\u1803"
    r"\u1809\u1944-\u1945\u1aa8-\u1aab\u1b4e-\u1b4f\u1b5a-\u1b5b\u1b5e-\u1b5f\u1b7d-\u1b7f"
    r"\u1c3b-\u1c3c\u1c7e-\u1c7f\u2024\u203c-\u203d\u2047-\u2049\u2cf9-\u2cfb\u2e2e\u2e3c"
    r"\u2e53-\u2e54\u3002\ua4ff\ua60e-\ua60f\ua6f3\ua6f7\ua876-\ua877\ua8ce-\ua8cf\ua92f"
    r"\ua9c8-\ua9c9\uaa5d-\uaa5f\uaaf0-\uaaf1\uabeb\ufe12\ufe15-\ufe16\ufe52\ufe56-\ufe57"
    r"\uff01\uff0e\uff1f\uff61\U00010a56-\U00010a57\U00010f55-\U00010f59"
    r"\U00010f86-\U00010f89\U00011047-\U00011048\U000110be-\U000110c1\U00011141-\U00011143"
    r"\U000111c5-\U000111c6\U000111cd\U000111de-\U000111df\U00011238-\U00011239"
    r"\U0001123b-\U0001123c\U000112a9\U000113d4-\U000113d5\U0001144b-\U0001144c"
    r"\U000115c2-\U000115c3\U000115c9-\U000115d7\U00011641-\U00011642\U0001173c-\U0001173e"
    r"\U00011944\U00011946\U00011a42-\U00011a43\U00011a9b-\U00011a9c\U00011c41-\U00011c42"
    r"\U00011ef7-\U00011ef8\U00011f43-\U00011f44\U00016a6e-\U00016a6f\U00016af5"
    r"\U00016b37-\U00016b38\U00016b44\U00016d6e-\U00016d6f\U00016e98\U0001bc9f\U0001da88"
)
_SENTENCE_EDIT_RE = re.compile(
    rf"\w[^.{_SENTENCE_TERMINALS}]*(?:[{_SENTENCE_TERMINALS}]|(?<!\d)\.|\.(?!\d))"
)

load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))

HUMAN_ERRORS_SYSTEM_PROMPT = """\
You are simulating a 16-year-old student's typing errors. Given text that a teen \
is about to type for a school assignment, you produce TWO things:

1. **modified_text**: The text with realistic permanent errors baked in — errors \
the teen would NOT notice or fix. These include:
   - Grammar errors: your/you're confusion, their/there/they're, its/it's, \
"could of" instead of "could have", "alot", than/then confusion, etc.
   - Punctuation errors: missing apostrophes in contractions (dont, cant, wont, im), \
missing commas before conjunctions, run-on sentences, comma splices, lowercase "i", \
missing commas after introductory phrases.
   - Textese leaks: occasional "bc" for because, "tbh", "rn", "idk", "gonna", \
"wanna", "prolly", "thru" — but very sparingly (only ~1-2 per page max).
   - Keep these errors SUBTLE and SPARSE — a real teen doesn't make errors on \
every sentence. Maybe 2-5 permanent errors per paragraph depending on length.

2. **misspellings**: A list of words the teen will type wrong but then NOTICE and \
FIX (backspace and retype). These are temporary keystroke errors like:
   - Transpositions: "teh" for "the", "taht" for "that"
   - Letter swaps: "becuase" for "because"
   - Doubled letters: "goood" for "good"
   - Skipped letters: "thnk" for "think"
   - Pick ~3-8% of words to misspell, focusing on longer and less common words.

Return a JSON object with this EXACT structure:
{
  "modified_text": "the full text with permanent errors applied",
  "misspellings": [
    {"wrong": "teh", "correct": "the", "position": 0},
    {"wrong": "becuase", "correct": "because", "position": 45}
  ]
}

CRITICAL RULES:
- modified_text must be the SAME LENGTH structure as the input (same sentences, \
same paragraph breaks). Do NOT add or remove sentences.
- Misspelling positions are character offsets in the modified_text (after permanent \
errors are applied).
- Each misspelling's "correct" field must match the actual word at that position \
in modified_text.
- Do NOT misspell proper nouns, technical terms, or very short words (a, I, is, etc.)
- Return ONLY the JSON, nothing else.\
"""

THOUGHT_BOUNDARIES_SYSTEM_PROMPT = """\
You analyze text to find "thought boundaries" — places where the writer shifts \
to a new idea, changes topic, introduces a contrast, adds a new point, gives an \
example, or transitions between concepts.

Given text, return a JSON array of character positions where thought boundaries occur. \
These are positions where a real person typing would pause longer to gather their \
thoughts before continuing.

Return ONLY a JSON array of integers, nothing else. Example: [0, 145, 289, 512]\
"""


class HumanErrors:
    """AI-powered human error generator. Falls back to no-op if API unavailable."""

    MAX_REQUESTS_PER_PLAN = 4
    MAX_INPUT_CHARS = 8000
    MAX_OUTPUT_TOKENS = 4096

    def __init__(
        self,
        misspelling_rate: float = 0.03,
        grammar_error_rate: float = 0.15,
        punctuation_error_rate: float = 0.2,
        seed: int | None = None,
        api_key: str | None = None,
        enabled: bool = True,
    ):
        self._requests = 0
        self.misspelling_rate = misspelling_rate
        self.grammar_error_rate = grammar_error_rate
        self.punctuation_error_rate = punctuation_error_rate

        self._api_key = (api_key if api_key is not None else os.getenv("ANTHROPIC_API_KEY")) if enabled else None
        self._client: Optional[anthropic.Anthropic] = None
        self._enabled = bool(self._api_key)

        if self._api_key:
            try:
                self._client = anthropic.Anthropic(api_key=self._api_key, max_retries=0)
            except Exception:
                logger.exception("Failed to initialize Anthropic client for HumanErrors")
                self._enabled = False

    @property
    def is_enabled(self) -> bool:
        return self._enabled and self._client is not None

    def reset_budget(self) -> None:
        """Each paste receives a bounded budget, including failed requests."""
        self._requests = 0

    def _reserve_request(self) -> bool:
        if self._requests >= self.MAX_REQUESTS_PER_PLAN:
            return False
        self._requests += 1
        return True

    def process_text(self, text: str) -> tuple[str, list[tuple[str, str, int]]]:
        """Apply all human errors to text using AI.

        Returns:
            (modified_text, misspellings_to_fix)
            - modified_text has grammar/punctuation/textese errors baked in (not corrected)
            - misspellings_to_fix is a list of (wrong, correct, pos) that the
              typing engine should type wrong then fix
        """
        if (not self.is_enabled
                or not any(rate > 0 for rate in (self.misspelling_rate,
                                                 self.grammar_error_rate,
                                                 self.punctuation_error_rate))
                or not text.strip()
                or len(text) > self.MAX_INPUT_CHARS or not self._reserve_request()):
            return text, []

        try:
            return self._ai_process_text(text)
        except Exception:
            logger.exception("AI human errors failed, returning text unchanged")
            return text, []

    def _ai_process_text(self, text: str) -> tuple[str, list[tuple[str, str, int]]]:
        """Call Claude to generate realistic human errors."""
        word_count = len(text.split())
        misspelling_count = (max(1, int(word_count * self.misspelling_rate))
                             if self.misspelling_rate > 0 else 0)
        grammar_note = ""
        if self.grammar_error_rate < 0.05:
            grammar_note = "Very few grammar errors (this student is careful). "
        elif self.grammar_error_rate > 0.25:
            grammar_note = "More grammar errors than average (this student rushes). "

        punct_note = ""
        if self.punctuation_error_rate < 0.05:
            punct_note = "Very few punctuation errors. "
        elif self.punctuation_error_rate > 0.30:
            punct_note = "Frequent punctuation errors (lazy with commas/apostrophes). "

        user_prompt = (
            f"{grammar_note}{punct_note}"
            f"Target about {misspelling_count} misspellings to fix.\n\n"
            f"Text ({word_count} words):\n---\n{text}\n---"
        )
        if self.misspelling_rate <= 0:
            user_prompt += "\nDo not generate any misspellings. Return an empty misspellings array."
        if self.grammar_error_rate <= 0:
            user_prompt += "\nDo not change spelling, word choice, or grammar."
        if self.punctuation_error_rate <= 0:
            user_prompt += "\nPreserve all punctuation exactly."

        response = self._client.messages.create(
            model="claude-haiku-4-5-20251001",
            timeout=45.0,
            max_tokens=min(self.MAX_OUTPUT_TOKENS, max(512, len(text))),
            system=HUMAN_ERRORS_SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_prompt}],
        )

        if getattr(response, "stop_reason", None) == "max_tokens" or not response.content:
            return text, []
        response_text = response.content[0].text.strip()

        # Parse JSON
        data = self._parse_json(response_text)
        if not isinstance(data, dict):
            return text, []

        modified_text = data.get("modified_text", text)
        if not self._valid_modified_text(text, modified_text):
            return text, []
        # Disabled controls are constraints, including when the model ignores
        # the prompt. Keep punctuation-only edits separate from word changes.
        # Combining accents/vowel signs are part of words, even though
        # isalnum() excludes them. Punctuation-only edits must retain them.
        words = lambda value: "".join(
            c for c in value
            if c.isalnum() or c.isspace() or unicodedata.category(c).startswith("M")
        )
        punctuation_changed = (self.punctuation_error_rate <= 0
                               and not self._punctuation_preserved(text, modified_text))
        if ((self.grammar_error_rate <= 0 and words(text) != words(modified_text))
                or punctuation_changed):
            modified_text = text
        if self.misspelling_rate <= 0:
            return modified_text, []
        raw_misspellings = data.get("misspellings", [])
        if not isinstance(raw_misspellings, list):
            raw_misspellings = []

        # Convert misspellings to tuple format, validating positions
        misspellings: list[tuple[str, str, int]] = []
        for m in raw_misspellings[:100]:
            if not isinstance(m, dict):
                continue
            wrong = m.get("wrong", "")
            correct = m.get("correct", "")
            pos = m.get("position", -1)
            if (isinstance(wrong, str) and isinstance(correct, str)
                    and wrong and correct and len(wrong) <= 100 and len(correct) <= 100
                    and wrong.isascii() and wrong.isprintable()
                    and not any(c.isspace() for c in wrong + correct)
                    and isinstance(pos, int) and not isinstance(pos, bool) and pos >= 0):
                # Validate the position — the correct word should be at that position
                if pos < len(modified_text):
                    actual_word = modified_text[pos:pos + len(correct)]
                    if actual_word.lower() == correct.lower():
                        misspellings.append((wrong, actual_word, pos))
                    else:
                        # Try to find the word nearby (AI positions can be off)
                        found_pos = self._find_word_near(modified_text, correct, pos)
                        if found_pos >= 0:
                            misspellings.append((wrong, modified_text[found_pos:found_pos + len(correct)], found_pos))

        return modified_text, misspellings

    @staticmethod
    def _punctuation_preserved(original: str, modified: str) -> bool:
        """Keep punctuation at the same unambiguous boundary between words.

        Align words independently of punctuation, so an identical comma cannot
        hide a move across repeated words. Capitalization is a word edit. If a
        word insertion leaves its punctuation boundary ambiguous, keep source.
        """
        def split(value):
            words, punctuation = [], []
            for token in re.findall(r"[^\W_]+|[^\w\s]|_", value):
                if token.isalnum():
                    words.append(token.casefold())
                else:
                    punctuation.append((token, len(words)))
            return words, punctuation

        before, old_marks = split(original)
        after, new_marks = split(modified)
        if [mark for mark, _ in old_marks] != [mark for mark, _ in new_marks]:
            return False
        if not old_marks:
            return True
        boundaries = {}
        def record(old, new):
            boundaries.setdefault(old, set()).add(new)
        for tag, lo, hi, new_lo, new_hi in SequenceMatcher(
                None, before, after, autojunk=True).get_opcodes():
            if tag == "equal":
                for position in range(lo, hi + 1):
                    record(position, new_lo + position - lo)
            else:
                record(lo, new_lo)
                record(hi, new_hi)
        return all(boundaries.get(old_position) == {new_position}
                   for (_, old_position), (_, new_position) in zip(old_marks, new_marks))

    @staticmethod
    def _valid_modified_text(original: str, modified: object) -> bool:
        """Permit sparse grammar edits, never wholesale AI replacement or lost lines."""
        if not isinstance(modified, str):
            return False
        before, after = original.split("\n"), modified.split("\n")
        if len(before) != len(after):
            return False
        for source, result in zip(before, after):
            if not source.strip():
                if result != source:
                    return False
                continue
            if not result.strip() or len(result) > len(source) * 1.25:
                return False
            # Trim shared edges before matching: one typo in repetitive text
            # must not make an 8000-character line a quadratic comparison.
            prefix = 0
            limit = min(len(source), len(result))
            while prefix < limit and source[prefix] == result[prefix]:
                prefix += 1
            suffix = 0
            while (suffix < limit - prefix
                   and source[len(source) - suffix - 1] == result[len(result) - suffix - 1]):
                suffix += 1
            source_end = len(source) - suffix
            result_end = len(result) - suffix
            changed_source, changed_result = source[prefix:source_end], result[prefix:result_end]
            matcher = SequenceMatcher(None, changed_source, changed_result, autojunk=True)
            matched = prefix + suffix + sum(block.size for block in matcher.get_matching_blocks())
            if 2 * matched / (len(source) + len(result)) < .8:
                return False
            for tag, start, end, result_start, result_end in matcher.get_opcodes():
                if tag == "equal":
                    continue
                removed = changed_source[start:end]
                inserted = changed_result[result_start:result_end]
                # AI grammar edits must not add or remove keyboard controls.
                # Keep source tabs and Unicode formatting intact when they
                # are unchanged, but never turn prose into Tab/Return/etc.
                if any(not char.isprintable() for char in removed + inserted):
                    return False
                # Grammar and punctuation mistakes are small local edits. A
                # similar surrounding paragraph cannot justify adding or losing
                # a sentence or substituting a large section of clipboard text.
                if max(len(removed), len(inserted)) > 24:
                    return False
                # Matching may share an added sentence's first word, leaving
                # only '. Go' or '. "Run"' as the edit. Recover preceding word
                # context across combining marks, delimiters and whitespace;
                # stop at other punctuation so a complete preceding sentence
                # cannot make an ordinary local edit look like a new sentence.
                # Pure punctuation edits still use the original local rule.
                contexts = []
                for text, offset, edit in ((source, prefix + start, removed),
                                           (result, prefix + result_start, inserted)):
                    context_start = offset
                    if re.search(r"\w", edit):
                        while context_start:
                            previous = text[context_start - 1]
                            if (previous.isspace()
                                    or unicodedata.normalize("NFKC", previous) in "\"'`"
                                    or unicodedata.category(previous) in {
                                        "Ps", "Pe", "Pi", "Pf", "Mn", "Mc", "Me"}):
                                context_start -= 1
                            else:
                                break
                        if context_start and re.match(r"\w", text[context_start - 1]):
                            context_start -= 1
                    contexts.append(text[context_start:offset] + edit)
                # Sentence edits remain unsafe across writing systems. Match
                # compatibility forms (including ellipses/fullwidth marks) on
                # a normalized copy only; keep output and decimal edits intact.
                if any(_SENTENCE_EDIT_RE.search(unicodedata.normalize("NFKC", edit))
                       for edit in contexts):
                    return False
            # Preserve paragraph indentation and separators exactly.
            for pattern in (r"^\s*", r"\s*$"):
                if re.search(pattern, source).group() != re.search(pattern, result).group():
                    return False
        return True

    def find_thought_boundaries(self, text: str) -> list[int]:
        """Use AI to identify thought boundary positions in text.

        Returns list of character positions where the writer shifts ideas.
        """
        if not self.is_enabled or len(text) < 50 or not self._reserve_request():
            return []
        text = text[:self.MAX_INPUT_CHARS]

        try:
            response = self._client.messages.create(
                model="claude-haiku-4-5-20251001",
                timeout=30.0,
                max_tokens=1024,
                system=THOUGHT_BOUNDARIES_SYSTEM_PROMPT,
                messages=[{"role": "user", "content": text}],
            )

            response_text = response.content[0].text.strip()
            positions = json.loads(response_text)
            if isinstance(positions, list):
                return [p for p in positions if isinstance(p, int) and 0 <= p < len(text)]
            return []
        except Exception:
            logger.exception("AI thought boundary detection failed")
            return []

    @staticmethod
    def _find_word_near(text: str, word: str, approximate_pos: int, window: int = 30) -> int:
        """Find a word near an approximate position."""
        start = max(0, approximate_pos - window)
        end = min(len(text), approximate_pos + window + len(word))
        # Match against the full source so a search-window edge cannot invent
        # a word boundary. Relocate only to the uniquely nearest occurrence.
        pattern = r"\b" + re.escape(word) + r"\b"
        positions = [match.start() for match in re.finditer(pattern, text, re.IGNORECASE)
                     if start <= match.start() and match.end() <= end]
        if not positions:
            return -1
        distance = min(abs(position - approximate_pos) for position in positions)
        nearest = [position for position in positions if abs(position - approximate_pos) == distance]
        return nearest[0] if len(nearest) == 1 else -1

    @staticmethod
    def _parse_json(text: str) -> Optional[dict]:
        """Extract and parse JSON from response."""
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            pass

        # Try markdown code fence
        json_match = re.search(r"```(?:json)?\s*\n(.*?)\n```", text, re.DOTALL)
        if json_match:
            try:
                return json.loads(json_match.group(1))
            except json.JSONDecodeError:
                pass

        # Decode the object rather than counting braces: clipboard prose can
        # contain quoted braces, escaped quotes, and JSON-looking text.
        decoder = json.JSONDecoder()
        for match in re.finditer(r"\{", text):
            try:
                data, _ = decoder.raw_decode(text, match.start())
            except json.JSONDecodeError:
                continue
            if isinstance(data, dict):
                return data

        return None
