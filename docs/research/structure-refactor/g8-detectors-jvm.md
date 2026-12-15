# G8 map: Maven and Gradle detectors, Java extractor (MethodFlow, ClassScanner)

Method: code lines from `loc.py` (Python) and a comment/blank-stripping counter for Java
(`/private/tmp/claude-501/-Users-yining-programming-ai-sextant/aa20223c-baf4-4e27-b3f8-a38dc11144ef/scratchpad/jloc.py`).
Java totals match the brief: MethodFlow 1013, ClassScanner 808. All figures are estimates (+/- 10%).

---------------------------------------------------------------------------------------------------
## 1. `src/sextant/ingress/detect/maven.py`

### Size
836 code lines (1553 physical). `MavenDetector` is 1338 physical lines but about 640 code lines; the rest
is docstrings. About 93 code lines sit above the class (imports, constants, 10 helper functions).
Largest methods (code lines): `_module_of` 57, `_managed_versions` 50, `_ask_maven` 48, `_resolved_dependencies` 43,
`_classpath_entries` 43, `_sibling_roots` 34, `_reactor_modules` 34, `_walk` 33, `_inherited_model` 31.
**Key fact: `MavenDetector` has no state.** There is no `__init__` and no `self._x`. Every method is a
`@staticmethod` that calls its siblings as `MavenDetector._x(...)`. So the class is a namespace, and the
"core that keeps state" is empty. The split is a move of static functions into module-level functions.
No memo, budget or depth exists to keep in scope.

### Jobs
| # | Job (one sentence) | Members (code lines) |
|---|---|---|
| J1 | Reads one POM file as XML, with `${...}` interpolation. | `_POM_NS`, `_MAIN_CLASS`, `_PLACEHOLDER`, `_MAX_INTERPOLATION_PASSES`, `_text_of` 5, `_coordinate_of` 4, `_coordinates_of` 7, `_parsed_pom` 7, `_interpolated` 10, `_text` 8, `_properties` 10 |
| J2 | Finds a POM in the local Maven repository. | `_repository_layout` 3, `_local_repository_archive` 2, `_local_repository_pom` 2 |
| J3 | Builds the inherited model (properties, managed versions, declared versions) of a POM. | `_MAX_INHERITANCE_DEPTH`, `_IMPORT_SCOPE`, `_parent_pom` 29, `_inherited_model` 31, `_managed_versions` 50, `_project_properties` 18, `_declared_versions` 7, `_declared_release` 24, `_release_number` 11 |
| J4 | Turns a module's dependencies into library roots. | `_ResolvedClasspath` 5, `_no_version_reason` 11, `_library_roots` 26, `_dependency_versions` 19, `_non_default_type` 4, `_resolved_dependencies` 43 |
| J5 | Finds the sibling modules of a reactor. | `_reactor_root` 23, `_reactor_modules` 34, `_sibling_roots` 34 |
| J6 | Runs `mvn` to write the classpath file. | `_OFFLINE_REFUSAL_SUBSTRING`, `_CLASSPATH_FILE`, `_MAVEN_TIMEOUT_SECONDS`, `_ask_maven` 48, `_declares_dependencies` 9, `_run_maven` 15, `_maven_reason` 22, `_invocation_root` 16, `_leaf_dirs` 18 |
| J7 | Reads the classpath file `mvn` wrote. | `_classpath_is_current` 7, `_poms_read` 16, `_from_maven` 17, `_classpath_entries` 43, `_sibling_root_of` 13 |
| J8 | Shapes one POM into a `ModuleModel` and walks aggregators. | `accepts`, `detect`, `_walk` 33, `_parse_pom` 7, `_module_of` 57, `_notes` 8, `_source_roots` 21, `_classify` 7, `_packaging` 4, `_GRADLE_BUILD_FILES`, `_GRADLE_COEXISTENCE_NOTE`, `_NON_SOURCE_DIRECTORIES`, `_SCHEMA_DIRECTORIES`, `_SCHEMA_ROOT_PATHS` |

No rest: every definition fits a job.

### Who calls whom (direction, no cycles between modules)
`J8 -> {J4, J5, J7, J3-via-J4}`; `J8.detect -> J6`; `J6 -> {J7, J5(_reactor_root), J3(_declares_dependencies uses _inherited_model)}`;
`J7 -> {J3(_parent_pom), J1}`; `J4 -> {J3, J2, J1}`; `J5 -> {J3(_parent_pom), J1}`; `J3 -> {J2, J1}`; `J2 -> J1`.
One real cycle exists **inside J3**: `_inherited_model <-> _managed_versions` (a BOM import recurses into the
inherited model). `_parent_pom` is called by J3, J5 and J7 but calls nothing in the class. The proposal keeps
`_inherited_model` and `_managed_versions` in one module, so the cycle stays inside one file.
Layering that results: `pom -> model -> {libraries, reactor, classpath} -> run -> maven.py`.

### Proposed modules (all in `src/sextant/ingress/detect/`)
| Path | One-sentence job | Moves | Est. code |
|---|---|---|---|
| `maven_pom.py` | Reads one POM as XML and interpolates its placeholders. | J1 and J2 | ~110 |
| `maven_model.py` | Builds the inherited property, managed-version and declared-version model of a POM. | J3 | ~210 |
| `maven_libraries.py` | Turns a module's dependencies into library roots. | J4 | ~130 |
| `maven_reactor.py` | Finds the root and the sibling modules of a reactor. | J5 | ~100 |
| `maven_classpath.py` | Reads the classpath file that `mvn` wrote. | J7 | ~120 |
| `maven_run.py` | Runs `mvn` and reports why it failed. | J6 | ~190 |
| `maven.py` (kept) | Detects one Maven module and walks aggregators. | J8; `MavenDetector` stays a thin class (`accepts`, `detect`, `_walk`, `_parse_pom`, `_module_of`, `_notes`) | ~230 |

Largest: `maven_run.py` ~190. All are far below 500. Total about 1090 vs 836 now, because each file needs its
own imports and the constants move with their user; the sum still drops once repeated blank lines are not counted.
Functions become public module functions (no leading `_`) when they cross a module: `parent_pom`, `inherited_model`,
`reactor_root`, `reactor_modules`, `sibling_roots`, `classpath_entries`, `classpath_is_current`, `from_maven`,
`ask_maven`, `library_roots`, `resolved_dependencies`, `text_of`, `parsed_pom`, `interpolated`.

### Import cycles
None, given the layering above. The only risk is putting `_parent_pom` into `maven_reactor.py` (J3 would then
import J5, which imports J3). So `_parent_pom` goes into `maven_model.py`, and `maven_reactor.py` imports it.

### Risks
- **Private names that cross modules:** about 14 (listed above); all become public in the new module.
- **Tests that import private names:** `tests/ingress/test_maven_detector.py` uses `MavenDetector._maven_reason`
  (3 calls) and patches `maven_module.shutil.which` (8) and `maven_module.subprocess.run` (6). Those patch the
  global `shutil`/`subprocess` module objects, so they keep working only if `maven.py` still has
  `import shutil, subprocess`. Keep both imports in `maven.py`, or edit the tests to patch `subprocess` directly.
  Fix for `_maven_reason`: leave a one-line static on the class, or edit the 3 test calls to
  `maven_run.maven_reason`. `tests/cli/test_app.py` patches `MavenDetector.detect` (3): stays valid.
- **`scripts/guard_check.py` anchors in maven.py:** 5 (lines 1131, 1145, 1158, 1171, 1184). The `find` strings
  carry the 8-space method indent and call `MavenDetector._classpath_entries(...)`. Each moves with its code to
  the new path and loses 4 spaces of indent. Re-point `path=` and `find=` in the same commit as the move.
- **Docs:** `docs/components/M02-detector.md:96` names `gradle.py` only. `docs/open-issues.md:1900` names
  `maven.py::_interpolated` (a history note; leave as written). `tests/fixture_stub.py` names `MavenDetector` in prose.
- `scripts/field_check.py` mentions `MavenDetector`; check it does not import a private name (grep found none).

### Not a pure move
None. (`MavenDetector._x` call sites turn into function calls, which has no behaviour effect.)

### Order
1. `maven_pom.py` (J1 + J2). Leaf, no dependants beyond the class. Update guard anchors if any fall here.
2. `maven_model.py` (J3).
3. `maven_libraries.py` (J4) and `maven_reactor.py` (J5). Independent of each other; one commit each.
4. `maven_classpath.py` (J7), then `maven_run.py` (J6). Update the 5 guard anchors with these two commits.
5. Trim `MavenDetector` to the J8 members. Suite and `guard_check.py` pass after every commit.

---------------------------------------------------------------------------------------------------
## 2. `src/sextant/ingress/detect/gradle.py`

### Size
523 code lines (1008 physical). `GradleDetector` is 660 physical lines, about 330 code lines. Over the 500
target by 23; well under the 800 hard limit. A split is optional by the hard rule and wanted by the target.
Largest: `_module_of` 67, `_sibling_roots` 44, `_assemble` 42, `_library_roots` 41, `_repository_model` 29,
`_identity` 28, `_run_once` 21, `_invoke` 20.
`GradleDetector` is also stateless (all static, no `self._x`). Constants before the class: about 80 code lines.

### Jobs
| # | Job | Members (code lines) |
|---|---|---|
| G1 | Builds the `gradle` command line and runs it once. | `_SETTINGS_FILES`, `_SINGLE_MODULE_BUILD_FILES`, `_INIT_SCRIPT_RESOURCE`, `_WRAPPER_FALLBACK_NOTE`, `_init_script` 5, `_compose_argv` 17, `_gradle_command` 12, `_run_once` 21, `_WRAPPER_BOOTSTRAP_SUBSTRINGS` |
| G2 | Classifies a Gradle build failure. | `_OFFLINE_REFUSAL_SUBSTRING`, `_OFFLINE_PLUGIN_REFUSAL_SUBSTRING`, `_BUILD_FAILURE_BANNERS`, `_FAILED_TASK`, `_OFFLINE_PARTS_NOTE`, `_distribution_absent_message` 9, `_is_distribution_absent` 4, `_is_offline_refusal` 2, `_failures_by_project` 14 |
| G3 | Reads the JSON the init script wrote. | `_read_json` 12, `_clear` 6, `_assemble` 42, `_project_file_name` 2, `_partial` 11, `_invoke` 20 (retry order) |
| G4 | Shapes one Gradle project into a `ModuleModel`. | `_Identity` 6, `_identity` 28, `_languages` 11, `_sibling_roots` 44, `_dependency_versions` 10, `_schema_roots` 14, `_classify` 5, `_library_roots` 41, `_module_of` 67, `_records_by_path` 5 |
| G5 | Builds the repository model and its notes. | `accepts`, `detect`, `_repository_model` 29, `_composite_build_notes` 6, `_project_jars_notes` 13, `_root_sources_notes` 10, `_root_not_built_notes` 6, `_COMPOSITE_BUILD_NOTE_PREFIX`, `MissingInitScriptError` |

### Who calls whom
`G5.detect -> G1(_gradle_command), G3(_invoke)`; `G3(_invoke) -> G1(_run_once), G2, G3(_assemble)`;
`G5._repository_model -> G4(_module_of), G3(_records_by_path)`; `G4._module_of -> G4 only`. No cycles.

### Proposed modules
| Path | One-sentence job | Moves | Est. code |
|---|---|---|---|
| `gradle_model.py` | Shapes one Gradle project into a `ModuleModel`. | G4 (including `_records_by_path`) | ~260 |
| `gradle_build.py` | Reads the build outcome and classifies its failures. | G2 and the pure parts of G3 (`_read_json`, `_clear`, `_assemble`, `_failures_by_project`, `_project_file_name`, `_compose_argv`, `_init_script`, `_distribution_absent_message`) | ~190 |
| `gradle.py` (kept) | Runs Gradle once and builds the repository model. | `GradleDetector` with `accepts`, `detect`, `_repository_model`, `_gradle_command`, `_invoke`, `_partial`, `_run_once`, notes, `MissingInitScriptError` | ~190 |

Largest: `gradle_model.py` ~260. Stays at three files because two are enough to go under 500.

### Import cycles
None: `gradle.py -> {gradle_build, gradle_model}`, and neither of those imports `gradle.py`.

### Risks
- **Tests patch the class:** `setattr(GradleDetector, "_run_once", staticmethod(fake))` (19 uses in
  `tests/ingress/test_gradle_detector.py`) works only if `_invoke` calls `GradleDetector._run_once` through
  the class. So `_invoke` and `_run_once` stay on `GradleDetector` (that is why they are not moved). `_partial`
  stays with `_invoke`.
- **Tests that call private names:** `GradleDetector._module_of` (41 calls), `_repository_model` (6), `_gradle_command`
  (3); `gradle_module._assemble`, `_failures_by_project`, `_init_script`, `_is_distribution_absent`,
  `_project_file_name`, `_read_json`, `_records_by_path`, `_OFFLINE_REFUSAL_SUBSTRING`, and
  `from ... gradle import _compose_argv, _distribution_absent_message`. Three e2e tests import
  `_OFFLINE_REFUSAL_SUBSTRING` from `gradle`. Cheapest path: `gradle.py` re-exports the moved names it still
  needs, and `GradleDetector._module_of` stays as a one-line static that calls `gradle_model.module_of`. Then no
  test changes in the move commits; a later cleanup commit may repoint tests.
- Tests patch `gradle_module.shutil.which`, `gradle_module.subprocess.run`, `gradle_module.resources.files`
  and read `gradle_module.__file__` (for `sextant-model.init.gradle`). They need `shutil`, `subprocess`,
  `resources` imported in `gradle.py`, and the init script stays beside `gradle.py`. `_init_script` resolves by
  `resources.files("sextant")`, so it is path independent, but patching `gradle_module.resources.files` still
  hits the global module and works.
- **`guard_check.py` anchors in gradle.py:** 18 (lines 1199 to 1560). Each re-points to its new file;
  indent shifts by 4 where code leaves the class (`_Identity(` anchor and the `_module_of` ones).
- Docs: `docs/components/M02-detector.md:96` names `gradle.py`; still true.

### Not a pure move
None.

### Order
1. `gradle_model.py` (G4). It is the biggest and an isolated leaf. Re-point the anchors for `_module_of`/`_identity`/`_library_roots` code.
2. `gradle_build.py` (G2 + pure G3). Re-point the rest.
3. Optional last commit: repoint tests off the re-exports and delete them.

---------------------------------------------------------------------------------------------------
## 3. `extractor-jvm/.../MethodFlow.java`

**JDK note:** every Java split rebuilds the jar. Rebuild it with **JDK 21** (CI pins 21; javac 27 renumbers lambdas
per method, and the stamp hides the mismatch; see memory `fixture-rebuild-renumbers-lambdas`).

### Size
1013 code lines (1991 physical). One `public final class MethodFlow` with a private constructor, no fields,
only `static` methods. Nested: `FlowGraph` (333 physical, 256 code, holds `Tree` nested at line 420),
`Dominance` (92 physical, 38 code), `CopyTransparentSourceInterpreter` (40, 18), record `Target` (24).
Largest members (physical): `FlowGraph` 333, `producerJson` 191, `fieldWrites` 172, `callSites` 123,
`fieldWriteJson` 101, `Dominance` 92, `callSiteJson` 52, `constantInt` 58. All state is per call (each entry
point creates its own `FlowGraph` and frames); there is no static mutable state to protect.

### Jobs
| # | Job | Members (line range, code lines of the range) |
|---|---|---|
| F1 | Builds the control-flow graph and dominator tree of one method. | `analyze` x2 (180-201), `FlowGraph` + `Tree` (202-534, 256), `isSite` (535), `Dominance` (551-642, 38), `CopyTransparentSourceInterpreter` (1137-1176, 18), `ownerOf` (1232-1257) |
| F2 | Emits one JSON line for each call and throw in a method. | `callSites` (57-179, 60), `callSiteJson` (1825-1876), `putPosition` (1877-1897), `thrownType` (1898), `typeOf` (1938), `throwSiteJson` (1959-1982), `invokeKind` (1983), `Target` record (1198), `targetOf` (1177), `implementationOf` (1222) |
| F3 | Emits one JSON fact for each value a method returns. | `methodReturns` (643-672), `isReturn` (673), `methodReturnJson` (677-705) |
| F4 | Emits one JSON fact for each field write. | `fieldWrites` (706-877, 105), `callBefore`, `endsInConstructorCall`, `newBefore`, `writesThis`, `overwrittenInBlock` (878-948), `basicBlocks` (949), `storedSlots` (988), `isLoad` (1003), `fieldWriteJson` (1036-1136, 12 code lines) |
| F5 | Renders the producer of one value as JSON. | `argumentJson` (1258), `producerJson` (1293-1483, 68), `isArrayCreation`, `isArrayStore`, `constantInt` (1484-1559), `arrayElementsJson` (1560), `consumedByInvoke` (1603), `literalEntry` (1721), `argument` x2 (1743-1768) |
| F6 | Reads string concatenations and lambdas from `invokedynamic`. | `concatTemplate` (1624-1668), `lambdaHandle`, `lambdaSymbol`, `isInstanceHandle`, `lambdaArgument` (1669-1720) |
| F7 | Maps a stack value to its source instruction, parameter or field. | `sourceId` (1769), `parameterIndex` (1784), `receiverFieldOf` (1798), `singleSource` (1813), `parameterSlotsOf` (1013), `indexOfSlot` (1029) |

### Who calls whom
`F2 -> F1, F5, F7`; `F3 -> F1, F5, F7(parameterSlotsOf)`; `F4 -> F1, F5(producerJson, literalEntry), F7`;
`F5 -> F5, F6, F7(indexOfSlot, singleSource)`; `F5.arrayElementsJson -> F5.argumentJson` (a cycle inside F5);
`F6.concatTemplate` and `lambdaArgument` call `argument` (F5); so **F5 <-> F6 is a cycle** through `argument`.
`F1.Dominance -> F1.FlowGraph` (both nested, same file). `F1.FlowGraph -> isSite -> targetOf (F2)`: F1 reaches
into F2 via `isSite` and `consumedByInvoke -> targetOf`. Resolution below.

### Proposed modules (package `dev.sextant.extractor`; new classes are package-private, `final`, private constructor, static methods)
| File | One-sentence job | Moves | Est. code |
|---|---|---|---|
| `MethodFlow.java` (kept, public) | Names the three entry points that turn one method into JSON facts. | `callSites`, `methodReturns`, `fieldWrites` (each delegates), `isReturn`, `methodReturnJson` | ~140 |
| `FlowGraph.java` | Builds the control-flow graph of one method. | F1 `analyze`, `FlowGraph`, `Tree`, `CopyTransparentSourceInterpreter`, `ownerOf` | ~300 |
| `Dominance.java` | Computes the dominators of the call sites of one graph. | `Dominance`, `isSite` | ~45 |
| `CallSites.java` | Writes the JSON lines of calls and throws. | F2 | ~190 |
| `FieldWrites.java` | Writes the JSON lines of field writes. | F4 (the bodies of `fieldWrites` and its helpers) | ~190 |
| `ArgumentJson.java` | Renders the producer of one value as JSON. | F5 | ~180 |
| `IndyArguments.java` | Reads concatenations and lambdas out of `invokedynamic`. | F6 | ~60 |
| `ValueSources.java` | Maps a stack value to its source, parameter or field. | F7 | ~60 |

Largest: `FlowGraph.java` ~300 (one cohesive analyzer; `Tree` is nested inside it and stays with it).
`Target` and `targetOf` are used by F1 (`isSite`), F2, and F5 (`consumedByInvoke`), so they go in a
small `Target.java` (~35) holding the record, `targetOf`, `implementationOf` and `invokeKind`. That is the
nine files total. It keeps F1 from depending on F2.

### Import cycles
The shape is a Java package, so cycles between top-level classes compile, but they are still a smell.
- **F5 <-> F6** (via `argument`): move `argument` x2 and `literalEntry` into `ValueSources`? Not right (they
  render JSON). Better: `argument` (the 2 overloads, 26 lines) moves to a tiny `ArgumentEntry.java` (~30)
  that both F5 and F6 call; F6 then calls no F5 method. F5 calls F6 one way.
- **F5.arrayElementsJson -> argumentJson** stays inside `ArgumentJson` (self-recursion).
- **F1 -> F2 (isSite -> targetOf)** removed by `Target.java`, as above.
- Result: `ArgumentEntry, Target, ValueSources` (leaves) <- `IndyArguments`, `FlowGraph` <- `Dominance`, `ArgumentJson`
  <- `CallSites, FieldWrites, MethodFlow`. No cycle.

### Risks
- **Private names crossing files:** about 25 methods become package-private (no `private`). Package-private is
  the Java default and the other classes in the package already do this (`ClassScanner.disambiguatorOf`).
- **Tests:** `MethodFlow.callSites` (10), `fieldWrites` (20), `methodReturns` (3) are called from tests and from
  `DescriptorHarvest` (javadoc link). They stay on `MethodFlow` as delegates, so tests do not change.
- **`AttributeLedger.java:82` token `"MethodFlow#lambdaSymbol"`**: `AttributeLedgerTest.readerExists` reads the
  SOURCE of `MethodFlow.java` for a declaration of `lambdaSymbol`. After the move it must read
  `IndyArguments#lambdaSymbol`. Edit that token in `AttributeLedger.java` in the same commit.
- **`AttributeLedgerTest.visitorCallbacks`** scans `ClassScanner.java`, `MethodFlow.java`, `TypeRefs.java` for
  `visit*` overrides. `FlowGraph`'s `newControlFlowEdge` is not a `visit*`, but the interpreter override
  `copyOperation` is not either; the list needs the new class files only if a `visit*` override moves. For
  MethodFlow none does. For ClassScanner (below) they do.
- **Prose references:** `scripts/probes/spring-integration-destinations.md`, `src/sextant/catalogs/spring-webflux-router.yml:989`
  and `src/sextant/ingress/extract/python/flow.py:3` name `MethodFlow.argumentJson` and `MethodFlow.FlowGraph`. Comments only; update the names.
- **Byte identity:** each step must produce byte-identical extractor output. Check: run the extractor on the
  committed fixtures with the old jar and the new jar (both built with JDK 21) and `diff` the JSON lines. The
  Python suite's fixture goldens also fail on any change. Hash-order sensitivity: all maps are `TreeMap` or
  insertion-ordered lists today; do not change any collection type in the move.
- No `scripts/guard_check.py` anchors point into the Java files (grep found none). No `docs/components/` names.

### Not a pure move
None. Changing a nested `private static class` to a top-level package-private class has no output effect. Note
the visibility widening (private to package-private) is a mild API change inside the package only.

### Order
1. `Target.java`, `ArgumentEntry.java`, `ValueSources.java` (leaves). Commit; build with JDK 21; diff output.
2. `IndyArguments.java` and update the ledger token.
3. `FlowGraph.java` and `Dominance.java`.
4. `ArgumentJson.java`, then `CallSites.java`, then `FieldWrites.java` (one commit each).
5. Trim `MethodFlow` to the three delegates. Run Gradle tests (`./gradlew test`) and the Python suite after every commit.

---------------------------------------------------------------------------------------------------
## 4. `extractor-jvm/.../ClassScanner.java`

### Size
808 code lines (1866 physical): above the 800 hard limit by 8. One `public final class ClassScanner` (44 code lines:
three `scan` overloads, `disambiguatorOf`, `collectAnnotationUse`, `symbolOf`, three constructor fields) plus one
inner class `Visitor extends ClassVisitor` (lines 138-1866, about 750 code lines). `Visitor` is a framework
subclass (allowed by the rules). The problem is that it is one object doing all the jobs.
Largest members (physical): `visitMethod` 406 (466-872, with an anonymous `MethodNode` subclass and its
callbacks inside), `signatureJson` 225 (1250-1475), `visitEnd` 70 + 9 `emit` overloads about 140,
`useCollectingVisitor` family about 150, `modifiersJson`/`methodModifiersJson` about 56.

### Visitor state (the core)
Per class: `lines`, `documentId`, `onKotlinMetadataUnsupported`, `onSourceFile`, `typeSymbol`, `superName`,
`internalName`, `classAccess`, `classSignature`, `nestHost`, `nestMembers`, `unreadAttributes`,
`permittedSubclasses`, `classInterfaces`, `enclosingSymbol`, `defaultImplsOf`, `defaultImplsMethods`,
`defaultImplsShape`, `kotlinLambdaClass`, `lambdaTypedInvoke`, `lambdaInvokeSuspend`, `kotlinNullability`.
`visitMethod` writes `kotlinLambdaClass`, `lambdaTypedInvoke`, `lambdaInvokeSuspend`, `defaultImplsMethods`,
`defaultImplsShape`; `visitEnd` reads them (and `visitAnnotation` writes `kotlinNullability`, read by `visitField`
and `visitMethod`). So the per-class mutable record is the core.

### Jobs
| # | Job | Members (physical range, code lines of range) |
|---|---|---|
| C1 | Names every symbol of a scan. | `ClassScanner` fields, constructor, `symbolOf` (133), `disambiguatorOf` (112) |
| C2 | Reads the class header (nest, permitted, source, outer, inner, attributes). | `visitNestHost`, `visitNestMember`, `visitAttribute`, `visitPermittedSubclass`, `visitSource`, `visit`, `visitOuterClass`, `visitInnerClass` (202-328) |
| C3 | Writes the JSON of a type header. | `genericInterfacesJson`, `erasedSuperclassJson`, `interfaceSymbolsJson`, `isType`, `visibilityOf`, `constructKindOf`, `typeModifiersJson` (329-465) |
| C4 | Reads each method into one fact. | `visitMethod` and its anonymous callbacks (466-872, 161 code lines), `throwsJson` (1243) |
| C5 | Writes the JSON signature of a method. | `signatureJson` (1250-1474, 77), `sourceDeclaredSlots`, `alignedSignature`, `typeParametersJson`, `methodModifiersJson` (1475-1650) |
| C6 | Reads each field into one fact. | `visitField` (873-932), `fieldSignatureJson`, `kotlinExt`, `modifiersJson` (1567-1626) |
| C7 | Writes the JSON of annotations. | `visitAnnotation` (933), `annotationVisitor`, `typeAnnotationVisitor`, `parameterAnnotationVisitor`, `typeAnnotationEntryVisitor`, `useCollectingVisitor` x2, `nestedUseVisitor`, `enumReference`, `literal`, `constantJson` (957-1242, about 175 code lines) |
| C8 | Writes one fact line and closes the class. | `emit` x9 overloads (1651-1800), `visitEnd` (1666-1735) |

### Who calls whom
`C2, C3, C4, C6, C8 -> C1(symbolOf)`; `C4 -> {C5, C7, C3(visibilityOf? no), C8(emit)}`; `C6 -> {C7, C8, C5(modifiersJson)}`;
`C8.visitEnd -> {C3, C5(typeParametersJson), C7 none}`; `C7 -> C8? no (adds to lines directly)`.
Shared mutable state: C4 writes lambda and default-impl flags that C8 reads: one cycle in state, not in code.

### Proposed modules (package `dev.sextant.extractor`)
`ClassScanner.visit...` stays one ASM `ClassVisitor` (framework integration) as a thin class that
**delegates**; the shared per-class state moves into one core object that the collaborators hold.
| File | One-sentence job | Moves | Est. code |
|---|---|---|---|
| `ClassScanner.java` (kept, public) | Scans one class file and keeps the scan's coordinates. | C1, the three `scan` overloads, `collectAnnotationUse`; the inner `Visitor` shrinks to the thin ASM adapter (all `visit*` callbacks delegate, about 60 lines) | ~150 |
| `ClassFacts.java` | Keeps the per-class state that every fact writer reads. | The core: the field list above, `lines`, `documentId`, `symbolOf` link, `emit` x9 (C8 minus `visitEnd`) | ~160 |
| `TypeFacts.java` | Writes the facts of a class header and its end. | C2, C3, `visitEnd` | ~230 |
| `MethodFacts.java` | Reads each method into one fact. | C4 (the `MethodNode` subclass stays inside it as the allowed ASM subclass), `throwsJson` | ~175 |
| `MethodSignatures.java` | Writes the JSON signature of a method. | C5 | ~140 |
| `FieldFacts.java` | Reads each field into one fact. | C6 | ~95 |
| `AnnotationFacts.java` | Writes the JSON of annotations. | C7 | ~180 |

Largest: `TypeFacts.java` ~230. Only `ClassFacts` holds state; the others are stateless static or hold
a `ClassFacts` reference (core held by collaborator). `ClassScanner.Visitor` owns the single `ClassFacts`.
`AnnotationFacts.useCollectingVisitor` is already `static` and stateless, so `TypeHeaders` can call it directly
(it uses it through `ClassScanner.collectAnnotationUse` today; keep that delegate).

### Import cycles
- `TypeFacts.visitEnd` reads state that `MethodFacts` writes. Both reach it through `ClassFacts`, so they do not import each other.
- `AnnotationFacts` writes to `lines` through `ClassFacts.emit`/`add`: depends on `ClassFacts`, not the reverse.
- `FieldFacts` and `MethodFacts` call `AnnotationFacts` and `MethodSignatures` one way. `MethodSignatures` and
  `AnnotationFacts` do not call back. No cycle.

### Risks
- **Output order:** `lines` is one `List<String>`; the order in which facts are appended is the order in which ASM calls the
  callbacks. The delegate must call the same callbacks in the same order. Byte-identical output is the test: run old and new jars (JDK 21)
  on every fixture and `diff`. Also `ClassScannerTest`, `FactInvariantTest`, `AnnotationScanTest`, `EnumScanTest`.
- **`AttributeLedgerTest.visitorCallbacks`** reads the SOURCE of `ClassScanner.java`, `MethodFlow.java`, `TypeRefs.java`
  for `visit*` overrides. After the split `visitField`, `visitAnnotation`, `visitParameter`, `visitLineNumber`,
  `visitAnnotableParameterCount`, `visitAnnotationDefault` and the type-annotation callbacks sit in `MethodFacts`,
  `FieldFacts`, `AnnotationFacts`. Add those three files (and any other that gets a `visit*` override) to the
  file list at `AttributeLedgerTest` line 144. That is a test edit, not a behaviour change. Also fix the ledger
  token `"ClassScanner#constructKindOf"` (`AttributeLedger.java:109`) to `TypeFacts#constructKindOf`.
- **Private names crossing files:** about 30 inner `private` methods become package-private.
- **Tests that name the scanner:** 47 `new ClassScanner(...)`, 9 `ClassScanner.disambiguatorOf`, 1
  `ClassScanner.collectAnnotationUse`. All stay valid. Comments in `NestedAnnotated.java` mention
  `ClassScanner.useCollectingVisitor` and `MAX_NESTED_ANNOTATION_DEPTH` (comments; update them).
- **Prose references:** `derive_endpoints.sql` (lines 868, 876, 1065), `catalogs/jakarta-jws.yml:162`,
  `application/resolve/effective_annotations.py:995`, `shapes/parse_binding.py:330`, `engines/derived_resource.py:620`,
  `storage/duckdb/fact_queries.py:166` name `ClassScanner.erasedSuperclassJson`, `methodModifiersJson`,
  `visitEnd` and `disambiguatorOf`. They are comments. Update the names after the move; none is a code anchor.
- No `scripts/guard_check.py` anchor points into the Java files.

### Not a pure move
- The nine `emit(...)` overloads (a telescoping constructor smell: each calls the next with one more `null`)
  would be better as one builder. That is a clean-up, NOT part of this split: move them as they are into `ClassFacts`.
- `AttributeLedgerTest` file list and the ledger token edits are test and data edits, not behaviour.

### Order
1. `AnnotationFacts.java` (C7). It is almost fully static, so it is the safest first step; keep a delegate in `Visitor`. Fixes the 8 lines over the hard limit at once.
2. `MethodSignatures.java` (C5, static).
3. `ClassFacts.java` core (state + `emit`): `Visitor` holds it and reads its fields through it. Biggest step; one commit.
4. `FieldFacts.java`, then `MethodFacts.java`, then `TypeFacts.java` (one commit each).
5. Update the `AttributeLedgerTest` file list and ledger tokens in the commit that moves the callbacks.
Each step: rebuild with JDK 21, diff the extractor output, `./gradlew test`, Python suite.

---------------------------------------------------------------------------------------------------
## Summary
Proposed modules: Maven 6 new files (+ `maven.py` kept), Gradle 2 new (+ `gradle.py` kept), MethodFlow 8 new
(+ `MethodFlow.java` kept), ClassScanner 6 new (+ `ClassScanner.java` kept): 22 new files, 4 kept.
Largest estimated file: `FlowGraph.java` ~300 code lines (then `gradle_model.py` ~260, `TypeFacts.java` ~230).
Top risk: the Java split must keep extractor output byte-identical (rebuild with JDK 21 and diff old and new jars);
second: `AttributeLedgerTest` reads the source of `ClassScanner.java` and `MethodFlow.java` by file name.
