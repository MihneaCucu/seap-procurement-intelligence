"""Offline regression tests. No Ollama service or private data required."""

from dataclasses import replace
import importlib.util
import json
import os
from pathlib import Path
import unittest
from unittest.mock import Mock, patch

from rag.generation import OllamaGenerator, generate_lead
from rag.pipeline import ask


COMPARE = "Care a avut prețul mai mic pe top între DA40892403 și DA40953191?"
PRICE = "DA40892403 are un preț de vânzare cu 0,25 RON/top mai mic decât DA40953191."
REPLY = {"fact_id": "comparison.unit_price", "text": PRICE}


class GenerationTest(unittest.TestCase):
    def test_default_and_generated_paths_share_the_verified_result(self):
        local = ask(COMPARE)
        self.assertIsNone(local.generation)
        model = Mock(return_value=REPLY)
        result = ask(COMPARE, generate=model)
        self.assertEqual(result.answer, local.answer)
        self.assertEqual(result.retrieval, local.retrieval)
        self.assertEqual(result.generation.status, "generated")
        self.assertEqual(result.generation.text, PRICE)
        self.assertNotEqual(PRICE, local.answer.highlights[0].text)
        self.assertEqual(set(result.generation.evidence_ids), {"DA40892403.sicap", "DA40953191.sicap"})
        question, fact = model.call_args.args
        self.assertEqual(question, COMPARE)
        self.assertEqual(fact["diferență"], "cu 0,25 RON/top")
        self.assertNotIn("text", fact)
        self.assertNotIn("DA40737840", str(fact))

    def test_fail_closed_on_unavailable_model_or_invalid_prose(self):
        baseline = ask(COMPARE).answer
        bad_texts = [PRICE.replace("mic", "mare"), PRICE.replace("0,25", "0,26"),
                     PRICE.replace("vânzare", "catalog"), PRICE.replace("RON/top", "EUR/top"),
                     PRICE.replace("40953191", "40892403"), PRICE.replace("are", "nu are"),
                     PRICE + " Prețul include TVA.", PRICE + "\n[altă sursă](url)",
                     PRICE.replace("40892403", "TEMP").replace("40953191", "40892403").replace("TEMP", "40953191")]
        for reply in [None, [], {}, dict(REPLY, fact_id="other"), dict(REPLY, text=3), dict(REPLY, url="other"),
                      *(dict(REPLY, text=text) for text in bad_texts)]:
            with self.subTest(reply=reply):
                result = ask(COMPARE, generate=Mock(return_value=reply))
                self.assertEqual(result.generation.status, "rejected")
                self.assertFalse(result.generation.text or result.generation.evidence_ids)
                self.assertEqual(result.answer, baseline)
        for error in (TimeoutError(), ConnectionError(), RuntimeError()):
            result = ask(COMPARE, generate=Mock(side_effect=error))
            self.assertEqual(result.generation.status, "unavailable")
            self.assertEqual(result.answer, baseline)

    def test_no_generation_for_incomplete_or_uncited_answers(self):
        model = Mock()
        for question in ("Cât au costat tonerele la Brașov?", "Cât a costat DA40737840 pe top?", "",
                         "Care a avut prețul mai mic pe top?"):
            self.assertEqual(ask(question, generate=model).generation.status, "skipped")
        baseline = ask(COMPARE).answer
        for answer in (replace(baseline, evidence=()), replace(baseline, highlights=()), replace(baseline, facts=())):
            self.assertEqual(generate_lead(COMPARE, answer, model).status, "unsupported")
        model.assert_not_called()
        with self.assertRaises(ValueError):
            ask(COMPARE, generate=model, select_facts=model)

    def test_different_references_and_amounts_are_not_tied_to_the_pilot(self):
        from rag.answer import Answer, Evidence, Fact
        sources = ("DA11111111.sicap", "DA22222222.sicap")
        fact = Fact("comparison.unit_price", "DA22222222 are cel mai mare preț de vânzare afișat, "
                    "cu 1,70 RON/top mai mult decât DA11111111.", sources)
        evidence = tuple(Evidence(source, "https://example.org", frozenset()) for source in sources)
        answer = Answer("ok", "", facts=(fact,), highlights=(fact,), evidence=evidence)
        prose = "DA22222222 a avut un preț de vânzare mai mare cu 1,70 RON/top față de DA11111111."
        result = generate_lead("Unde a fost mai scump?", answer, Mock(return_value=dict(REPLY, text=prose)))
        self.assertEqual(result.text, prose)
        self.assertEqual(result.evidence_ids, sources)
        self.assertEqual(generate_lead("Unde?", answer, Mock(return_value=REPLY)).status, "rejected")

    def test_single_purchase_claims(self):
        for question, text in [
            ("Cât a fost totalul pentru DA40953191?", "DA40953191 are o valoare totală de 305 RON."),
            ("Cât costă un top la Târgoviște?", "DA40892403 are un preț de vânzare de 11,95 RON/top."),
            ("Care e prețul de catalog pentru DA40892403?", "DA40892403 indică un preț de catalog de 12,20 RON/top."),
            ("Câte topuri a cumpărat DGASPC Gorj?", "DA40953191 indică o cantitate oferită de 25 de topuri."),
        ]:
            with self.subTest(question=question):
                result = ask(question, generate=lambda q, f: {"fact_id": f["id"], "text": text})
                self.assertEqual(result.generation.text, text)
                self.assertEqual(result.generation.evidence_ids, result.answer.highlights[0].evidence_ids)
        result = ask("Câte topuri a cumpărat DGASPC Gorj?", generate=lambda q, f: {
            "fact_id": f["id"], "text": "DA40953191 a cumpărat 25 de topuri."})
        self.assertEqual(result.generation.status, "rejected")

    @patch("rag.generation.HTTPConnection")
    def test_ollama_chat_contract_and_invalid_responses(self, client):
        model = OllamaGenerator(port=11438, timeout=7)
        conn = client.return_value
        response = conn.getresponse.return_value.__enter__.return_value
        response.status = 200
        body = {"done": True, "message": {"content": json.dumps(REPLY)}}
        response.read.return_value = json.dumps(body).encode()
        self.assertEqual(ask(COMPARE, generate=model).generation.text, PRICE)
        client.assert_called_once_with("127.0.0.1", 11438, timeout=7)
        method, endpoint, data, _ = conn.request.call_args.args
        self.assertEqual((method, endpoint), ("POST", "/api/chat"))
        payload = json.loads(data)
        self.assertFalse(payload["stream"])
        self.assertEqual(payload["options"]["temperature"], 0)
        self.assertIn(COMPARE, json.loads(payload["messages"][1]["content"]).values())
        self.assertNotIn(PRICE, str(payload))
        conn.close.assert_called_once()
        for invalid in [b"{}", b"x" * 65537, b"not-json", b'{"done":false,"done":true}',
                        json.dumps(dict(body, done=False)).encode(), json.dumps(dict(body, done_reason="length")).encode(),
                        json.dumps(dict(body, message={"content": '{"text":"x","text":"y"}'})).encode()]:
            response.read.return_value = invalid
            self.assertEqual(ask(COMPARE, generate=model).generation.status, "rejected")
        response.status = 503
        self.assertEqual(ask(COMPARE, generate=model).generation.status, "unavailable")


@unittest.skipUnless(importlib.util.find_spec("streamlit"), "streamlit is not installed")
class GenerationScreenTest(unittest.TestCase):
    @patch.dict(os.environ, {"SEAP_GENERATE": "0"})
    @patch.object(OllamaGenerator, "__call__", return_value=REPLY)
    def test_toggle_on_rejection_and_back_to_default(self, model):
        from streamlit.testing.v1 import AppTest

        app = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=30).run()
        app.button[0].click().run()
        model.assert_not_called()
        baseline = app.code[0].value
        app.toggle[0].set_value(True).run()
        self.assertFalse(app.exception)
        self.assertIn(PRICE, [x.value for x in app.markdown])
        self.assertEqual(json.loads(app.code[0].value)["generation"]["status"], "generated")
        model.return_value = dict(REPLY, text="Nu afișa acest text.")
        app.button[0].click().run()
        self.assertEqual(json.loads(app.code[0].value)["generation"]["status"], "rejected")
        self.assertNotIn(model.return_value["text"], str(app.markdown) + app.code[0].value)
        app.toggle[0].set_value(False).run()
        self.assertEqual(app.code[0].value, baseline)
        self.assertFalse(app.exception)


@unittest.skipUnless(os.getenv("SEAP_TEST_OLLAMA") == "1", "opt-in local inference")
class LiveGenerationTest(unittest.TestCase):
    def test_demo_with_local_model(self):
        from rag.ollama_selector import DEFAULT_MODEL

        generator = OllamaGenerator(model=os.getenv("SEAP_OLLAMA_MODEL", DEFAULT_MODEL),
                                    port=int(os.getenv("SEAP_OLLAMA_PORT", "11434")))
        result = ask(COMPARE, generate=generator)
        self.assertEqual(result.answer, ask(COMPARE).answer)
        self.assertEqual(result.generation.status, "generated")
        self.assertIn("0,25 RON/top", result.generation.text)
        self.assertEqual(result.generation.evidence_ids, result.answer.highlights[0].evidence_ids)
        self.assertIn("80 de ori mai mare", result.generation.explanation)
        self.assertEqual(set(result.generation.explanation_sources), {item.id for item in result.answer.evidence})
        print(result.generation.text, result.generation.explanation)
