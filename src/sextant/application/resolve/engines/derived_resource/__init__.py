"""`derived_resource` engine for endpoint derivation (D02 §2's
`derived_resource` style, 2O design §2).

**The first style whose rows nobody declared.** Every other engine reads a
declaration and reports it: an annotation naming a path, a call naming an
address, a schema naming an operation. This one derives an HTTP API from an
interface that mentions no HTTP anywhere — Spring Data REST serves six routes
per exposed repository plus one per query method, and the module contains no
controller, no mapping annotation and no string that is a URL. The rule-table
shape is why this is not `annotation_driven` with `members:`: that style reads
a path and a verb OFF each member, while here the table is fixed BY FRAMEWORK
RULE per repository and only its CONDITIONS are read from the code.

**Which makes the precondition the whole safety property.** A rule of the form
*if the framework is present, these routes exist* derives nothing at all
without its antecedent — otherwise every plain Spring Data JPA module in every
analysed repository is reported as serving a REST API nobody wrote. The gate is
`resolve/base/dependencies.py` (`detect.coordinates`, ruling R9), applied before this
module is called, and its docstring states why it is not a deployment check and
why an unanswerable gate SKIPS rather than derives. Everything below is what
the framework does once the antecedent holds, verified live and recorded in
`scripts/probes/cp2_data_rest.md`.

**What the checkpoint changed about this engine** (CP-2, run live against
Boot 4.0.1 / spring-data-rest 5.0.1):

* **Which repositories are exposed is CONFIGURABLE**, and the spec did not say
  so. `spring.data.rest.detection-strategy` selects between four rules, and
  under `annotated` the un-annotated repositories this whole style exists to
  surface serve NOTHING. The default exposes every PUBLIC repository honouring
  `exported = false` — a package-private repository is exposed by no strategy
  but `all`, so an interface's own visibility is part of the rule, not a
  detail. Reading this key is not optional politeness: deriving the default
  route set for a module configured `annotated` would publish routes that do
  not exist.
* **Pluralization is NOT conditional on a second coordinate.**
  `spring-data-rest-core` depends on `org.atteo:evo-inflector` at compile
  scope, non-optionally, and an application without it dies at runtime rather
  than falling back to the unpluralized name. So a working Data REST
  application always pluralizes, and `domain/pluralize.py` is applied whenever
  the gate passes. (Checking for the coordinate as well would be actively
  wrong on Maven, whose recorded coordinates carry no transitives (F1 resolved
  inheritance, not mediation): a transitive evo-inflector would be absent from
  them, and the engine would derive `/order` — a path nobody serves.)
* **Item routes honour which CRUD interface is extended.** Since Spring Data 3
  `PagingAndSortingRepository` no longer extends `CrudRepository`, and a
  repository extending only it serves a collection GET and nothing else — not
  even an item GET. The catalog carries which CRUD methods each contract
  has; this module composes the table from them.
* **`@RestResource(exported = false)` on a CRUD method takes its routes away**
  (OI-613): `_serves` picks the one method Spring asks for each operation.
* **A declared method is a search route only if it is not a CRUD method.** An
  override of `findAll(Pageable)` gets no `/search/` route (observed 404).

**Where the entity type comes from, and the one shape it refuses.** The
collection path is the pluralized, first-character-uncapitalized simple name of
the ENTITY, which lives only in capability 9.14's `generic_interfaces` —
`interfaces` erases `CrudRepository<Order, Long>` to a bare symbol. A shared
base passes type VARIABLES through (`BaseRepository<T, P, ID> extends
CrudRepository<T, ID>`), so `_reach` puts each interface's written arguments in
place of the type parameters of the interface it extends, by name.

**Chains through other jars are the other stated boundary** (2O design §2a):
the closure walk crosses interfaces DECLARED IN THIS MODULE only, because a
base repository shipped in a dependency has no facts here to walk.
"""

from sextant.application.resolve.engines.derived_resource.engine import ENGINE, gaps, run

# The names modules outside this package import (structure refactor, Global Constraints).
__all__ = ["ENGINE", "gaps", "run"]
