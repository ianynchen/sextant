"""Texts decoded together: what each is, and what equal parts of them share."""

import json

from sextant.domain.json_texts import decoded


def test_each_text_is_what_json_makes_of_it():
    texts = ['{"a": [1, null, "x, y"]}', "null", '"]"', "[]", "3.5", '{"\\u00e9": true}']
    assert decoded(texts) == {text: json.loads(text) for text in texts}
    assert list(decoded(iter(texts))) == texts
    assert decoded([]) == {}


def test_equal_keys_are_one_object_and_equal_texts_one_value():
    first, second = decoded(['{"kind": 1}', '{"kind": 2}', '{"kind": 1}']).values()
    assert next(iter(first)) is next(iter(second))
