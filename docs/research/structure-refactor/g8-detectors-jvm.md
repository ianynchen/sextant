# Refactor map g8: the Maven and Gradle detectors, the Java extractor

Read from `HEAD` `4031f438` (corrected in part 11A; the draft was read before the g1-g4 rulings).
"Code" = code lines (`scripts/code_lines.py`: blanks, comments, docstrings and Javadoc are not
counted). Line numbers are physical lines of `4031f438`, in
every step: find the place by its name or text once an earlier step has moved it.

**How this map was made (11A).** Python: an AST pass over every top-level unit and every method
of `maven.py` and `gradle.py` reads every name a unit loads, `MavenDetector.x`,
`GradleDetector.x` and `self.x` included. Neither file has `from __future__ import annotations`,
a `TYPE_CHECKING` block or a local import. Java: each member body was read. **Both splits were
then made to the end in a scratch copy**, one commit per step, with a script that moves whole
members: the 16 Java steps (fix round 1: each step built and tested by itself, 345 extractor tests
and 57 class roots `same` at each) and the 9 Python steps, then the 2 rename commits (228 detector
tests pass). Sizes, readers, crossing names, guard text, import edges and "compare:" lists below
are measured on those commits, not estimated, except where a number has "about". The end states
are kept in the git-ignored `.superpowers/sdd/2026-12-09-structure-refactor/g8-prototype/` (its
README says what is what): use them as the answer sheet. Their comments are not corrected, links
aside; "Comments" in each step says which are.

**Rules this map follows.** One job per module and per class, in one sentence with no "and"; at
most 500 code lines per file. A name goes where its readers are (ruling 7-readers); a name read
by two or more modules sits in the lowest one they all import. No import cycle. Moves first,
then one rename commit per original file (ruling 4C-names); in Java `private` becomes
package-private in the move commit. A collaborator holds its own inputs, never a whole core,
where it reads few fields (ruling 6A-core). No re-export, alias or delegate keeps an old private
path alive. An entry of a ratchet list is never raised.

## Summary

| File now | Code / physical | Files after (code) |
|---|---|---|
| `src/sextant/ingress/detect/maven.py` | 836 / 1553 | maven_repository 8, maven_pom 62, maven_model 203, maven_libraries 63, maven_reactor 96, maven_classpath 109, maven_run 132, maven 178 |
| `src/sextant/ingress/detect/gradle.py` | 523 / 1008 | gradle_model 285, gradle_parts 79, gradle 144 |
| `extractor-jvm/.../MethodFlow.java` | 1013 / 1991 | CallTargets 29, ValueSources 27, IndyArguments 15, FlowGraph 312, ArgumentJson 241, CallSiteFacts 190, MethodReturnFacts 50, FieldWriteFacts 196, MethodFlow 48 |
| `extractor-jvm/.../ClassScanner.java` | 808 / 1866 | SymbolNames 28, AnnotationFacts 173, MethodSignatures 112, ClassFacts 24, SymbolFacts 125, FieldFacts 82, MethodFacts 202, TypeFacts 64, ClassScanner 120 |

25 new files (7 Maven, 2 Gradle, 16 Java); the four files keep their names. Largest:
`FlowGraph.java` 312. Every file is under 500, so every entry of `test_file_size.py` for this
group leaves the list.

**The ratchet entries of these files, and the step that changes each.**

| List | Entry | Steps |
|---|---|---|
| `test_file_size.HARD` | `MethodFlow.java` 1013 | J2 992, J3 972, J4 963 (lower it); J5 662: to `TARGET`; J6 441: removed |
| `test_file_size.HARD` | `ClassScanner.java` 808 | J1 787: to `TARGET`; J10 627, J11 524, J12 506 (lower it); J13 399: removed |
| `test_file_size.HARD` | `maven.py` 836 | M1 834 (lower it); M2 782: to `TARGET`; M3 569, M4 509 (lower it); M5 418: removed |
| `test_file_size.TARGET` | `gradle.py` 523 | G1 220: removed |
| `test_function_size.FUNCTIONS` | `ClassScanner.java::ClassScanner.Visitor.visitMethod` 160 | J15: re-pointed to `MethodFacts.java::MethodFacts.visitMethod`, 160 |

Write the measured number of each step. `visitMethod` is the only function over 100 code lines
in the four files; it moves whole. A `TARGET` entry needs a reason: use `_NOT_YET`.
`visitMethod` is at exactly 160, so no line of it may be wrapped when a qualifier makes it
longer (there is no Java line-length check; the prototype is at 160 with no wrap).

**State.** Checked: `MavenDetector` has no `__init__` and no class attribute; its instance
methods (`accepts`, `detect`, `_walk`, `_ask_maven`) read no field. `GradleDetector` has one
class attribute, the constant `_SUBPROCESS_TIMEOUT_SECONDS`; it stays, because `_run_once`
stays. Neither module has a cache or a mutable module-level value (all are strings, numbers,
tuples, frozensets, a `Path` and two compiled patterns). Java: `MethodFlow` and `ClassScanner`
have no static mutable field (the only static fields are the constants `NOT_APPLICABLE` and
`MAX_NESTED_ANNOTATION_DEPTH`). State is per call (`FlowGraph`'s edge lists, the frames) and per
class (`Visitor`'s fields, section 4).

---------------------------------------------------------------------------------------------------
## 1. `ingress/detect/maven.py`

All new files are siblings in `src/sextant/ingress/detect/`. A static method that moves becomes a
module function: it loses `@staticmethod` and 4 spaces, and `MavenDetector._x(` becomes `_x(`.
The comment block above a definition moves with it (the 39 lines at 558, "F1: the RESOLVED
dependency set", go with `_resolved_dependencies`).

| Module | Job | Contents, in the order they have today |
|---|---|---|
| `maven_repository.py` | Names the path of one artifact in the local Maven repository. | `_repository_layout`, `_local_repository_archive`, `_local_repository_pom` |
| `maven_pom.py` | Reads one `pom.xml`, or the parent it names. | `_POM_NS`, `_text_of`, `_coordinate_of`, `_coordinates_of`, `_parsed_pom`, `_parent_pom`, `_text` |
| `maven_model.py` | Resolves what a POM declares or inherits, each version with its properties applied. | `_MAX_INHERITANCE_DEPTH`, `_MAX_INTERPOLATION_PASSES`, `_IMPORT_SCOPE`, `_PLACEHOLDER`, `_interpolated`, `_resolved_dependencies`, `_inherited_model`, `_managed_versions`, `_declared_release`, `_release_number`, `_project_properties`, `_properties`, `_declared_versions` |
| `maven_libraries.py` | Finds the archives that `.sextant.yml` lets a Maven module's reader open. | `_no_version_reason`, `_library_roots`, `_dependency_versions`, `_non_default_type` |
| `maven_reactor.py` | Finds the modules that one Maven reactor builds. | `_sibling_roots`, `_reactor_root`, `_reactor_modules` |
| `maven_classpath.py` | Reads the classpath file that Maven wrote for one module. | `_CLASSPATH_FILE`, `_ResolvedClasspath`, `_classpath_is_current`, `_poms_read`, `_from_maven`, `_classpath_entries`, `_sibling_root_of` |
| `maven_run.py` | Runs Maven for the classpath of every module in one analysis. | `_OFFLINE_REFUSAL_SUBSTRING`, `_MAVEN_TIMEOUT_SECONDS`, `_ask_maven`, `_declares_dependencies`, `_run_maven`, `_maven_reason`, `_invocation_root`, `_leaf_dirs` |
| `maven.py` (kept) | Turns the POMs of a repository into modules. | `_MAIN_CLASS`, `_NON_SOURCE_DIRECTORIES`, `_SCHEMA_DIRECTORIES`, `_SCHEMA_ROOT_PATHS`, `_GRADLE_BUILD_FILES`, `_GRADLE_COEXISTENCE_NOTE`, `MavenDetector` with `accepts`, `detect`, `_walk`, `_parse_pom`, `_module_of`, `_notes`, `_source_roots`, `_classify`, `_packaging` |

`MavenDetector` after: "Reads a Maven repository through the detector port." `_ask_maven` loses
its unused `self`: `detect` calls `_ask_maven(path, top_pom, is_reactor, allow_resolve)`.

**Imports between the modules** (complete; no cycle):

- `maven_repository`: none
- `maven_pom` -> `maven_repository` (`_local_repository_pom`, `_repository_layout`)
- `maven_model` -> `maven_pom` (`_POM_NS`, `_coordinate_of`, `_parent_pom`, `_parsed_pom`, `_text_of`), `maven_repository` (`_local_repository_pom`, `_repository_layout`)
- `maven_libraries` -> `maven_pom` (`_POM_NS`), `maven_repository` (`_local_repository_archive`, `_repository_layout`)
- `maven_reactor` -> `maven_pom` (`_POM_NS`, `_coordinate_of`, `_parent_pom`, `_parsed_pom`, `_text`)
- `maven_classpath` -> `maven_pom` (`_POM_NS`, `_coordinates_of`, `_parent_pom`, `_parsed_pom`, `_text`)
- `maven_run` -> `maven_classpath` (`_CLASSPATH_FILE`, `_classpath_is_current`), `maven_model` (`_inherited_model`), `maven_pom` (`_POM_NS`, `_parsed_pom`), `maven_reactor` (`_reactor_root`)
- `maven` -> `maven_classpath` (`_from_maven`), `maven_libraries` (`_library_roots`), `maven_model` (`_resolved_dependencies`), `maven_pom` (`_POM_NS`, `_text`), `maven_reactor` (`_sibling_roots`), `maven_repository` (`_local_repository_archive`), `maven_run` (`_ask_maven`)

The one call cycle of the file, `_inherited_model` <-> `_managed_versions` (a BOM import reads
the inherited model of the BOM), stays inside `maven_model.py`. `_parent_pom` has three readers
(model, reactor, classpath) and reads only names of `maven_pom` and `maven_repository`, so it is
in `maven_pom.py`. `_text` raises where the tag is absent and `_text_of` gives `None`: they are
two functions, and both stay.

## 2. `ingress/detect/gradle.py`

| Module | Job | Contents, in the order they have today |
|---|---|---|
| `gradle_model.py` | Turns the document `sextant-model.init.gradle` wrote into a `RepositoryModel`. | `_COMPOSITE_BUILD_NOTE_PREFIX`, `_Identity`, `_records_by_path`, `_repository_model`, `_composite_build_notes`, `_project_jars_notes`, `_root_sources_notes`, `_root_not_built_notes`, `_module_of`, `_languages`, `_identity`, `_sibling_roots`, `_dependency_versions`, `_schema_roots`, `_classify`, `_library_roots` |
| `gradle_parts.py` | Joins the files one Gradle run wrote into one document. | `_OFFLINE_REFUSAL_SUBSTRING`, `_OFFLINE_PLUGIN_REFUSAL_SUBSTRING`, `_FAILED_TASK`, `_is_offline_refusal`, `_read_json`, `_project_file_name`, `_failures_by_project`, `_assemble` |
| `gradle.py` (kept) | Runs Gradle, offline first, to learn what a repository builds. | `_SETTINGS_FILES`, `_SINGLE_MODULE_BUILD_FILES`, `_INIT_SCRIPT_RESOURCE`, `_WRAPPER_FALLBACK_NOTE`, `_BUILD_FAILURE_BANNERS`, `_OFFLINE_PARTS_NOTE`, `_WRAPPER_BOOTSTRAP_SUBSTRINGS`, `MissingInitScriptError`, `_init_script`, `_compose_argv`, `_distribution_absent_message`, `_is_distribution_absent`, `_clear`, `GradleDetector` with `accepts`, `detect`, `_gradle_command`, `_invoke`, `_partial`, `_SUBPROCESS_TIMEOUT_SECONDS`, `_run_once` |

`_is_offline_refusal` has two readers, `_assemble` and `GradleDetector._invoke`: it sits in the
lower module. What only `_invoke` or `_run_once` reads (`_init_script`, `_compose_argv`,
`_is_distribution_absent`, `_distribution_absent_message`, `_clear`, `_partial`) stays with them.
So the tests that patch `gradle_module.resources.files`, `.shutil`, `.subprocess` or read
`gradle_module.__file__` do not change.

Imports: `gradle` -> `gradle_model` (`_repository_model`), `gradle_parts` (`_assemble`,
`_is_offline_refusal`). `gradle_model` and `gradle_parts` import neither each other nor `gradle`.

---------------------------------------------------------------------------------------------------
## 3. `MethodFlow.java`

Package `dev.sextant.extractor`. Every new class is `final`, package-private, with a private
constructor and static methods (the style of `TypeRefs`); `FlowGraph` is the exception: it keeps its
constructor and its Javadoc. Names do not change. A call to another class is written
`Class.method(...)`, as the package does today; no static import. `MethodFlow` becomes
package-private (no reader outside the package).

| Class | Job | Members, in the order they have today (**bold** = becomes package-private; the others keep their modifier) |
|---|---|---|
| `CallTargets` | Reads what one call instruction invokes. | **targetOf**, **Target** (record), `invokeKind(int)` |
| `ValueSources` | Names what a stack value came from. | **parameterSlotsOf**, **indexOfSlot**, **singleSource** |
| `IndyArguments` | Reads what the bootstrap arguments of an `invokedynamic` site name. | **lambdaHandle**, **lambdaSymbol** |
| `FlowGraph` | Records the control-flow edges of one method, which answer the dominance questions about its sites. | the members of today's nested `FlowGraph` (with `Tree` nested), `isSite`, **Dominance** (nested class), **isReturn** |
| `ArgumentJson` | Writes one value as an argument entry of a fact. | **argumentJson**, **producerJson**, `isArrayCreation`, `isArrayStore`, `constantInt`, `arrayElementsJson`, `consumedByInvoke`, `concatTemplate`, `isInstanceHandle`, `lambdaArgument`, **literalEntry**, `argument` x2 |
| `CallSiteFacts` | Emits the `call_site` facts of one method body. | **callSites** (is `public` today), `implementationOf`, `sourceId`, `parameterIndex`, `receiverFieldOf`, `callSiteJson`, `putPosition`, `thrownType`, `typeOf`, `throwSiteJson` |
| `MethodReturnFacts` | Emits the `method_return` facts of one method body. | **methodReturns**, `methodReturnJson` |
| `FieldWriteFacts` | Emits the `field_write` facts of one method body. | **fieldWrites**, `callBefore`, `endsInConstructorCall`, `newBefore`, `writesThis`, `overwrittenInBlock`, `basicBlocks`, `storedSlots`, `isLoad`, `fieldWriteJson` |
| `MethodFlow` (kept) | Runs ASM's dataflow analysis over one method body. | **analyze** x2, **CopyTransparentSourceInterpreter** (nested), `ownerOf` |

Calls between the classes (complete; no cycle): `IndyArguments` -> `SymbolNames`; `FlowGraph` ->
`CallTargets`; `ArgumentJson` -> `CallTargets`, `ValueSources`, `IndyArguments`; `CallSiteFacts`
-> `CallTargets`, `ValueSources`, `IndyArguments`, `FlowGraph`, `ArgumentJson`, `MethodFlow`;
`MethodReturnFacts` -> `ValueSources`, `FlowGraph` (`isReturn`), `ArgumentJson`, `MethodFlow`;
`FieldWriteFacts` -> `ValueSources`, `ArgumentJson`, `MethodFlow`. `CallTargets`, `ValueSources`
and `MethodFlow` call none of them.

**Readers (7-readers).** A member with one reading class is in that class: `sourceId`,
`parameterIndex` and `receiverFieldOf` in `CallSiteFacts` (`callSites` reads them), `concatTemplate`
and `isInstanceHandle` in `ArgumentJson` (`producerJson` reads them). Each member of `ValueSources`
is read by three classes, each of `IndyArguments` by two (`ArgumentJson`, `CallSiteFacts`). The
entry points read by `ClassScanner` are `callSites`, `methodReturns` and `fieldWrites`.

- **`Target` stays a nested record.** A top-level class `Target` hides `kotlin.annotation.Target`
  for the Kotlin test sources of the same package: `compileTestKotlin` fails with "Illegal
  annotation class 'Target'" (tried). Outside `CallTargets` it is written `CallTargets.Target`.
- **`Dominance` stays in the file of `FlowGraph`.** `FlowGraph.dominance` builds it, and it reads
  `FlowGraph.before`, `after` and `isSite`: two files would be a cycle. Outside, it is written
  `FlowGraph.Dominance`.

## 4. `ClassScanner.java`

| Class | Job | Holds | Members, in the order they have today (**bold** = becomes package-private) |
|---|---|---|---|
| `SymbolNames` | Names the symbols of one scan. | `packageManager`, `coordinates`, `version` | `NOT_APPLICABLE`, the 3 fields, the constructor with its Javadoc, `disambiguatorOf` (static), `symbolOf` |
| `AnnotationFacts` | Reads annotation values in one grammar. | `documentId`, `lines` | **annotationVisitor**, **typeAnnotationVisitor**, **parameterAnnotationVisitor**, **typeAnnotationEntryVisitor**, **useCollectingVisitor(String, Consumer)** (static), `MAX_NESTED_ANNOTATION_DEPTH`, `useCollectingVisitor(String, int, Consumer)`, **defaultValueVisitor**, `nestedUseVisitor`, `enumReference`, `literal` |
| `MethodSignatures` | Writes the `signature` of a method. | nothing (static) | **signatureJson**, **sourceDeclaredSlots**, `alignedSignature` |
| `ClassFacts` | Keeps what the class file has stated so far about its class. | the 19 fields below | the fields; no constructor, no method |
| `SymbolFacts` | Emits the `symbol` fact of one declaration. | `documentId`, `lines`, `names`, `state` | `isType`, `visibilityOf`, **typeParametersJson**, the 10 `emit` overloads (**the ones with 7, 16 and 17 parameters**; the others stay private) |
| `FieldFacts` | Emits the facts of one field. | `documentId`, `lines`, `names`, `symbols`, `annotations` | **visitField**, `constantJson`, `fieldSignatureJson`, `kotlinExt`, `modifiersJson` |
| `MethodFacts` | Emits the facts of one method. | `documentId`, `lines`, `names`, `state`, `symbols`, `annotations` | **visitMethod**, `throwsJson`, `methodModifiersJson` |
| `TypeFacts` | Emits the class's own symbol fact. | `lines`, `names`, `state`, `symbols` | `genericInterfacesJson`, `erasedSuperclassJson`, `interfaceSymbolsJson`, `constructKindOf`, `typeModifiersJson`, **visitEnd** |
| `ClassScanner` (kept, public) | Scans one class file into facts. | `names` | its public constructor `(coordinates, version)`, `scan` x3, the inner `Visitor` |

"Holds" is also the order of the constructor's parameters: `new MethodFacts(documentId, lines,
names, state, symbols, annotations)`.

`ClassScanner.Visitor` (kept, "Hands ASM's callbacks to the writers of each fact") keeps the header
callbacks, which write the state: `visitNestHost`, `visitNestMember`, `visitAttribute`,
`visitPermittedSubclass`, `visitSource`, `visit`, `visitOuterClass`, `visitInnerClass`,
`visitAnnotation`. `visitField`, `visitMethod` and `visitEnd` become one call each, in their place.
It also keeps `onKotlinMetadataUnsupported` (read by `visitAnnotation` only) and `onSourceFile`
(read by `visitSource` only).

**Who reads and writes the per-class state**, the fields of `ClassFacts` (counted on the
prototype):

| Class | Reads | Writes | Decision |
|---|---|---|---|
| `AnnotationFacts` | none | none | no `ClassFacts` |
| `MethodSignatures` | 1: `kotlinNullability` | none | takes it as a first parameter |
| `SymbolFacts` | 9: `nestHost`, `nestMembers`, `unreadAttributes`, `defaultImplsOf`, `defaultImplsMethods`, `defaultImplsShape`, `kotlinLambdaClass`, `lambdaTypedInvoke`, `lambdaInvokeSuspend` | none | holds `ClassFacts`: the values are final only at `visitEnd` |
| `FieldFacts` | 2: `typeSymbol`, `kotlinNullability` | none | both are parameters, because `visit` and `visitAnnotation` set them after the constructor |
| `MethodFacts` | 8: `typeSymbol`, `internalName`, `superName`, `kotlinNullability`, `ownLines`, `defaultImplsOf`, `kotlinLambdaClass`, `lambdaTypedInvoke` | 4: `defaultImplsMethods`, `defaultImplsShape`, `lambdaTypedInvoke`, `lambdaInvokeSuspend` | holds `ClassFacts` |
| `TypeFacts` | 7: `typeSymbol`, `superName`, `classAccess`, `classSignature`, `classInterfaces`, `enclosingSymbol`, `permittedSubclasses` | none | holds `ClassFacts` |
| `Visitor` | 4: `typeSymbol`, `internalName`, `enclosingSymbol`, `kotlinNullability` | 15: the header fields | owns the one `ClassFacts` |

`ClassFacts` has 19 fields, from `Visitor` with their comments: `typeSymbol`, `superName`,
`internalName`, `classAccess`, `classSignature`, `nestHost`, `nestMembers`, `unreadAttributes`,
`permittedSubclasses`, `classInterfaces`, `enclosingSymbol`, `defaultImplsOf`,
`defaultImplsMethods`, `defaultImplsShape`, `kotlinLambdaClass`, `lambdaTypedInvoke`,
`lambdaInvokeSuspend`, `kotlinNullability`, `ownLines`. They lose `private`; the three collections
stay `final`. `lines` (the one output list), `names` (the symbol writer) and `documentId` are not
facts the class file states: they are no fields of it, and each writer takes the ones it uses as
constructor inputs (ruled in fix round 1).

Calls between the classes (complete; no cycle): `SymbolFacts` -> `ClassFacts`, `SymbolNames`;
`FieldFacts` -> `SymbolNames`, `SymbolFacts`, `AnnotationFacts`; `MethodFacts` -> `ClassFacts`,
`SymbolNames`, `SymbolFacts`, `AnnotationFacts`, `MethodSignatures`, `CallSiteFacts`,
`MethodReturnFacts`, `FieldWriteFacts`; `TypeFacts` -> `ClassFacts`, `SymbolNames`, `SymbolFacts`;
`ClassScanner` -> all of them except `MethodSignatures`. Today `ClassScanner` -> `MethodFlow` ->
`ClassScanner.disambiguatorOf` is a cycle of the two files: J1 removes it, so J1 is the first step.

---------------------------------------------------------------------------------------------------
## Order (one commit per step)

Java first (J1-J16), then Python (M1-M7, G1, G2), then the renames (M-R, G-R). The two halves do
not touch each other. Each step moves its members, updates every reader (main, tests), the
ratchet entries, the guard anchors, the ledger tokens and the comments listed for it, in the same
commit. `F=.superpowers/sdd/2026-12-09-structure-refactor` below.

### What checks a Java step

**1. Build, test, compare: one command (about 30 s; kill at 5 minutes).**

    $F/java_step.sh

It deletes the jar, the classes and the test results of the earlier build, runs `./gradlew test
shadowJar`, counts the tests, then compares the new jar with the one of BASE, and stops with exit 1
at the first of these that fails. So no jar or test result of the step before can be counted: the
two counts are true only where the script ends with exit 0. Expect:

    36 test classes, 345 tests, 0 skipped or failed
    ... one line per class root ...
    57 roots of 47 groups: 57 same; 28099 facts

- Build: JDK 21 (the toolchain says it, and javac 27 numbers lambdas in another way);
  `--no-watch-fs`, because in 11A Gradle's file watcher missed an edit and left the old classes;
  `--no-daemon`, so nothing is left running. `shadowJar` writes straight to
  `src/sextant/extractor-jvm/sextant-extractor.jar` (git-ignored); there is no copy step. Two
  builds of one source give the same bytes.
- Comparison (`$F/extractor_diff.py`): both jars run the way `module analyze` does over every class
  root of the 44 JVM fixtures (54 roots, 20,082 facts) and of the extractor's own test classes (3
  roots); every fact file is compared byte for byte. It knows the number of roots of the fixtures
  (54) and of the pins (28) and fails on another number (a fixture built in part). `SAME JAR` means
  the sources are the ones of BASE. The old jar is always `$F/frozen/g8-base.jar` (sha256
  `1ec82a409aa032c840687f25d4eae45f00f568ad0514af126e7670bb7989728b`), so a difference cannot build
  up over steps. These roots show every fact kind, argument kind, invoke kind and construct kind;
  the only key they never show is `unread_attributes` (no class here has an attribute ASM does not
  know), and `java_moves.py` covers its code.

**2. The bodies did not change (1 s).** `.venv/bin/python $F/java_moves.py <parent> HEAD` (or
`<parent> .` before the commit). It finds each member of the changed files again by name, in any
class, and compares tokens: modifiers and `@Override` before the body, `this.`, and a qualifier
that is a class of the package or a field of one of the new types are dropped. It prints the
differing, missing and new members, the members whose comment changed (read those), and three
things javac does not report: a parameter or local that is read where the old text read the field,
an import that is not used, and a `{@link #x}` or `{@link Class#x}` (in any file of
`src/main/java`) to a member that is not there. It exits 1 where a step below lists a difference:
compare its output with the "compare:" list, which is exact. "new" lists the new classes, their
constructors and fields; J15 and J16 also list `Visitor.visitMethod` and `Visitor.visitEnd` there
(the new one-line bodies).

It does not read the test sources. Check them with `git diff <parent> -- extractor-jvm/src/test`:
only the lines the step lists, each a class name in a call, a ledger token, a file list or a
comment.

**3.** Lint and `tests/architecture` (2.5 minutes; kill at 8). Base: 868 passed, 5 skipped, 3
xfailed.

At the end of each Java part also: `$F/java_step.sh --pins` (about 20 s more: 28 class roots of the
6 JVM pins, read in the main checkout's `examples/`; expect 85 roots `same`, 167,613 facts), and
`.venv/bin/python -m pytest tests/e2e -q` (its time was not measured in 11A).

### What checks a Python step

- `.venv/bin/python $F/static_moves.py <parent> HEAD --files src/sextant/ingress/detect/maven.py`
  (in G1 and G2 `gradle.py`): `scripts/compare_moves.py` with three more rewrites, because every
  move here drops `@staticmethod` and `MavenDetector.` and the plain script reports all of those
  bodies (43 of 75 on the whole split). `--files` is required: without it the tests a step edits
  are read too and are "differing" (1 at M3 and M6, 11 at M7, 44 at G1, 12 at G2). Expect 0
  differing, 0 missing, 0 new at every move step (run on each of the 9 step commits: 45, 42, 36, 27,
  23, 20, 15, 30 and 16 bodies identical). It also prints each comment or docstring line of the old
  file that is not found again, and then exits 1: "compare:" lists those of the step.
- The test edits: `git diff <parent> -- tests scripts`. Only the lines the step lists: imports,
  patch targets, the name of the owner in a call, source paths, guard text, ratchet entries,
  comments. No expected value changes.
- `.venv/bin/python $F/data_moves.py <parent> HEAD <old file>`: the module-level constants.
- `tests/ingress/test_maven_detector.py`, `tests/ingress/test_gradle_detector.py`,
  `tests/application/test_detect_repository.py`, `tests/application/test_analyze_library_wiring.py`
  (a few seconds), lint, `tests/architecture`, `test_guard_pins.py` in it.
- **[facts]**, every Python step: `scripts/facts_diff.py` of the parent's and the step's frozen
  `src` on the fixtures (about 4 minutes; kill at 12):

      for rev in <parent> <step>; do
        mkdir -p $F/frozen/$rev && git archive $rev src | tar -x -C $F/frozen/$rev
        mkdir -p $F/frozen/$rev/src/sextant/extractor-jvm
        cp src/sextant/extractor-jvm/sextant-extractor.jar $F/frozen/$rev/src/sextant/extractor-jvm/
      done
      timeout 720 .venv/bin/python scripts/facts_diff.py $F/frozen/<parent>/src $F/frozen/<step>/src

### The `{@link #x}` that cross classes

A Javadoc link to a member that is no longer in the file is written `{@link Class#x}`. The complete
list, by line at BASE; each is rewritten in each step that moves the member it is in or the member
it names (`java_moves.py` fails on one that is left, in the file it is in or in another):

| Line | In the Javadoc of | Links to |
|---|---|---|
| `MethodFlow` 178 | `analyze` | `callSites`, `methodReturns` (J7, J8) |
| `MethodFlow` 631, 641 | `methodReturns` | `singleSource` (J3), `callSites` (J7) |
| `MethodFlow` 1135 | `CopyTransparentSourceInterpreter` | `sourceId` (J7) |
| `MethodFlow` 1206, 1220 | `implementationOf` | `targetOf` (J2), `lambdaHandle` (J4) |
| `MethodFlow` 1539 | `arrayElementsJson` | `singleSource` (J3) |
| `MethodFlow` 1662 | `lambdaHandle` | `implementationOf` (J4: `MethodFlow#`, J7: `CallSiteFacts#`) |
| `ClassScanner` 356 | `interfaceSymbolsJson` | `symbolOf` (J1) |
| `ClassScanner` 597 | `visitMethod` | `sourceDeclaredSlots` (J11) |
| `TypeHeaders` 194 | `symbol` | `ClassScanner#symbolOf` -> `SymbolNames#symbolOf` (J1) |
| `DescriptorHarvest` 79 | `embeddedDescriptors` | `MethodFlow#fieldWrites` -> `FieldWriteFacts#fieldWrites` (J9) |

### Java steps: `MethodFlow.java`

Every step, the same way: (1) make `<Class>.java` with `package dev.sextant.extractor;`, the imports
its members use, the job sentence of the table as its Javadoc, the class header; (2) move the
members whole, with their Javadoc and the comments above them, in the order they have today (the
table lists them in it); a member of `Visitor` loses 4 spaces; (3) take `private` (or `public`) off
the members in bold and off no other; (4) qualify each call that now crosses a class, in the moved
members and in the ones that stay; (5) delete the old members and the imports they leave unused
(`java_moves.py` names them); (6) the tests, ledger, ratchet and comments of the step; (7) the
checks. In a class with a constructor, the fields it sets and the constructor come first. No
delegates, and no wrapped line in `visitMethod`.

The number after a file name is the moved code lines. Test files are in
`extractor-jvm/src/test/java/dev/sextant/extractor/`. "Ledger" = `AttributeLedger.java` and
`AttributeLedgerTest.java`. A bare path like `domain/symbols.py` is under `src/sextant/`, and
`test_*.py` is under `tests/`.

- **J1** `SymbolNames.java`. Moves the constructor body, the 3 fields, `NOT_APPLICABLE`,
  `disambiguatorOf` and `symbolOf` out of `ClassScanner` (18). `ClassScanner` gets `private final
  SymbolNames names` and its constructor becomes `this.names = new SymbolNames(coordinates,
  version);`; its Javadoc goes to `SymbolNames`. In `Visitor`, `symbolOf(` becomes `names.symbolOf(`
  and `disambiguatorOf(` becomes `SymbolNames.disambiguatorOf(`; `MethodFlow.lambdaSymbol` calls
  `SymbolNames.disambiguatorOf`. Tests: `ClassScanner.disambiguatorOf` ->
  `SymbolNames.disambiguatorOf` (KotlinDeclaresDefaultTest 57; KotlinLambdaBodyTest 40, 49, 57, 66;
  MethodFlowDominatorTest 43, 450; MethodFlowTest 38) and `new ClassScanner(c, v).symbolOf(` -> `new
  SymbolNames(c, v).symbolOf(` (MethodFlowDominatorTest 42, 449; MethodFlowTest 37). Every other
  `new ClassScanner(...)` stays. Comments: `TypeHeaders` 194 (`{@link SymbolNames#symbolOf}`);
  `ClassScanner` 1280 (`SymbolNames.disambiguatorOf`); KotlinDeclaresDefaultTest 52;
  `domain/symbols.py` 195, 212, 230; `derive_endpoints.sql` 868; `test_endpoints.py` 2136;
  `test_return_flow.py` 262; `test_symbols.py` 98. compare: `ClassScanner.ClassScanner` (the
  constructor).
- **J2** `CallTargets.java` (21). compare: none. Comments: `resolve/dispatch.py` 78
  (`CallTargets.invokeKind`).
- **J3** `ValueSources.java` (20). compare: none. Comments: `MethodFlow` 1815
  (`MethodFlow.CopyTransparentSourceInterpreter`).
- **J4** `IndyArguments.java` (9). Ledger: `AttributeLedger` 82 `"MethodFlow#lambdaSymbol"` ->
  `"IndyArguments#lambdaSymbol"`. Comments: `ClassScanner` 521; KotlinLambdaBodyTest 27
  (`IndyArguments.lambdaSymbol`). compare: `AttributeLedger.ATTRIBUTES`.
- **J5** `FlowGraph.java` (297). `isSite`, `isReturn` and `Dominance` go into the class; in
  `methodReturns`, `isReturn(` becomes `FlowGraph.isReturn(`. compare: none. Comments: the two
  mentions of `callSites` (534, 561) wait for J7; `extract/python/flow.py` 3 (`FlowGraph`).
  Ratchet: `MethodFlow.java` to `TARGET`.
- **J6** `ArgumentJson.java` (218), `concatTemplate` and `isInstanceHandle` with it. compare: none.
  Comments: `MethodFlow` 1297 and 1362 ("the `CopyTransparentSourceInterpreter` above" is in
  `MethodFlow`), 1779 (`ArgumentJson.argumentJson`); `values/core.py` 462, `values/terms.py` 274
  (`ArgumentJson.concatTemplate`); `spring-webflux-router.yml` 989, COVERAGE.md 2737
  (`ArgumentJson.argumentJson`); `test_call_engines.py` 5957, `test_combinator_engine.py` 6269
  (`ArgumentJson.java`). Ratchet: `MethodFlow.java` leaves the list.
- **J7** `CallSiteFacts.java` (170), `sourceId`, `parameterIndex` and `receiverFieldOf` with it.
  `analyze` (3 parameters) and `CopyTransparentSourceInterpreter` become package-private.
  `ClassScanner.visitMethod` calls `CallSiteFacts.callSites`. Tests: `MethodFlow.callSites` ->
  `CallSiteFacts.callSites` (MethodFlowTest 43, 747, 916; MethodFlowDominatorTest 44, 451;
  FieldWriteScanTest 218, 232, 251, 540). Comments: the class Javadoc of `MethodFlow` (34-50)
  describes the `call_site` facts and the value ids: it moves to `CallSiteFacts`, and its second
  paragraph (why ASM's `SourceInterpreter`) stays as the Javadoc of `MethodFlow`; 1911 ("the rule
  this file already applies twice" -> "the rule `ValueSources` and `MethodReturnFacts` apply");
  `ClassScanner` 653 (`CallSiteFacts numbers positions in`); in `FlowGraph`, the two mentions of
  `callSites` -> `CallSiteFacts.callSites`, and the same at 1044 (`fieldWriteJson`). compare: none.
- **J8** `MethodReturnFacts.java` (36). `analyze` (2 parameters) becomes package-private. Tests:
  `MethodFlow.methodReturns` -> `MethodReturnFacts.methodReturns` (MethodFlowTest 48, 918).
  Comments: the two "`methodReturns`" in `CallSiteFacts` -> `MethodReturnFacts.methodReturns`.
  compare: none.
- **J9** `FieldWriteFacts.java` (169). Tests: `MethodFlow.fieldWrites` ->
  `FieldWriteFacts.fieldWrites` (FieldWriteScanTest, 19 calls: 33, 58, 119, 146, 174, 199, 211, 229,
  246, 279, 303, 327, 353, 373, 395, 405, 433, 471, 537). Comments: 871
  (`{@link MethodFlow.CopyTransparentSourceInterpreter}`), `DescriptorHarvest` 79
  (`{@link FieldWriteFacts#fieldWrites}`), `ClassScanner` 852 (`FieldWriteFacts keeps its own`),
  "{@code fieldWrites}" in `ArgumentJson.literalEntry`. `MethodFlow` loses `public`.
  compare: none.

### Java steps: `ClassScanner.java`

- **J10** `AnnotationFacts.java` (162). `Visitor` builds `annotations = new
  AnnotationFacts(documentId, lines)`. The delegate `ClassScanner.collectAnnotationUse` is deleted
  and `TypeHeaders` 182 calls `AnnotationFacts.useCollectingVisitor(...)`; the delegate's Javadoc
  (the reason a second producer uses it) joins that method's. No test calls the delegate. Comments:
  NestedAnnotated 86 (`AnnotationFacts.MAX_NESTED_ANNOTATION_DEPTH`); `test_error_advice.py` 6,
  `test_scheduled_work.py` 7, 501. NestedAnnotated 12 and the fixture `NestedAnnotationShapes.java`
  17 say what the old code did not do: they are history and stay.
  compare: `ClassScanner.Visitor.Visitor` (builds `annotations`), `TypeHeaders.readHeader`; missing:
  `ClassScanner.collectAnnotationUse`.
- **J11** `MethodSignatures.java` (102). `signatureJson` and `alignedSignature` become static;
  `signatureJson` takes `KotlinNullability.Decoded kotlinNullability` first, and the one call, in
  the `visitEnd` of `visitMethod`, passes it on the same line. Comments: `TypeRefs` 156
  (`{@link MethodSignatures}`). compare: `signatureJson`, `visitMethod`.
- **J12** `ClassFacts.java` (19 fields). `Visitor` gets `private final ClassFacts state = new
  ClassFacts();` and loses the 19 fields; it keeps `lines` and `documentId` until their last reader
  leaves (J16, J15). Every read and write of one of the 19 becomes `state.x` (70 places).
  Two traps: `erasedSuperclassJson(String superName)` and `visit(..., String superName, ...)` have a
  parameter that hides the field, so there only `this.superName` becomes `state.superName`
  (`java_moves.py` fails on a mistake here). No line of `visitMethod` is wrapped. Comments: at
  `kotlinNullability`, "see visitAnnotation below" -> "see `ClassScanner`'s visitAnnotation".
  compare: none.
- **J13** `SymbolFacts.java` (109). `Visitor` gets the field `symbols`, built as `new
  SymbolFacts(documentId, lines, names, state)`. Comments: `ClassScanner` 1668, 1727, 1730
  (`SymbolFacts.emit`). compare: `ClassScanner.Visitor.Visitor`. Ratchet: `ClassScanner.java` leaves
  the list.
- **J14** `FieldFacts.java` (63). `Visitor` builds `fields = new FieldFacts(documentId, lines,
  names, symbols, annotations)`. `visitField` takes `typeSymbol` and `kotlinNullability` first;
  `Visitor.visitField` passes `state.typeSymbol, state.kotlinNullability`. Ledger: add
  `"FieldFacts.java"` to the file list of `AttributeLedgerTest` 148 (the list says it is every
  `visit*` override of the scanner; the test also passes without it). Comments: `TypeRefs` 18
  (`FieldFacts' field type references`); "`constantJson`" in `AnnotationFacts.literal`
  (`FieldFacts.constantJson`); `shapes/identity_calls.py` 19 (`FieldFacts.visitField`). compare:
  `ClassScanner.Visitor.Visitor`, `ClassScanner.Visitor.visitField`.
- **J15** `MethodFacts.java` (180). `Visitor` builds `methods = new MethodFacts(documentId, lines,
  names, state, symbols, annotations)` and loses the field `documentId`. Ledger: add
  `"MethodFacts.java"` to the file list (`visitLineNumber`, `visitParameter`,
  `visitParameterAnnotation`, `visitAnnotationDefault` are overridden only there, so the test
  fails without it: tried). Ratchet: the function key. Comments: `ClassScanner` 268 ("settled per
  method below" -> "settled per method in `MethodFacts`"); `jakarta-jws.yml` 162,
  `derive_endpoints.sql` 876 (`MethodFacts.visitMethod`, not `visitEnd`) and 1065,
  `engines/interface_implementation.py` 340, `engines/derived_resource.py` 621 (the line citation
  `ClassScanner, line 541` -> `MethodFacts.methodModifiersJson`), `test_derived_resource.py` 143,
  `test_interface_engine.py` 820. compare: `ClassScanner.Visitor.Visitor`.
- **J16** `TypeFacts.java` (48). `Visitor` builds `type = new TypeFacts(lines, names, state,
  symbols)`, loses the field `lines`, and `symbols` becomes a local of its constructor (no other
  reader is left). Ledger: `AttributeLedger` 109 `"ClassScanner#constructKindOf"` ->
  `"TypeFacts#constructKindOf"`, and the `assertTrue` at `AttributeLedgerTest` 109 the same. The two
  `assertFalse` (`ClassScanner#noSuchMethod`, `MethodFlow#constructKindOf`) stay true and stay.
  Comments: `effective_annotations.py` 995, `parse_binding.py` 333, `fact_queries.py` 166,
  `test_effective_annotations.py` 337 (`TypeFacts.erasedSuperclassJson`);
  `interface_implementation.py` 478, `test_interface_engine.py` 24 (`TypeFacts`'s
  `interfaceSymbolsJson`). compare: `ClassScanner.Visitor.Visitor`, `AttributeLedger.ATTRIBUTES`.

`AnnotationFacts.java` is not added to the ledger's file list: its overrides are written
`@Override public ...` on one line, which the test's pattern does not read, and it has no
callback name that the other files lack.

### Python steps: `maven.py`

Every step, the same way: (1) make the module with its job sentence as docstring; (2) move the
definitions in the order they have today, with the comments above them; a method loses
`@staticmethod` and 4 spaces; (3) in every file, `MavenDetector._x` and `self._x` of a moved `_x`
become `_x`, imported by name from the new module; the names keep their `_` until M-R and G-R; (4)
`ruff check --fix --select F401,I` and `ruff format` on the files touched; (5) the guards, tests,
ratchet and comments of the step; (6) the checks. The number after the file name is the measured
code lines of the old file after the step.

Each guard below is in `scripts/guard_check.py` (line of its name). "dedent" = the `find` and the
`replace` lose 4 spaces on each line and any `MavenDetector.` or `GradleDetector.`, because the
method became a function; `scripts/repoint_guards.py` only rewrites `path=` and refuses these, so
change `path`, `find` and `replace` by hand. "path" = only `path=` changes (the script does it).

- **M1** `maven_repository.py`. 834. Guards, tests: none. Comments: `enrich/tools.py` 854
  (`ingress/detect/maven_repository.py`).
- **M2** `maven_pom.py`. 782. Guards, tests: none. Comments: the docstring of `_parsed_pom` names
  `MavenDetector._pom`, which does not exist: it is `MavenDetector._parse_pom`.
  compare: the line "`None` rather than a raise, unlike `MavenDetector._pom` (which reads the".
- **M3** `maven_model.py`. 569. Tests: `test_language_confinement.py` 53, the recorded line
  `"java.version",` -> `ingress/detect/maven_model.py`, and its comment at 41;
  `test_source_rules.py` 415: `maven.py` keeps `{"classpath"}`, a new entry
  `"ingress/detect/maven_model.py": {"java"}`, and the docstring at 370. Comments: in `maven.py`,
  403, `maven_model._resolved_dependencies`. compare: the line "# `_resolved_dependencies` for what
  that reads and what it refuses".
- **M4** `maven_libraries.py`. 509. Guards, tests: none.
- **M5** `maven_reactor.py`. 418. Guard 4197 `maven.a-climb-stops-at-the-aggregator-...`
  (`_reactor_root`): dedent; it uses the constant `_MAVEN` (187), its only reader, which becomes
  `_MAVEN_REACTOR = "sextant/ingress/detect/maven_reactor.py"`.
- **M6** `maven_classpath.py`. 313. Guard 1138 `detect.mavens-FILE-feeds-...` (`_from_maven`):
  dedent; `find` is `    return _classpath_entries(path / _CLASSPATH_FILE), None`. Tests:
  `test_source_rules.py`, new entry `"ingress/detect/maven_classpath.py": {"classpath"}`.
- **M7** `maven_run.py`. 178. Guards (`_ask_maven`): 1152 `detect.a-POM-with-nothing-built-...`
  dedent; 1165 `detect.a-STALE-file-...` dedent; 1178 `detect.a-reactor-CHILD-...` path. (1123
  `detect.mavens-OWN-classpath-...` is in `_module_of` and stays.) Tests, in
  `test_maven_detector.py`: `MavenDetector._maven_reason` -> `maven_run._maven_reason` (1775, 1784,
  1785); `maven_module.shutil` -> `maven_run.shutil` (1622, 1631, 1647, 1690, 1727, 1813, 1853,
  1899); `maven_module.subprocess` -> `maven_run.subprocess` (1587, 1703, 1751, 1836, 1882, 1930);
  line 9 imports `maven_run` and no longer `maven as maven_module`. `maven.py` no longer imports
  `shutil` or `subprocess`. `test_source_rules.py`, new entry `"ingress/detect/maven_run.py":
  {"classpath"}`; `maven.py` keeps its own (`classpath_reason`). Comments: "the way `gradle.py`
  recognises Gradle's" stays true until G2; 795, in `_ask_maven`, `maven_classpath._from_maven`.
  compare: the line "# that as its own reason (`_from_maven`). Its siblings' answers do not depend
  on".

compare: none at M1, M4, M5 and M6; at M2, M3 and M7 only the one comment line named there.
`MavenDetector.detect` patches (`tests/cli/test_app.py` 658-827, `tests/api/test_facade.py` 188)
stay valid.

### Python steps: `gradle.py`

- **G1** `gradle_model.py` (287; 285 after G-R joins a line). 220.
  Guards, all dedent: 1191 `a-GROUPED-gradle-project-...`, 1207
  `a-NESTED-no-group-...`, 1368 `a-TWO-VERSION-gradle-part-...` (`_identity`); 1221
  `a-gradle-source-roots-LANGUAGE-...`, 1469 `a-GENERATED-source-directory-...` (`_languages`); 1253
  `a-NO-GROUP-sibling-...`, 1382 `a-part-uses-the-VERSION-...`, 1396 `a-two-version-part-...`
  (`_sibling_roots`); 1411 `the-class-JARS-agp-lists-...`, 1554 `a-ONE-PROJECT-build-...`
  (`_repository_model`); 1424 `a-part-with-NO-JVM-TARGET-...` (`_module_of`).
  Tests, in `test_gradle_detector.py`: `GradleDetector._module_of` and
  `GradleDetector._repository_model` -> `gradle_model._...` (47 places),
  `gradle_module._records_by_path` -> `gradle_model._records_by_path` (12).
  `test_source_rules.py`, new entry
  `"ingress/detect/gradle_model.py": {"classpath"}`, and the docstring at 363. Docs: REQUIREMENTS.md
  416 cites `gradle.py` line 319 (the `subprocess.run`): cite `GradleDetector._run_once` by name.
  `api/analysis.py` 97 (`GradleDetector._classify` -> `gradle_model._classify`).
  Comments: 379, "`detect()`'s own `_invoke`" in `_repository_model` -> "`GradleDetector._invoke`".
  compare: the line "tests"), the same separation `detect()`'s own `_invoke` keeps for the".
- **G2** `gradle_parts.py`. 144. Guard 1455 `an-OFFLINE-PLUGIN-refusal-...` (`_is_offline_refusal`):
  path. (1328 `a-download-that-SUCCEEDED-...`, 1341 `SEVERAL-failed-parts-...`, 1355
  `a-part-that-FAILED-...` stay in `gradle.py`.) Tests: `gradle_module._assemble` (166, 184, 1404),
  `_failures_by_project` (1274, 1281, 1292), `_project_file_name` (991, 992, 993, 1254),
  `_read_json` (1562, 1569), `_OFFLINE_REFUSAL_SUBSTRING` (874) -> `gradle_parts._...`; the three
  e2e files that import `_OFFLINE_REFUSAL_SUBSTRING` from `detect.gradle`
  (test_gradle_android_fixture 29, test_gradle_part_failure 20, test_gradle_fixture_builds 35)
  import it from `detect.gradle_parts`. `test_source_rules.py` 414: the entry of `gradle.py` is
  replaced by `"ingress/detect/gradle_parts.py": {"classpath"}` (measured: `gradle.py` has no such
  word left). Comments: the module docstring of `gradle.py` (9, "`_assemble` joins the files" ->
  "`gradle_parts._assemble`"); `maven_run.py`, "the way `gradle.py` recognises" ->
  "`gradle_parts.py`"; `_assemble` in a comment of `gradle_model._module_of`. compare: the line "the
  target build's own scripts, and JVM warnings all pollute. `_assemble`".

### Renames (one commit per original file)

- **M-R** (19 names) and **G-R** (3 names): the lists below. Importers, tests, guard text and
  comments change in the same commit. Guard text: in M-R, 1138 (`CLASSPATH_FILE`) and 4197
  (`POM_NS`, both the `find` and its second line); in G-R, none. Tests: in M-R, none; in G-R,
  `gradle_model._repository_model` (6) and `gradle_parts._assemble` (3).
  `static_moves.py`, with each file of the group after `--files` (`maven*.py`, then `gradle*.py`).
  M-R: differing exactly `MavenDetector._module_of`, `_poms_read`, `_sibling_root_of`,
  `_inherited_model`, `_sibling_roots`, `_reactor_root`, `_reactor_modules` (they call a name whose
  new spelling is not the bare one); missing exactly `_library_roots`, `_parent_pom`, `_text`; new,
  the three new spellings; two docstring or comment lines of `maven_reactor.py` that name
  `_parent_pom`. G-R: none (30 bodies identical).

### Parts

- **11B** = J1-J9 (9 steps, about 960 moved code lines). End: `java_step.sh --pins`, `tests/e2e`.
- **11C** = J10-J16 (7 steps, about 685 moved, plus the `state.` rewrite of 70 places). End:
  the same.
- **11D** = M1-M7, G1, G2 (9 steps, about 1,040 moved). End: the 9 [facts] runs, the detector tests,
  `tests/e2e`.
- **11E** = M-R, G-R; the "As built" section of this map; the mentions left in docs and comments;
  the ratchet lists (measured); `scripts/guard_check.py` on the guards named above (21 anchors); the
  full suite.
- **11F** = the group gates on the reviewed head: `facts_diff.py` on the fixtures and the 13 Python
  pins; `field_check.py` on the 19 pins; `java_step.sh --pins` (`./gradlew test` and the comparison
  with `g8-base.jar`); the HA memory peak, at most 9.91 GB; and the body of PR 11.

---------------------------------------------------------------------------------------------------
## Names that cross modules after the moves (Python)

Bare name unless marked `*` (ruling 4C: the bare name is already a local or a parameter in a
module that reads it; scanned on the prototype). A name only tests reach keeps its `_`.

- **maven (19):** `POM_NS`, `text_of`, `coordinate_of`, `coordinates_of`, `parsed_pom`, `_text` ->
  `required_text`* (a local `text` in `maven._walk`; it raises where `text_of` gives `None`),
  `_parent_pom` -> `parent_pom_of`* (a local in `_reactor_root` and `_reactor_modules`);
  `repository_layout`, `local_repository_archive`, `local_repository_pom`; `inherited_model`,
  `resolved_dependencies`; `_library_roots` -> `library_roots_of`* (a local and a keyword in
  `_module_of`); `sibling_roots`, `reactor_root`; `CLASSPATH_FILE`, `classpath_is_current`,
  `from_maven`; `ask_maven`.
- **gradle (3):** `repository_model`, `assemble`, `is_offline_refusal`.
- Reached by tests only, keep `_`: `gradle_model._module_of`, `_records_by_path`;
  `gradle_parts._read_json`, `_project_file_name`, `_failures_by_project`,
  `_OFFLINE_REFUSAL_SUBSTRING`; `gradle._compose_argv`, `_distribution_absent_message`,
  `_is_distribution_absent`, `_init_script`; `maven_run._maven_reason`.

Java: the names in bold in sections 3 and 4. No Java name changes except
`ClassScanner.collectAnnotationUse`, which is deleted.

## Docs that name the four files

- They stay true: M02-detector.md 15, 16, 96, 430-432; COVERAGE.md 379, 1593, 4154
  (`MethodFlowTest.java` keeps its name); `ports/detector.py` 75; `detect/python.py` 3;
  `sextant-model.init.gradle` (`GradleDetector`); `test_accessor_shapes.py` 88, 92,
  `test_generic_shapes.py` 69, `fact_queries.py` 710, FieldWriteScanTest 28 (the scanner still
  emits these); `test_project_register.py` 48 (`maven.py` is the evidence file of M02).
- Closed entries of docs/open-issues.md (927, 1902, 1963, 2512, 2636, 2685, 2696) say what the code
  was when they closed: they stay, as records do (docs/superpowers/, docs/research/ except "As
  built" and line citations, CHANGELOG.md, scripts/probes/).
- The test classes `MethodFlowTest`, `MethodFlowDominatorTest` and `ClassScannerTest` keep their
  names: a test edit changes only imports, patch targets, source paths and, above, a comment.

## Not a pure move

- J1: `ClassScanner`'s constructor builds a `SymbolNames` (1 line).
- J10: `ClassScanner.collectAnnotationUse` is deleted; `TypeHeaders` calls the method it called.
- J10, J13-J16: `Visitor`'s constructor builds the collaborators (5 lines in all), in this order:
  `annotations`, `symbols`, `fields`, `methods`, `type`. No output order changes: `lines`
  stays one list, and ASM calls the same callbacks in the same order. J12: `state` is built by the
  initializer of its field.
- J11: `signatureJson` gets one parameter. J14: `visitField` gets two.
- M7: `_ask_maven` loses `self`.

Not in this refactor: the 10 `emit` overloads (each calls a longer one with more `null`) would be
better as one method with named values. They move as they are.

## Map corrections (11A)

1. **Sizes.** The four totals of the draft are right; its method sizes are 1 high (they count the
   decorator). Every number here is from `scripts/code_lines.py`. The ratchet steps are listed; none
   raises an entry.
2. **Calls, Python.** `_parent_pom` calls 5 module helpers (the draft: "nothing in the class"), so
   it is in `maven_pom.py`, not the model; `_resolved_dependencies` belongs to the model, not to the
   libraries; `_interpolated` and `_properties` are read by the model only; `_ResolvedClasspath` is
   read by the classpath reader, not the libraries; `_text` has readers in three modules.
   `gradle._clear` is read by `_invoke`, not by `_assemble`. `TYPE_CHECKING`: there is none.
3. **Calls, Java.** There is no cycle "F5 <-> F6 through `argument`": `concatTemplate` does not call
   it and `lambdaArgument` has one reader, `producerJson`, so it goes to `ArgumentJson` and
   `ArgumentEntry.java` is dropped. Two cycles the draft missed: `FlowGraph` <-> `Dominance` (one
   file now) and the files `ClassScanner` <-> `MethodFlow` (through `disambiguatorOf`; J1).
4. **Readers.** `implementationOf` goes with `callSites`, `isReturn` and `isSite` with `FlowGraph`,
   `constantJson` with `visitField`, `typeParametersJson` with `emit`, the Gradle run helpers with
   `_run_once`; `sourceId`, `parameterIndex` and `receiverFieldOf` go with `callSites`,
   `concatTemplate` and `isInstanceHandle` with `producerJson` (fix round 1). The draft's
   `gradle_build.py` is `gradle_parts.py`, with fewer names.
5. **State.** Both detectors are stateless (proved above). The draft said `visitMethod` writes
   `kotlinLambdaClass`: `visit` writes it, `visitMethod` writes 4 other fields.
6. **Jobs.** Sentences with "and" are gone; `maven_repository.py`, `SymbolNames`, `SymbolFacts`,
   `MethodReturnFacts` are new. `ClassFacts` holds state only: the draft gave it the `emit` family
   too. Only the three classes that read 7 to 9 of its 19 fields hold it.
7. **No old path kept.** The draft's delegates on `MethodFlow` and `ClassScanner`, its re-exports in
   `gradle.py` and its one-line statics are dropped; every test is listed with its new target.
8. **`Target` cannot be a top-level class** (it breaks the Kotlin tests): `CallTargets`.
9. **Names.** 19 Maven and 3 Gradle names, 3 of them not bare (the draft: "about 14").
10. **Guards.** 21 anchors (the draft counted 5 and 18): 6 into `maven.py`, 15 into `gradle.py`; 15
    need new text and not only a new path, 2 a new path, 4 stay.
11. **Tests the draft did not list:** `test_source_rules.py` and `test_language_confinement.py`
    record the file that may say `java.version` or `classpath`. The file list of the ledger test
    needs `MethodFacts.java`; the draft named three files.
12. **Order, checks and parts** are new: `java_step.sh`, `extractor_diff.py`, `java_moves.py` and
    `static_moves.py`, each tried with planted changes that it reports.

## As built (2026-12-15)

- **Files: 29** (25 new ones; the four files keep their names), 3400 code lines in all (the four
  had 3180; the difference is mostly import blocks, class headers and constructors). Largest:
  `FlowGraph.java` 312; no file is over 500 and none of the group is in `test_file_size.py`, whose
  two lists are empty. Code lines at the head (`scripts/code_lines.py`):
  - Maven (851): `maven_repository` 8, `maven_pom` 62, `maven_model` 203, `maven_libraries` 63,
    `maven_reactor` 96, `maven_classpath` 109, `maven_run` 132, `maven` 178;
  - Gradle (508): `gradle_model` 285, `gradle_parts` 79, `gradle` 144;
  - from `MethodFlow.java` (1108): `CallTargets` 29, `ValueSources` 27, `IndyArguments` 15,
    `FlowGraph` 312, `ArgumentJson` 241, `CallSiteFacts` 190, `MethodReturnFacts` 50,
    `FieldWriteFacts` 196, `MethodFlow` 48;
  - from `ClassScanner.java` (933): `SymbolNames` 28, `AnnotationFacts` 173, `MethodSignatures`
    113, `ClassFacts` 24, `SymbolFacts` 125, `FieldFacts` 83, `MethodFacts` 203, `TypeFacts` 64,
    `ClassScanner` 120. Three of them are 1 over the map: a header that the map has on one line
    is on two.
- **Functions over 100 code lines: 1**, `MethodFacts.visitMethod` 160, listed at that size and
  whole.
- **Order as run:** J1-J9 (11B), J10-J16 (11C), M1-M7, G1, G2 (11D), M-R, G-R and one commit of
  docs and comments (11E), as the map orders them. Three commits more than the steps, each
  after a review: one of comments, layout and two `private` modifiers (`FlowGraph.loopGroups` and
  the constructor of `Dominance`) before J10 (11C), one of comments and docs before M1 (11D), one
  of comments and docs after 11E's own.
  `main` was merged before M-R; it brought no Java change and no change in `ingress/detect/`.
- **Renames: 22 crossing names are public** (ruling 4C-names): Maven 19, Gradle 3. Three are not
  the bare name: `required_text`, `parent_pom_of`, `library_roots_of`. An AST scan after G-R finds
  0 private names of a g8 Python module that another `src` module imports or reaches.
- **Map corrections:**
  - "Docs that name the four files" says that M02-detector.md 430-432 stay true. They did not:
    since 2026-10-21 `maven_run` asks Maven for the classpath, offline first, and the POM reading is
    the labelled fallback. M02, the header of `maven_model.py`, the docstrings of `MavenDetector` and
    `gradle.py`, a comment in `maven.py` and two in `gradle_model.py`, and `field_check.py` said the
    old thing and are corrected.
  - The same section keeps `ClassScanner` in five places as the name of the scanner. Three say which
    class makes the symbol, the key or the rule, so they name that class now: FieldWriteScanTest 28
    (`MethodFacts`), `test_accessor_shapes.py` 92 (`MethodSignatures`) and `fact_queries.py` 708
    (`SymbolFacts`). `test_accessor_shapes.py` 88 and `test_generic_shapes.py` 69 stay. A comment in
    `FieldWriteFacts`, in no list, names `MethodFacts` for the same reason. NestedAnnotated 12,
    which J10 keeps as history, also says that `useCollectingVisitor` is in `AnnotationFacts` now.
  - In no step list and corrected in 11E: the comments that named a definition of another module
    with its bare name (`maven_model`, `maven_libraries`, `maven_classpath`, `maven_run`,
    `gradle_model`, `gradle_parts`), "seventeen rounds" in `maven_model.py` (the cap is 8), the
    reasons in `test_source_rules.py`, the register row of GUIDELINES.md 298
    (`maven_model.py::_MAX_INHERITANCE_DEPTH`), COVERAGE.md 3119 (`library_roots_of`), and
    `_NOT_YET` in `test_file_size.py`, which had no reader after G1.
