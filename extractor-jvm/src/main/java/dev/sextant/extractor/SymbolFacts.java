package dev.sextant.extractor;

import java.util.List;
import java.util.TreeMap;
import org.objectweb.asm.Opcodes;

/** Emits the {@code symbol} fact of one declaration. */
final class SymbolFacts {
    private final String documentId;
    private final List<String> lines;
    private final SymbolNames names;
    private final ClassFacts state;

    SymbolFacts(String documentId, List<String> lines, SymbolNames names, ClassFacts state) {
        this.documentId = documentId;
        this.lines = lines;
        this.names = names;
        this.state = state;
    }

    /** Whether a `construct_kind` names a TYPE rather than one of its members.
     *  Spelled once because three class-level attributes ride on the type's fact
     *  and `emit` is shared with fields and methods. */
    private static boolean isType(String constructKind) {
        return "class".equals(constructKind)
            || "interface".equals(constructKind)
            || "annotation".equals(constructKind)
            || "enum".equals(constructKind)
            || "record".equals(constructKind);
    }

    /** JVMS 4.1's four access levels — `public`, `protected`, package (no keyword,
     *  no bit of its own) and `private` — read from the one JVM access word every
     *  method, field and type carries (`G-73`). Tested `PUBLIC` before `PROTECTED`
     *  before `PRIVATE` because the three bits are mutually exclusive by
     *  construction (JVMS 4.1, 4.5, 4.6): javac never sets two, so the order only
     *  matters for the one case nothing sets any of them, which is what makes
     *  `package` the fallback rather than a fourth bit to test.
     *
     *  <p>For a NESTED type this reads the CLASS FILE's own word, which is the
     *  coarse one — a `private` or `protected` nested type states that modifier
     *  in `InnerClasses` (JVMS 4.7.6) only, and the class file itself writes a
     *  private nested type package-private and a protected one public. Recovering
     *  the source modifier is `OI-51`; until then a nested type's visibility is
     *  its outer word. */
    private String visibilityOf(int access) {
        if ((access & Opcodes.ACC_PUBLIC) != 0) return "public";
        if ((access & Opcodes.ACC_PROTECTED) != 0) return "protected";
        if ((access & Opcodes.ACC_PRIVATE) != 0) return "private";
        return "package";
    }

    /** W5: the formal type parameters a class or method declares, with their bounds
     *  (D00 §5a) — null, never `[]`, when the declaration has none, so `emit` leaves
     *  the key off entirely rather than writing an empty list onto every fact.
     *
     *  <p>One helper for both, because they are one question: `class Box<T>` and
     *  `<K> Map<K,V> pair(K)` declare type parameters by the identical signature
     *  grammar, and a consumer binding `T` should not have to ask which construct it
     *  is holding first. */
    String typeParametersJson(String genericSignature) {
        List<String> declared = TypeRefs.typeParametersFromSignature(genericSignature);
        return declared.isEmpty() ? null : JsonOut.array(declared);
    }

    private void emit(String symbol, String constructKind, String enclosing, String signature, int access) {
        emit(symbol, constructKind, enclosing, signature, access, null, null, null, null);
    }

    void emit(String symbol, String constructKind, String enclosing, String signature, int access,
               String ext, String modifiers) {
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, null, null);
    }

    private void emit(String symbol, String constructKind, String enclosing, String signature, int access,
                       String ext, String modifiers, String supertype) {
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, supertype, null);
    }

    private void emit(String symbol, String constructKind, String enclosing, String signature, int access,
                       String ext, String modifiers, String supertype, String interfaces) {
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, supertype, interfaces,
             null, null);
    }

    private void emit(String symbol, String constructKind, String enclosing, String signature, int access,
                       String ext, String modifiers, String supertype, String interfaces,
                       String genericInterfaces, String superclass) {
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, supertype,
             interfaces, genericInterfaces, superclass, null);
    }

    private void emit(String symbol, String constructKind, String enclosing, String signature, int access,
                       String ext, String modifiers, String supertype, String interfaces,
                       String genericInterfaces, String superclass, String annotationDefault) {
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, supertype,
             interfaces, genericInterfaces, superclass, annotationDefault, null);
    }

    private void emit(String symbol, String constructKind, String enclosing, String signature, int access,
                       String ext, String modifiers, String supertype, String interfaces,
                       String genericInterfaces, String superclass, String annotationDefault,
                       String typeParameters) {
        // 0/0 — no lines stated. A field reaches here through the shorter
        // overloads, and a field carries no `LineNumberTable` of its own
        // (JVMS 4.7.12 lives inside `Code`). A type calls the 16-parameter
        // overload and passes 0, 0 itself; a method passes its own lines.
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, supertype,
             interfaces, genericInterfaces, superclass, annotationDefault, typeParameters, 0, 0);
    }

    private void emit(String symbol, String constructKind, String enclosing, String signature, int access,
                       String ext, String modifiers, String supertype, String interfaces,
                       String genericInterfaces, String superclass, String annotationDefault,
                       String typeParameters, int lineStart, int lineEnd) {
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, supertype,
             interfaces, genericInterfaces, superclass, annotationDefault, typeParameters,
             lineStart, lineEnd, null);
    }

    void emit(String symbol, String constructKind, String enclosing, String signature, int access,
               String ext, String modifiers, String supertype, String interfaces,
               String genericInterfaces, String superclass, String annotationDefault,
               String typeParameters, int lineStart, int lineEnd, String permits) {
        emit(symbol, constructKind, enclosing, signature, access, ext, modifiers, supertype,
             interfaces, genericInterfaces, superclass, annotationDefault, typeParameters,
             lineStart, lineEnd, permits, null);
    }

    void emit(String symbol, String constructKind, String enclosing, String signature, int access,
               String ext, String modifiers, String supertype, String interfaces,
               String genericInterfaces, String superclass, String annotationDefault,
               String typeParameters, int lineStart, int lineEnd, String permits,
               String bridgeOf) {
        TreeMap<String, String> fact = new TreeMap<>();
        fact.put("kind", JsonOut.string("symbol"));
        fact.put("document_id", JsonOut.string(documentId));
        fact.put("symbol", JsonOut.string(symbol));
        fact.put("construct_kind", JsonOut.string(constructKind));
        fact.put("enclosing", enclosing == null ? "null" : JsonOut.string(enclosing));
        fact.put("signature", signature == null ? "null" : signature);
        fact.put("visibility", JsonOut.string(visibilityOf(access)));
        fact.put("line_start", String.valueOf(lineStart));
        fact.put("line_end", String.valueOf(lineEnd));
        if (ext != null) fact.put("ext", ext);
        if (modifiers != null) fact.put("modifiers", modifiers);
        if (supertype != null) fact.put("supertype", supertype);
        if (interfaces != null) fact.put("interfaces", interfaces);
        if (genericInterfaces != null) fact.put("generic_interfaces", genericInterfaces);
        if (superclass != null) fact.put("superclass", superclass);
        if (annotationDefault != null) fact.put("annotation_default", annotationDefault);
        // W5. Emitted only when the declaration HAS formal type parameters, the same
        // "nothing generic, nothing captured" rule `supertype` and `generic_interfaces`
        // already follow — most classes and nearly every method declare none, and an
        // empty list on all of them says nothing with a key on every fact.
        if (typeParameters != null) fact.put("type_parameters", typeParameters);
        // Emitted only for a SEALED type — every other class permits nothing, and an
        // empty list on all of them says nothing with a key on every fact (the same
        // rule `supertype` and `generic_interfaces` follow).
        if (permits != null) fact.put("permits", permits);
        // The name of the declared function this method stands for, on two shapes
        // and no other: a Kotlin `$default` bridge (`OI-81`), beside the
        // `synthetic: true` its modifiers already say, and a static body inside a
        // `$DefaultImpls` holder (`kotlin-defaultimpls`), whose class carries
        // `implements_default_of` below. Absent on every other fact, the same
        // "nothing to say, no key" rule as `permits`. Both stay published as their
        // own symbols: a call site names each by its own descriptor, and this is
        // what lets a consumer follow it back.
        if (bridgeOf != null) fact.put("bridge_of", bridgeOf);
        // On the TYPE's own fact, never on its members — these are class-level
        // attributes, and `emit` is shared with fields and methods. Gated on the
        // construct being a type rather than on `class` specifically: a nested
        // interface, record, enum or annotation has a nest host just the same.
        if (isType(constructKind)) {
            if (state.nestHost != null) fact.put("nest_host", JsonOut.string(state.nestHost));
            // `kotlin-defaultimpls`: the interface whose default bodies this class
            // holds — all three conjuncts `KotlinDefaultImpls` states, the last of
            // them (every method static with the interface at slot 0, and at least
            // one) settled while the methods were visited. Spelled as `enclosing` and
            // `interfaces` spell a type, and for the holder it names the same type
            // `enclosing` does; the KEY is the statement.
            if (state.defaultImplsOf != null && state.defaultImplsMethods > 0 && state.defaultImplsShape) {
                fact.put("implements_default_of", JsonOut.string(names.symbolOf(state.defaultImplsOf + "#")));
            }
            // R2: the body method of a Kotlin lambda class — `invokeSuspend` where the
            // class declares one (a suspend lambda's `invoke` only builds the
            // continuation), else the one non-synthetic `invoke` (the erased
            // `invoke(Object)` is the compiler's bridge). A function reference class has
            // no `invokeSuspend`, suspend or not: its typed `invoke` is the body, and
            // that body's own call to the referenced function is the trace layer's to
            // follow — the fact states the object the framework invokes, not the method
            // it delegates to. Absent on every other type and on a lambda class with
            // neither — an unreadable one is left alone.
            if (state.kotlinLambdaClass) {
                String body = state.lambdaInvokeSuspend != null ? state.lambdaInvokeSuspend : state.lambdaTypedInvoke;
                if (body != null) fact.put("lambda_body", JsonOut.string(body));
            }
            if (!state.nestMembers.isEmpty()) fact.put("nest_members", JsonOut.array(state.nestMembers));
            if (!state.unreadAttributes.isEmpty()) {
                fact.put("unread_attributes", JsonOut.array(List.copyOf(state.unreadAttributes)));
            }
        }
        lines.add(JsonOut.object(fact));
    }
}
