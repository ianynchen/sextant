"""At most 800 code lines per file, with 500 the target (GUIDELINES §8, structure refactor).

A code line holds code: blank lines, comments and docstrings do not count, and Java counts in
the same way (`scripts/code_lines.py`). Every production file is measured, Python under
`src/sextant/` and Java under `extractor-jvm/src/main/java/`.

A ratchet: a file over 800 is in `HARD`, and one of 501 to 800 in `TARGET`, each with its size
today. A listed file may shrink and never grow, and a file that falls under its band must leave
the list, so the next split cannot let it grow back.
"""

from ratchet import REPO, code_lines, ratchet

_NOT_YET = "not yet split (structure refactor)"

HARD: dict[str, int] = {
    "src/sextant/application/resolve/engines/fluent.py": 4070,
    "src/sextant/ingress/extract/python/calls.py": 2858,
    "src/sextant/egress/render/document.py": 2233,
    "src/sextant/application/resolve/shapes/chains.py": 2059,
    "src/sextant/ingress/catalogs/yaml_source.py": 1959,
    "src/sextant/ingress/extract/python/libraries.py": 1882,
    "src/sextant/storage/duckdb/workspace.py": 1715,
    "src/sextant/application/resolve/engines/config_join.py": 1630,
    "src/sextant/application/resolve/engines/combinator.py": 1478,
    "src/sextant/application/resolve/shapes/mounts.py": 1459,
    "src/sextant/api.py": 1294,
    "src/sextant/application/resolve/engines/scheduled_chain.py": 1267,
    "src/sextant/application/resolve/engines/single_call.py": 1201,
    "src/sextant/application/resolve/bean_conditions.py": 1141,
    "src/sextant/application/resolve/engines/annotation_driven.py": 1113,
    "src/sextant/application/resolve/request_requirements.py": 1110,
    "src/sextant/ingress/extract/python/structure.py": 1108,
    "extractor-jvm/src/main/java/dev/sextant/extractor/MethodFlow.java": 1013,
    "src/sextant/application/resolve/shapes/client_base.py": 963,
    "src/sextant/application/resolve/shapes/arguments.py": 917,
    "src/sextant/application/resolve/receiver_binding.py": 882,
    "src/sextant/ingress/detect/maven.py": 836,
    "extractor-jvm/src/main/java/dev/sextant/extractor/ClassScanner.java": 808,
}

TARGET: dict[str, tuple[int, str]] = {
    "src/sextant/application/resolve/shapes/expansion.py": (771, _NOT_YET),
    "src/sextant/application/resolve/values.py": (754, _NOT_YET),
    "src/sextant/application/resolve/shapes/model_fields.py": (717, _NOT_YET),
    "src/sextant/ingress/extract/python/imports.py": (678, _NOT_YET),
    "src/sextant/ingress/extract/python/project.py": (579, _NOT_YET),
    "src/sextant/ingress/detect/python.py": (571, _NOT_YET),
    "src/sextant/application/resolve/engines/supertype_derived.py": (564, _NOT_YET),
    "src/sextant/application/resolve/dispatch_registrations.py": (547, _NOT_YET),
    "src/sextant/application/resolve/path_prefix.py": (538, _NOT_YET),
    "src/sextant/ingress/detect/gradle.py": (523, _NOT_YET),
    "src/sextant/application/resolve/beans.py": (505, _NOT_YET),
    "src/sextant/ingress/extract/python/typing_rules.py": (503, _NOT_YET),
}


def _sizes() -> dict[str, int]:
    files = [
        *(REPO / "src" / "sextant").rglob("*.py"),
        *(REPO / "extractor-jvm" / "src" / "main" / "java").rglob("*.java"),
    ]
    return {path.relative_to(REPO).as_posix(): code_lines.code_lines(path) for path in files}


def test_no_file_grows_past_its_listed_size():
    sizes = _sizes()

    assert (
        ratchet(sizes, HARD, 800)
        + ratchet(sizes, {name: most for name, (most, _) in TARGET.items()}, 500, upper=800)
        == []
    )


def test_every_target_entry_says_why_it_is_kept():
    assert [name for name, (_, reason) in TARGET.items() if not reason.strip()] == []


def _file_of(tmp_path, count: int):
    path = tmp_path / "big.py"
    path.write_text('"""A docstring."""\n\n' + "".join(f"x{n} = {n}  # c\n" for n in range(count)))
    return {"big.py": code_lines.code_lines(path)}


def test_a_file_at_801_code_lines_that_is_not_listed_fails(tmp_path):
    assert ratchet(_file_of(tmp_path, 801), {}, 800) == [
        "big.py: 801 code lines, over 800, and not listed"
    ]


def test_a_file_at_500_code_lines_passes(tmp_path):
    sizes = _file_of(tmp_path, 500)

    assert ratchet(sizes, {}, 800) + ratchet(sizes, {}, 500, upper=800) == []
