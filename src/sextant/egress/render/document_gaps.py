"""Holds the text of each known gap the document names."""

_GAPS = [
    "An @HttpExchange interface implemented server-side is still reported outbound.",
    (
        "Base addresses built by computation — concatenation, setter injection, "
        "a method's return value — are not traced; only a directly-read field or "
        "property reaches configuration."
    ),
    (
        "Configuration constructed in code is read only in a form a catalog states — a "
        "settings module, a settings class; a config factory or any other form is not read."
    ),
    (
        "A trace is reachability, never execution: branches are not distinguished, "
        "two return statements are two possible answers rather than the one that "
        "runs, and no step is asserted to have happened."
    ),
    "The structure diagram covers contract types only: inheritance edges are not extracted.",
    (
        "A trace stops where this workspace read no body, and `Stop` says `boundary` "
        "whether that body is a third-party library, the JDK, a data-access API or a "
        "SIBLING BUILD MODULE. `Reaches` classifies the ones a catalog knows, so a "
        "data-access call is no longer indistinguishable from a JDK one — but the "
        "SIBLING MODULE is the case that under-reports and it is not separated: a body "
        "exists somewhere, in a workspace this one does not hold, and on a multi-module "
        "build it is where a response is composed."
    ),
    (
        "A method is expanded once per trace, not once per route to it: a second "
        "route to the same method reads `revisited` and its calls are shown at the "
        "first, so a path through a trace is not always followable to a terminal."
    ),
    (
        "A root is a handler this module exposes or schedules. A functional route "
        "carries no handler symbol, so it produces no root and gets no trace; a "
        "program entry point has no producer at all, so a module whose only "
        "starting point is a batch job or a command-line tool gets none either."
    ),
    (
        "Maven profiles and transitive dependencies are not resolved: the "
        "detector reads pom.xml files instead of asking Maven to resolve them. "
        "Parent inheritance, reactor `<modules>` discovery, "
        "`<dependencyManagement>`, imported BOMs and `${property}` "
        "interpolation ARE read — but a dependency declared inside a profile, "
        "and one that reaches the module only through another artifact's own "
        "dependencies, are absent from the recorded set."
    ),
    (
        "Catalogs are matched to modules only where the framework rule is "
        "conditional on the library being present: `detect.coordinates` is read, "
        "and such a catalog is skipped with a reason where the module's build "
        "declares none of them. Every other catalog still runs against every "
        "module whether or not the module depends on that framework — and a "
        "framework reaching a module only as another artifact's own transitive "
        "dependency cannot be told apart from an absent one."
    ),
    (
        "Module classification reads only a container file and a declared main "
        "class: a module showing neither is reported `undetermined` rather than "
        "weighed against the rest of the evidence."
    ),
    (
        "Endpoint request and response contracts are scoped to the catalog "
        "that produced them. Shape expansion itself is not: a payload type "
        "reachable from several catalogs is still expanded once, under "
        "whichever catalog's rules reach it first, not necessarily the ones "
        "that produced the endpoint referencing it. The shipped catalogs do "
        "not declare identical rules, so a wrapper type one of them unwraps "
        "and another does not can be named below as unexpanded even where the "
        "shape behind it was expanded correctly."
    ),
    (
        "Reactive and lambda flow is recorded but not traced: calls inside "
        "flatMap and map derive endpoints, and a functional route's handler "
        "resolves, but the sequence between reactive calls — and the "
        "payloads read inside a functional handler's body — await the call "
        "graph."
    ),
    (
        "A bytes-only channel whose payload is parsed further than one "
        "delegation hop from its handler is not bound: the parse is found "
        "and listed as an open question instead, because a flow followed "
        "further than it was observed is an assumption, not a fact."
    ),
    (
        "A bytes-only channel whose payload reaches two different parses "
        "binds neither: two answers about one wire is a question for a "
        "reader, and picking the one that sorts first would publish a "
        "coin toss as a contract."
    ),
]
