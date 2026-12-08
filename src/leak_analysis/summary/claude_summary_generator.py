"""Summary written by Claude through the Anthropic API."""

import json
import logging
import os

import anthropic

from leak_analysis.domain.analysis_result import AnalysisResult
from leak_analysis.domain.summary import Summary
from leak_analysis.domain.summary_source import SummarySource
from leak_analysis.summary.summary_generator import SummaryGenerator

logger = logging.getLogger(__name__)


class ClaudeSummaryGenerator(SummaryGenerator):
    """Asks Claude for a short, plain-language summary for building staff.

    Any API error or refusal falls back to ``fallback`` so the dashboard
    always has a summary to show.
    """

    DEFAULT_MODEL = "claude-opus-5-5"
    SYSTEM_PROMPT = (
        "You write alerts for building facilities staff about water pipe leak detection. "
        "You receive the output of an acoustic leak classifier as JSON. Write 2 to 4 short "
        "sentences in plain English: what was detected and where (pipe, nearest sensors, "
        "estimated position), how serious it is and how confident the system is, whether it "
        "is a false alarm, any faulty sensors, and one concrete next step. Do not invent "
        "facts that are not in the JSON. If confidence is below 60%, say the result is "
        "uncertain. Reply with the summary text only."
    )

    def __init__(
        self,
        fallback: SummaryGenerator,
        client: anthropic.Anthropic | None = None,
        model: str | None = None,
    ) -> None:
        self._fallback = fallback
        self._client = client or anthropic.Anthropic()
        self._model = model or os.environ.get("LEAK_ANALYSIS_CLAUDE_MODEL", self.DEFAULT_MODEL)

    def summarize(self, result: AnalysisResult) -> Summary:
        """Return Claude's summary, or the fallback's if the call fails."""
        payload = result.model_dump(mode="json", exclude={"summary", "summary_source"})
        try:
            response = self._client.beta.messages.create(
                model=self._model,
                max_tokens=1024,
                system=self.SYSTEM_PROMPT,
                output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"],
                fallbacks="default",
                messages=[{"role": "user", "content": json.dumps(payload)}],
            )
        except (anthropic.APIConnectionError, anthropic.RateLimitError) as error:
            logger.warning("Claude unreachable or rate limited, using template summary: %s", error)
            return self._fallback.summarize(result)
        except anthropic.APIStatusError as error:
            logger.warning("Claude returned %s, using template summary", error.status_code)
            return self._fallback.summarize(result)
        except Exception:  # a summary is never worth a failed request (e.g. an SDK too old for these options)
            logger.exception("Claude summary failed, using template summary")
            return self._fallback.summarize(result)
        if response.stop_reason == "refusal":
            logger.warning("Claude declined to summarise, using template summary")
            return self._fallback.summarize(result)
        text = "".join(block.text for block in response.content if block.type == "text").strip()
        if not text:
            return self._fallback.summarize(result)
        return Summary(text=text, source=SummarySource.CLAUDE)
