"""Optional OpenAI Responses API adapter for choosing the focus of an answer."""

from collections.abc import Sequence
import json
from urllib.error import URLError
from urllib.request import Request, urlopen

from .answer import Fact


class OpenAIFactSelector:
    def __init__(self, *, api_key: str, model: str, timeout: float = 10) -> None:
        self.api_key = api_key
        self.model = model
        self.timeout = timeout

    def __call__(self, question: str, facts: tuple[Fact, ...]) -> Sequence[str]:
        payload = {
            "model": self.model,
            "store": False,
            "instructions": (
                "Select the fact IDs that best answer the user's Romanian procurement question. "
                "Order them by relevance. The app will render the facts and references verbatim. "
                "Ask for no new fields and use only IDs from the provided facts."
            ),
            "input": json.dumps({
                "question": question,
                "facts": [{"id": fact.id, "text": fact.text} for fact in facts],
            }, ensure_ascii=False),
            "text": {"format": {
                "type": "json_schema",
                "name": "procurement_fact_selection",
                "strict": True,
                "schema": {
                    "type": "object",
                    "properties": {"fact_ids": {"type": "array", "items": {"type": "string"}}},
                    "required": ["fact_ids"],
                    "additionalProperties": False,
                },
            }},
        }
        request = Request(
            "https://api.openai.com/v1/responses",
            data=json.dumps(payload).encode(),
            headers={"Authorization": f"Bearer {self.api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urlopen(request, timeout=self.timeout) as response:
                parsed = json.load(response)
            if parsed["status"] != "completed":
                raise ValueError("Răspunsul API este incomplet.")
            for item in parsed["output"]:
                if item["type"] == "message":
                    for content in item["content"]:
                        if content["type"] == "output_text":
                            selection = json.loads(content["text"])
                            if not isinstance(selection, dict) or set(selection) != {"fact_ids"}:
                                raise ValueError("Răspunsul conține câmpuri nepermise.")
                            return selection["fact_ids"]
        except (URLError, TimeoutError, ValueError, KeyError, TypeError) as error:
            raise RuntimeError("Serviciul de generare nu a furnizat o selecție validă.") from error
        raise RuntimeError("Serviciul de generare nu a furnizat o selecție validă.")
