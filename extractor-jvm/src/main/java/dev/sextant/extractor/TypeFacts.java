package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import org.objectweb.asm.Opcodes;

/** Emits the class's own symbol fact. */
final class TypeFacts {
    private final List<String> lines;
    private final SymbolNames names;
    private final ClassFacts state;
    private final SymbolFacts symbols;

    TypeFacts(List<String> lines, SymbolNames names, ClassFacts state, SymbolFacts symbols) {
        this.lines = lines;
        this.names = names;
        this.state = state;
        this.symbols = symbols;
    }

    /** Capability 9.14: the parameterized superinterface references
     *  {@link TypeRefs#genericInterfacesFromSignature} recovers, applied to this
     *  class's own signature. Null — never an empty array — when nothing declared
     *  here is generic, the same "absent key means none" rule {@link
     *  #interfaceSymbolsJson} states for the erased list. */
    private String genericInterfacesJson(String sig) {
        List<String> generic = TypeRefs.genericInterfacesFromSignature(sig);
        return generic.isEmpty() ? null : JsonOut.array(generic);
    }

    /** Capability 9.13: D00 §4's `relationship_kind: extends`, made real. CP-3 found
     *  no fact recording it at all — `interfaces` erases every implemented type, and
     *  `supertype` (see `visitEnd`) captures a superclass ONLY when its signature is generic,
     *  so a plain {@code class Foo extends Bar} produced nothing naming {@code Bar}.
     *  The class file's own {@code super_class} constant-pool entry — {@code
     *  superName}, always present in ASM's {@code visit} whether or not the class
     *  carries a {@code Signature} attribute — is what closes the gap.
     *
     *  <p>Null for {@code java.lang.Object}. JVMS 4.1 gives every INTERFACE this same
     *  entry though no interface "extends" it, and every class with no declared
     *  superclass gets it implicitly, so writing it would put a superclass reference
     *  on every interface and every root class in a module and say nothing with any
     *  of them — the same "nothing generic, nothing captured" rule {@link
     *  TypeRefs#genericSuperclassFromSignature} states, applied to the one case that
     *  carries no information either way. */
    private String erasedSuperclassJson(String superName) {
        if (superName == null || "java/lang/Object".equals(superName)) return null;
        return JsonOut.string(names.symbolOf(superName + "#"));
    }

    /** `implemented_interfaces`: the interface array ASM hands {@code visit},
     *  converted to the same symbol grammar every class-level reference uses
     *  ({@link SymbolNames#symbolOf}), in declaration order. Null — never an empty array —
     *  for a class implementing none, so an absent key means "none" rather than
     *  an empty array a consumer has to special-case identically. */
    private String interfaceSymbolsJson(String[] ifaces) {
        if (ifaces == null || ifaces.length == 0) return null;
        List<String> symbols = new ArrayList<>();
        for (String iface : ifaces) symbols.add(JsonOut.string(names.symbolOf(iface + "#")));
        return JsonOut.array(symbols);
    }

    /** D00 §4's construct kinds carry `enum` beside `class` and `interface`, and
     *  the type's own fact is the only place the distinction survives: a type
     *  reference to an enumeration is indistinguishable from a reference to a
     *  record. Called `class`, a closed set of constants is expanded structurally
     *  by a consumer that has no way to know better, and each constant becomes a
     *  field of a payload nobody sends — where D00 §5b's `enum` wire type says the
     *  whole thing in one value.
     *
     *  <p>The interface test comes first because an annotation type is both, and
     *  the enum test before the fallback because an enum is a class in the JVM's
     *  own model. */
    private String constructKindOf(int access) {
        // BEFORE the interface test, because an annotation type carries
        // ACC_INTERFACE too — `@interface` compiles to an interface extending
        // java.lang.annotation.Annotation. Tested second, every `@interface` in
        // the estate reported `construct_kind: "interface"`, which is the
        // distinction §8.1 rule 5 says to follow where the provider makes one:
        // the flag exists precisely to tell them apart.
        if ((access & Opcodes.ACC_ANNOTATION) != 0) return "annotation";
        if ((access & Opcodes.ACC_INTERFACE) != 0) return "interface";
        // `ACC_ENUM` alone is not "is an enum type". javac sets it on the
        // ANONYMOUS class it generates for an enum constant with a body, whose
        // superclass is the enum rather than `java/lang/Enum` — and
        // `Class.isEnum()` refuses to call those enums for exactly that reason.
        // Measured across 1,681 cached jars: 16,563 real enum types and 5,895
        // classes carrying the flag that are not one, a quarter of every row the
        // `enum_types` query returns. kotlinc does not set the bit on its
        // equivalent at all, so the two compilers already disagree and reading
        // the flag alone follows one of them.
        if ((access & Opcodes.ACC_ENUM) != 0 && "java/lang/Enum".equals(state.superName)) {
            return "enum";
        }
        // W7. JVMS 4.7.30's `Record` attribute is what says a type is a record,
        // and its presence is the whole signal. `record` has been in
        // D00 §4's closed set since it was written and had NO producer — every
        // record in the estate reported `class` — which is the "declared, never
        // read" shape §2.3's ledger exists to catch, reached from the other side.
        // `ACC_RECORD` is ASM reporting the `Record` attribute's PRESENCE — it is
        // not a JVMS class access flag, it is synthesised from the attribute, which
        // is exactly the question being asked.
        //
        // This was two signals before: a flag set from `visitRecordComponent`, plus
        // a `java/lang/Record` superclass test to cover what the first missed.
        // `visitRecordComponent` fires once per COMPONENT, so `record Empty() {}`
        // never fired it while carrying the attribute — 16 such classes in the local
        // dependency cache, in Hibernate and Spring Boot, and a marker record is the
        // shape a sealed hierarchy uses most. Both approximations are gone; the
        // ledger's own test is what surfaced that ASM states it directly.
        if ((access & Opcodes.ACC_RECORD) != 0) return "record";
        return "class";
    }

    /** A TYPE's declaration modifiers (W7). Always written, both keys, for the
     *  reason D00 §5a gives for a field's: an absent one cannot be told apart
     *  from a scanner that does not report it.
     *
     *  <p>`abstract` and `final` are the two a caller can act on — one says the
     *  type cannot be instantiated, the other that nothing can extend it — and
     *  they are the flags a sealed hierarchy and a value type both turn on. */
    private String typeModifiersJson(int access) {
        TreeMap<String, String> modifiers = new TreeMap<>();
        modifiers.put("abstract", String.valueOf((access & Opcodes.ACC_ABSTRACT) != 0));
        modifiers.put("final", String.valueOf((access & Opcodes.ACC_FINAL) != 0));
        modifiers.put("deprecated", String.valueOf((access & Opcodes.ACC_DEPRECATED) != 0));
        return JsonOut.object(modifiers);
    }

    /** The deferred class symbol, inserted at index 0 so the fact stream is
     *  byte-for-byte the order it always was (`symbols.seq` IS that order).
     *  It is emitted HERE rather than in `visit` because the attributes that
     *  answer "what encloses this class" — `EnclosingMethod` and
     *  `InnerClasses` — only arrive afterwards. */
    void visitEnd() {
        // `InnerClasses` supplies the NESTING flags only. It was replacing the
        // class-file flags wholesale, and `SymbolFacts.emit` derives `visibility` from
        // ACC_PUBLIC — so a PROTECTED nested type, which javac writes as
        // ACC_PUBLIC in the ClassFile and ACC_PROTECTED in this table,
        // flipped from `public` to `other`. Nesting is what this attribute
        // knows; visibility is not its question.
        //
        // (The comment that used to sit here had the mechanism backwards:
        // a PRIVATE nested class is written package-private at the top
        // level, so it is `protected` where the two disagree in the
        // ACC_PUBLIC direction.)
        // A `package-info.class` is not a type either: it is the reserved file
        // class javac compiles a package's ANNOTATIONS onto, and emitting a `class`
        // symbol for it put a type into the graph that no source declares. Its
        // annotation facts stay — `shapes/nullability.py` reads a package-level
        // scope through exactly this target — and only the invented symbol goes.
        // The NAME is not the evidence — a legitimate class can be called
        // `package-info` (Kotlin backticks allow it, and a hyphen is a legal JVM
        // unqualified name). What javac's file class STATES is
        // `ACC_INTERFACE | ACC_SYNTHETIC` with no members at all, and requiring
        // that matters twice over: suppressing the type of a real class would
        // leave its methods behind with an `enclosing` naming a symbol that does
        // not exist, because this runs at `visitEnd` and they are already emitted.
        //
        // Both spellings of the name, so the default package is not a hole — and
        // it is the dangerous one: `shapes/nullability.py` strips `package-info#`
        // to recover the package a scope claims, and in the default package that
        // leaves the module prefix, a prefix of EVERY symbol in the module.
        boolean isPackageFileClass = state.typeSymbol != null
            && (state.typeSymbol.endsWith("/package-info#") || state.typeSymbol.endsWith(" package-info#"))
            && (state.classAccess & (Opcodes.ACC_INTERFACE | Opcodes.ACC_SYNTHETIC))
                == (Opcodes.ACC_INTERFACE | Opcodes.ACC_SYNTHETIC);
        if (isPackageFileClass) return;
        // A module descriptor states `ACC_MODULE`, and states it in the bytes
        // rather than in the file name. Matching the name instead silently
        // deleted any class whose file happened to end that way — measured, a
        // Kotlin class named `Xmodule-info` produced zero documents, zero facts
        // and an EMPTY `uncovered`, which is the silent-success hole `Main`'s own
        // comment says was closed. Suppressed here rather than skipped there, so
        // the document is still written and counted.
        if ((state.classAccess & Opcodes.ACC_MODULE) != 0) return;
        int access = state.classAccess;
        // The construct kind is read from the class file's OWN access word, not
        // from the `access` word of the `InnerClasses` entry. Measured over javac 21 output for a nested
        // interface, enum, @interface, record and plain class: the two words
        // agree on ACC_INTERFACE, ACC_ENUM and ACC_ANNOTATION, and differ on
        // ACC_RECORD, which only the class file's word carries — ASM synthesises
        // it in `visit` from JVMS 4.7.30's `Record` attribute, and the
        // `InnerClasses` table has no attribute to synthesise it from. Routing
        // the kind through that word therefore reported every NESTED record
        // as `class`: 1,262 of the 1,739 records in the local dependency cache,
        // 73%. That word answers nesting and visibility, which is what
        // JVMS 4.7.6 knows; it does not answer what the type IS.
        symbols.emit(state.typeSymbol, constructKindOf(access), state.enclosingSymbol, null, access, null,
                     typeModifiersJson(access),
                     TypeRefs.genericSuperclassFromSignature(state.classSignature),
                     interfaceSymbolsJson(state.classInterfaces),
                     genericInterfacesJson(state.classSignature), erasedSuperclassJson(state.superName), null,
                     symbols.typeParametersJson(state.classSignature), 0, 0,
                     state.permittedSubclasses.isEmpty() ? null : JsonOut.array(state.permittedSubclasses));
        // `SymbolFacts.emit` appends, and this one belongs FIRST — a class's own symbol
        // precedes its members in every fact file, and `symbols.seq` is that
        // order. Moving the appended line is simpler than redirecting where
        // `SymbolFacts.emit` writes: swapping the destination field left a window where
        // anything else appending during the call would have landed in the
        // wrong list.
        lines.add(0, lines.remove(lines.size() - 1));
    }
}
