"""Claude's marking, with a stand-in for the API: nothing is sent and nothing is paid for."""

import json
from types import SimpleNamespace

import pandas as pd
import pytest

from foodswap import judge
from foodswap.schema import Requirement

LONG_INGREDIENTS = "whole grain oats, " * 40 + "peanut flour"
ROWS = [Requirement("allergen", "peanuts", "absent"), Requirement("nutrient", "sugars", "less", must=False)]


def product(**values):
    base = {"name": "Toasted Oats", "brand": "Kroger", "comparison_category": "en:breakfast-cereals",
            "ingredients_text": LONG_INGREDIENTS, "allergen_tags": ["en:peanuts"], "trace_tags": [], "basis": "g",
            "energy_kcal": 380.0, "fat": 6.0, "saturated_fat": 1.0, "carbohydrates": 70.0, "sugars": 2.4,
            "fiber": 10.0, "proteins": 12.0, "sodium": 0.5}
    return pd.Series({**base, **values})


def name_of(tag):
    return tag.split(":")[-1].replace("-", " ").capitalize()


def test_a_record_shows_the_whole_ingredient_list_and_the_label_numbers():
    text = judge.record(product(), name_of)
    assert LONG_INGREDIENTS in text  # never cut off
    assert "Allergens declared: peanuts" in text and "May contain: none listed" in text
    assert "sugar 2.4 g" in text and "sodium 500 mg" in text and "Category: Breakfast cereals" in text


def test_the_request_is_written_out_for_the_original_product():
    assert judge.request_words(ROWS) == "Must: no peanuts. Should: less sugar than the original."
    assert judge.request_words([]) == "Must: nothing. Should: nothing."


def test_bodies_never_name_a_method_and_keys_are_stable():
    original, suggested = judge.record(product(name="Cheerios"), name_of), judge.record(product(), name_of)
    mark = judge.mark_body(ROWS, original, suggested)
    duel = judge.duel_body("Allergy parent.", ROWS, original, [suggested], [])
    for text in [mark["messages"][0]["content"], duel["messages"][0]["content"]]:
        assert not any(word in text.lower() for word in ["ours", "most similar", "best numbers", "store search"])
    assert "LIST B:\n(no products)" in duel["messages"][0]["content"]
    assert judge.key(mark) == judge.key(judge.mark_body(ROWS, original, suggested))
    assert judge.key(mark) != judge.key(judge.mark_body(ROWS[:1], original, suggested))
    assert mark["model"] == "claude-sonnet-5-5" and mark["output_config"]["effort"] == "low"


def test_the_fingerprint_follows_the_marking_instructions(monkeypatch):
    before = judge.prompts_fingerprint()
    monkeypatch.setattr(judge, "MARK_SYSTEM", judge.MARK_SYSTEM + " Be strict.")
    assert judge.prompts_fingerprint() != before


def test_env_file_fills_in_without_overriding(tmp_path, monkeypatch):
    env = tmp_path / ".env"
    env.write_text("# a comment\nANTHROPIC_API_KEY='from-file'\nOTHER=1\n")
    monkeypatch.setenv("OTHER", "already set")
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    judge.load_env(env)
    import os

    assert os.environ["ANTHROPIC_API_KEY"] == "from-file" and os.environ["OTHER"] == "already set"


def test_cost_counts_every_kind_of_token():
    usage = {"input_tokens": 1_000_000, "output_tokens": 100_000, "cache_creation_input_tokens": 0,
             "cache_read_input_tokens": 1_000_000}
    assert judge.cost(usage) == pytest.approx(2.00 + 1.00 + 0.10)


class FakeAPI:
    """Answers every mark with swap 2 and every duel with A; can be told to fail or refuse some requests."""

    def __init__(self, fail=(), refuse=()):
        self.fail, self.refuse, self.sent = set(fail), set(refuse), []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))
        self.messages = SimpleNamespace(count_tokens=lambda **kw: SimpleNamespace(input_tokens=700))

    def create(self, **request):
        text = request["messages"][0]["content"]
        self.sent.append(text)
        if any(f in text for f in self.fail):
            raise ConnectionError("network down")
        refused = any(r in text for r in self.refuse)
        answer = {"choice": "A", "reason": "fewer problems"} if "LIST A" in text else \
            {"swap": 2, "must": "no", "quote": "", "reason": "same kind"}
        usage = SimpleNamespace(input_tokens=700, output_tokens=200, cache_creation_input_tokens=0,
                                cache_read_input_tokens=0)
        return SimpleNamespace(model="claude-sonnet-5-5", stop_reason="refusal" if refused else "end_turn", usage=usage,
                               content=[SimpleNamespace(type="text", text="" if refused else json.dumps(answer))])


def items(names):
    original = judge.record(product(name="Cheerios"), name_of)
    found = []
    for name in names:
        body = judge.mark_body(ROWS, original, judge.record(product(name=name), name_of))
        found.append({"key": judge.key(body), "kind": "mark", "qid": "q1", "code": name, "role": "result", "body": body})
    return found


def test_run_records_answers_and_a_rerun_asks_only_for_what_is_missing(tmp_path, monkeypatch):
    path = tmp_path / "answers.jsonl"
    api = FakeAPI(fail=["Name: Broken"], refuse=["Name: Refused"])
    monkeypatch.setattr(judge, "client", lambda: api)
    queue = items(["Oats", "Rings", "Broken", "Refused"])
    judge.run(queue, path, yes=True)
    assert {a["code"] for a in judge.done(path).values()} == {"Oats", "Rings"}  # failures and refusals aren't answers
    assert "network down" in path.with_suffix(".errors.jsonl").read_text()
    api.fail, api.refuse, api.sent = set(), set(), []
    judge.run(queue, path, yes=True)
    assert len(api.sent) == 2  # only the two that had no answer were asked again
    table = judge.answers_table(path)
    assert len(table) == 4 and table.cost.sum() == pytest.approx(4 * (700 * 2 + 200 * 10) / 1e6)


def test_two_records_that_read_the_same_each_get_an_answer(tmp_path, monkeypatch):
    path = tmp_path / "answers.jsonl"
    monkeypatch.setattr(judge, "client", lambda: FakeAPI())
    queue = items(["Oats", "Oats"])
    queue[1]["code"] = "Oats, another pack size"  # same text, so same key, but another product in the lists
    assert queue[0]["key"] == queue[1]["key"]
    judge.run(queue, path, yes=True)
    assert set(judge.answers_table(path).code) == {"Oats", "Oats, another pack size"}


def test_nothing_is_sent_without_a_yes(tmp_path, monkeypatch):
    api = FakeAPI()
    monkeypatch.setattr(judge, "client", lambda: api)
    monkeypatch.setattr("builtins.input", lambda prompt: "n")
    with pytest.raises(SystemExit, match="Nothing sent"):
        judge.run(items(["Oats"]), tmp_path / "answers.jsonl")
    assert api.sent == []
