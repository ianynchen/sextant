"""One run of the resolver (`resolve/base/run.py`): what it keeps, and until when."""

from pathlib import Path

from resolving import stating
from test_effective_calls import CALLER, _bound, _method_symbol, _workspace
from test_receiver_binding import _A, _SESSION, _facts, _site

from sextant.application.resolve.base.effective_calls import bound_positions
from sextant.application.resolve.base.run import Resolve
from sextant.application.resolve.passes.call_edges import record_call_edges
from sextant.application.resolve.passes.receiver_binding import bind_until_settled
from sextant.application.resolve.passes.return_flow import record_return_flows
from sextant.application.resolve.values import (
    SHADOW_LEAVES_OUT,
    shared_index,
    value_index,
)
from sextant.application.resolve.values.hand_offs import stated_hand_offs
from sextant.application.resolve.values.statements import StatedReturns
from sextant.domain.facts import CallSiteFact, CallTarget
from sextant.storage.duckdb.workspace import DuckDbWorkspace


class _Counting:
    """A builder that counts how often a run asks it to build."""

    def __init__(self) -> None:
        self.calls = 0

    def __call__(self, resolve: Resolve) -> list[int]:
        self.calls += 1
        return [self.calls]


def test_kept_is_built_once(tmp_path: Path):
    build = _Counting()
    run = Resolve(DuckDbWorkspace(tmp_path / "w.duckdb"))

    assert run.kept(build) is run.kept(build)
    assert build.calls == 1


def test_a_changed_binding_drops_what_is_kept(tmp_path: Path):
    build = _Counting()
    run = Resolve(DuckDbWorkspace(tmp_path / "w.duckdb"))
    run.kept(build)

    run.bindings_changed()

    assert run.kept(build) == [2]


def test_two_runs_share_nothing(tmp_path: Path):
    build = _Counting()
    workspace = DuckDbWorkspace(tmp_path / "w.duckdb")

    assert Resolve(workspace).kept(build) == [1]
    assert Resolve(workspace).kept(build) == [2]


def test_the_owners_asked_for_before_the_binding_do_not_survive_it(tmp_path: Path):
    """The walk the binding runs on asks for the owners while `bound_receivers` is still
    empty (`CallSites.bound_owners`): once the binding writes its rows and says so, the
    owners are read again."""
    unowned = [
        CallSiteFact(
            document_id="doc_1",
            caller=CALLER,
            target=CallTarget(name="get", descriptor="(...)V"),
            invoke_kind="virtual",
            ordinal=ordinal,
            receiver=7,
        )
        for ordinal in (0, 1, 2)
    ]
    workspace = _workspace(tmp_path, [_method_symbol(CALLER), *unowned])
    run = Resolve(workspace)
    assert bound_positions(run) == {}

    workspace.derive(
        "bound_receivers_insert",
        rows=[
            _bound(0, "x/A#", "narrowed", 0),
            _bound(1, "x/B#", "narrowed", 0),
            _bound(0, "x/A#", "partial", 1),
            _bound(1, None, "unresolved", 1),
            _bound(0, "x/A#", "narrowed", 2),
            _bound(0, "x/B#", "narrowed", 2),
        ],
    )
    run.bindings_changed()

    assert bound_positions(run) == {"x/A#": [0, 1, 2], "x/B#": [0, 2]}


def test_one_index_for_every_asker_of_a_run(tmp_path: Path):
    run = Resolve(DuckDbWorkspace(tmp_path / "w.duckdb"))

    assert shared_index(run) is shared_index(run)


def test_the_index_is_built_from_the_run_s_catalogs(tmp_path: Path):
    """What the first catalog states is the shared index's."""
    stated = stating(not_hand_offs=("kotlin/jvm/internal/Intrinsics#",))
    run = Resolve(DuckDbWorkspace(tmp_path / "w.duckdb"), [stated])

    assert shared_index(run).code.stated.not_hand_offs == {"kotlin/jvm/internal/Intrinsics#"}


def test_an_index_states_what_its_catalogs_state_less_what_it_leaves_out(tmp_path: Path):
    """What the catalogs state is read by the folds of each index's code: the receiver
    binding's states every hand-off the shared one does (OI-621), the shadow run's no call that
    hands back an argument."""
    effect = {"owner": "a/B#", "method": "keep", "descriptor": "(Ljava/lang/Object;)V", "arg": 0}
    returned = {"owner": "a/B#", "method": "same", "form": "returns", "arg": 0}
    stated = stating(hand_off_effects=(effect,), returns_arguments=(returned,))
    run = Resolve(DuckDbWorkspace(tmp_path / "w.duckdb"), [stated])
    indexes = {
        "shared": shared_index(run),
        "binding": value_index(run),
        "shadow": value_index(run, SHADOW_LEAVES_OUT),
    }

    handed = {("a/B#", "keep", "(Ljava/lang/Object;)V", 0)}
    returns = {("a/B#", "same"): ("returns", 0)}
    assert {
        name: (stated_hand_offs(index.code), index.code.fold(StatedReturns).by_call)
        for name, index in indexes.items()
    } == {
        "shared": (handed, returns),
        "binding": (handed, returns),
        "shadow": (handed, {}),
    }


def test_an_index_of_a_run_with_no_catalog_states_nothing(tmp_path: Path):
    """A run with no catalog: each of the three indexes states no hand-off and no call."""
    run = Resolve(DuckDbWorkspace(tmp_path / "w.duckdb"), [])
    indexes = {
        "shared": shared_index(run),
        "binding": value_index(run),
        "shadow": value_index(run, SHADOW_LEAVES_OUT),
    }

    assert {
        name: (stated_hand_offs(index.code), index.code.fold(StatedReturns).by_call)
        for name, index in indexes.items()
    } == {"shared": (set(), {}), "binding": (set(), {}), "shadow": (set(), {})}


def test_the_index_asked_for_before_the_binding_does_not_survive_it(tmp_path: Path):
    """`h` is what `make` returns, which the scanner does not type: the binding gives the
    call its owner, and an index built before it holds none."""
    facts = _facts(
        tmp_path,
        {
            "a.py": _A,
            "b.py": "from app.a import Session\n"
            "def make():\n"
            "    return Session()\n"
            "def f():\n"
            "    h = make()\n"
            "    h.get('/e')\n",
        },
    )
    workspace = DuckDbWorkspace(tmp_path / "ws.duckdb")
    workspace.load_facts(facts)
    workspace.derive("bound_receivers_reset")
    record_return_flows(workspace)
    record_call_edges(workspace)
    run = Resolve(workspace)
    site = _site(workspace, "app/b#f(sig_dd69782a).", "get")
    assert site not in shared_index(run).calls.bound_owners

    bind_until_settled(run)

    assert shared_index(run).calls.bound_owners[site] == _SESSION
