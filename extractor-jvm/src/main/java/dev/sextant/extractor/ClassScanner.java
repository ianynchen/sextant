package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import java.util.function.Consumer;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.FieldVisitor;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

/** Reads one class file and emits symbol facts as JSONL lines. */
public final class ClassScanner {
    private final SymbolNames names;

    public ClassScanner(String coordinates, String version) {
        this.names = new SymbolNames(coordinates, version);
    }

    public List<String> scan(byte[] classBytes, String documentId) {
        return scan(classBytes, documentId, reason -> {});
    }

    /** {@code onKotlinMetadataUnsupported} fires when this class's own {@code @Metadata}
     *  named a compiler version {@code kotlin-metadata-jvm} does not understand — the
     *  library's supported version always trails the compiler's, so this is the ordinary
     *  path for a module built on a newer Kotlin, not a corrupt class file. The class is
     *  still scanned in full; only its Kotlin-declared nullability is unavailable, and
     *  the caller decides what "unavailable" means for coverage reporting (Main does, at
     *  the class-file level M03/FR-17 requires). */
    public List<String> scan(byte[] classBytes, String documentId,
                              Consumer<String> onKotlinMetadataUnsupported) {
        return scan(classBytes, documentId, onKotlinMetadataUnsupported, sourceFile -> {});
    }

    /** {@code onSourceFile} receives the {@code SourceFile} attribute (JVMS 4.7.10) — the
     *  NAME of the file this class was compiled from, with no directory part.
     *
     *  <p>Reported out rather than turned into a fact here, because the caller is what
     *  knows the class's location on disk and therefore the only place the two halves of
     *  a source PATH can be joined. Absent for a class compiled with debug information
     *  stripped, in which case the caller keeps deriving what it can. */
    public List<String> scan(byte[] classBytes, String documentId,
                              Consumer<String> onKotlinMetadataUnsupported,
                              Consumer<String> onSourceFile) {
        List<String> lines = new ArrayList<>();
        new ClassReader(classBytes)
            .accept(new Visitor(lines, documentId, onKotlinMetadataUnsupported, onSourceFile),
                    ClassReader.SKIP_FRAMES);
        // DELIBERATELY NOT READ, with the reason stated here so W8's ledger can collect
        // it rather than rediscover it (§2.3's distinction: "read, no consumer yet" is
        // legitimate, "declared, never read" is the defect, and this is a third thing —
        // read by nobody because it duplicates what is already read).
        //
        // CLASS-LEVEL TYPE ANNOTATIONS (JVMS 4.7.20, sorts `CLASS_EXTENDS`,
        // `CLASS_IMPLEMENTS`, `CLASS_TYPE_PARAMETER`). W7's row names them; they are
        // not read, and the reason is a consumer rather than a difficulty.
        //
        // Measured: `class TA extends Base<@Marked String>` really does emit
        // `CLASS_EXTENDS, type_index=65535, location=[TYPE_ARGUMENT(0)]`, so the
        // information is there. But every consumer of a type annotation reaches it
        // through the `annotations` view targeting a FIELD — `shapes/nullability.py`
        // is the only reader, and it matches on a field's `type_path`. Nothing asks
        // what a SUPERTYPE's type argument is annotated with, and emitting facts for
        // it would be reading an attribute because a list says to.
        //
        // The rule this follows, learned the expensive way on `module-info`: ask
        // whether the consumer exists before asking whether the attribute does.
        //
        // `LocalVariableTypeTable` (JVMS 4.7.14). W6's plan row names it beside
        // `LocalVariableTable`, and it holds a local's GENERIC signature where the plain
        // table holds the erased descriptor. Measured on `generic(List<T>, Map<String,
        // List<T>>)`: the type table adds `Ljava/util/List<TT;>;` and the NAMES — which
        // is all W6 wants — are in the plain table either way. The generic parameter
        // types are already read, from the method's own `Signature` attribute (W5), and
        // Sextant emits no body locals at all. So there is nothing here a fact would
        // carry that another attribute does not already state.
        return lines;
    }

    private final class Visitor extends ClassVisitor {
        private List<String> lines;
        private final Consumer<String> onKotlinMetadataUnsupported;
        private final Consumer<String> onSourceFile;
        private final AnnotationFacts annotations;
        private final ClassFacts state = new ClassFacts();
        private final SymbolFacts symbols;
        private final FieldFacts fields;
        private final MethodFacts methods;

        Visitor(List<String> lines, String documentId, Consumer<String> onKotlinMetadataUnsupported,
                 Consumer<String> onSourceFile) {
            super(Opcodes.ASM9);
            this.lines = lines;
            this.onKotlinMetadataUnsupported = onKotlinMetadataUnsupported;
            this.onSourceFile = onSourceFile;
            annotations = new AnnotationFacts(documentId, lines);
            symbols = new SymbolFacts(documentId, lines, names, state);
            fields = new FieldFacts(documentId, lines, names, symbols, annotations);
            methods = new MethodFacts(documentId, lines, names, state, symbols, annotations);
        }

        /** JVMS 4.7.28 `NestHost`: the top-level class whose nest this one belongs to.
         *
         *  <p>Distinct from `enclosing` (W4), which names the IMMEDIATE encloser — for
         *  `A$B$C` that is `A$B`, where the nest host is `A`. Both are real answers to
         *  different questions, and the top-level one is what OI-45 records
         *  `outer_type_of` guessing at by splitting a binary name on `$` — a split that
         *  mis-reads a top-level class genuinely named `Foo$Bar`. This is the class file
         *  stating it. */
        @Override
        public void visitNestHost(String host) {
            state.nestHost = names.symbolOf(host + "#");
        }

        /** JVMS 4.7.29 `NestMembers`, the same relationship read from the host's side:
         *  every class sharing this one's nest, which is what gives private access
         *  between them. Only a nest HOST carries it. */
        @Override
        public void visitNestMember(String member) {
            state.nestMembers.add(JsonOut.string(names.symbolOf(member + "#")));
        }

        /** Any attribute this reader does not understand — a vendor's, or one from a
         *  class-file version newer than this build.
         *
         *  <p>Recorded by NAME only, and deliberately: the point is that §2.3's ledger
         *  can say what was SEEN and not read, which is a different claim from "not
         *  present". Reading the bytes would mean guessing at a layout nobody
         *  published. */
        @Override
        public void visitAttribute(org.objectweb.asm.Attribute attribute) {
            if (attribute != null && attribute.type != null) {
                state.unreadAttributes.add(JsonOut.string(attribute.type));
            }
        }

        /** JVMS 4.7.31 `PermittedSubclasses`: the COMPLETE set of types allowed to
         *  extend a sealed one — the language guaranteeing a closed hierarchy, which is
         *  the one case where "every implementation of this" is answerable rather than
         *  approximated by whatever the scan happened to see. */
        @Override
        public void visitPermittedSubclass(String permitted) {
            state.permittedSubclasses.add(JsonOut.string(names.symbolOf(permitted + "#")));
        }

        /** JVMS 4.7.10 `SourceFile`: the NAME of the file this class was compiled from.
         *
         *  <p>It was being derived instead — the class's own path with `.class` swapped
         *  for `.java` and everything from the first `$` cut off — which is a guess that
         *  is right for javac and wrong for every other compiler on the JVM. Measured on
         *  this repository's own fixtures: `KotlinOrder.class` was reported as
         *  `KotlinOrder.java`, a file that does not exist in the module, and every
         *  `KotlinOrderRoutes$…` lambda class named the same non-existent file.
         *
         *  <p>`debug` (the second parameter, `SourceDebugExtension`) is deliberately not
         *  read here: it is a SEPARATE attribute with its own entry in §2.3's ledger. */
        @Override
        public void visitSource(String source, String debug) {
            if (source != null) onSourceFile.accept(source);
            state.ownLines = SourceMap.outputLinesOf(source, debug);
        }

        @Override
        public void visit(int v, int access, String name, String sig, String superName, String[] ifaces) {
            state.typeSymbol = names.symbolOf(name + "#");
            state.superName = superName;
            // R2 (spec §3b): a lambda kotlinc compiled as a class — the four base classes the
            // compiler uses (kotlin-stdlib 2.2.0): `Lambda` for a plain lambda,
            // `SuspendLambda` for a suspend one, and `FunctionReferenceImpl` or
            // `AdaptedFunctionReference` for a `::ref` compiled as a class, whose typed
            // `invoke` calls the referenced function. Which of its methods is the BODY is
            // settled per method in `MethodFacts`, and the type's own fact states it (`lambda_body`),
            // exactly as a `$default` bridge states `bridge_of`: the extractor knows its own
            // compiler; the resolve layer joins on the key and names no language.
            state.kotlinLambdaClass = "kotlin/jvm/internal/Lambda".equals(superName)
                || "kotlin/coroutines/jvm/internal/SuspendLambda".equals(superName)
                || "kotlin/jvm/internal/FunctionReferenceImpl".equals(superName)
                || "kotlin/jvm/internal/AdaptedFunctionReference".equals(superName);
            // D00 §5a's PTR carrier. `superName` says only "extends
            // ParameterizedTypeReference"; the Signature attribute is the only
            // place its argument is written down, and for an anonymous subclass
            // — which is the shape a real one takes — the class declares
            // nothing else that names the payload at all.
            // DEFERRED to visitEnd, and re-inserted at index 0 so the fact
            // stream's order is byte-for-byte what it was (NFR-1 — `symbols.seq`
            // IS this order). ASM fires `visit` first but `visitOuterClass` and
            // `visitInnerClass` only afterwards, and those two carry the
            // enclosing relationship: emitting here would mean emitting before
            // the attribute that answers the question.
            state.internalName = name;
            state.classAccess = access;
            state.classSignature = sig;
            state.classInterfaces = ifaces;
        }

        /** JVMS 4.7.7 `EnclosingMethod`, for a LOCAL or ANONYMOUS class: the
         *  method it was declared inside. The class file states this; nothing
         *  else does, and splitting the binary name on `$` recovers the outer
         *  TYPE at best and never the method. */
        @Override
        public void visitOuterClass(String owner, String name, String descriptor) {
            state.enclosingSymbol = name == null
                ? names.symbolOf(owner + "#")
                : names.symbolOf(owner + "#" + name + "(" + SymbolNames.disambiguatorOf(descriptor) + ").");
        }

        /** JVMS 4.7.6 `InnerClasses`. The table lists every nested class this
         *  one MENTIONS, so the entry that matters is the one naming this class
         *  itself; `outerName` is null for a local or anonymous class, which is
         *  the case `visitOuterClass` above answers instead.
         *
         *  <p>`EnclosingMethod` wins where both are present: it names the method,
         *  which is strictly more than the type, and a local class has both. */
        @Override
        public void visitInnerClass(String name, String outerName, String innerName, int access) {
            if (!name.equals(state.internalName) || outerName == null) return;
            if (state.enclosingSymbol == null) state.enclosingSymbol = names.symbolOf(outerName + "#");
            state.defaultImplsOf = KotlinDefaultImpls.holderOf(state.internalName, outerName);
            // This table's `access` word is NOT read. It carries the source's own
            // nesting modifier — a `private` nested class reports package-private
            // in the class file's own word, and ACC_PRIVATE only here — but nothing
            // consumes that today, and the two attempts to consume it both went
            // wrong: as visibility it flipped protected types to `other`, and as the
            // construct kind it reported every nested record as `class`. Recovering
            // the nesting modifier is OI-51; it starts by reading `access` here.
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
         *  `supertype` (above) captures a superclass ONLY when its signature is generic,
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

        @Override
        public MethodVisitor visitMethod(int access, String name, String descriptor, String sig, String[] ex) {
            return methods.visitMethod(access, name, descriptor, sig, ex);
        }

        @Override
        public FieldVisitor visitField(int access, String name, String descriptor, String sig, Object value) {
            return fields.visitField(
                state.typeSymbol, state.kotlinNullability, access, name, descriptor, sig, value);
        }

        @Override
        public org.objectweb.asm.AnnotationVisitor visitAnnotation(String descriptor, boolean visible) {
            // The compiler's own bookkeeping, not a fact of its own (D00 §5a is about
            // annotations someone wrote) — decode it into the property lookup instead
            // of letting its protobuf blob out through the normal annotation stream.
            if (KotlinNullability.DESCRIPTOR.equals(descriptor)) {
                return KotlinNullability.collector(
                    decoded -> state.kotlinNullability = decoded, onKotlinMetadataUnsupported);
            }
            return annotations.annotationVisitor(state.typeSymbol, descriptor, visible);
        }

        /** The deferred class symbol, inserted at index 0 so the fact stream is
         *  byte-for-byte the order it always was (`symbols.seq` IS that order).
         *  It is emitted HERE rather than in `visit` because the attributes that
         *  answer "what encloses this class" — `EnclosingMethod` and
         *  `InnerClasses` — only arrive afterwards. */
        @Override
        public void visitEnd() {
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
            // from `nestedAccess`. Measured over javac 21 output for a nested
            // interface, enum, @interface, record and plain class: the two words
            // agree on ACC_INTERFACE, ACC_ENUM and ACC_ANNOTATION, and differ on
            // ACC_RECORD, which only the class file's word carries — ASM synthesises
            // it in `visit` from JVMS 4.7.30's `Record` attribute, and the
            // `InnerClasses` table has no attribute to synthesise it from. Routing
            // the kind through `nestedAccess` therefore reported every NESTED record
            // as `class`: 1,262 of the 1,739 records in the local dependency cache,
            // 73%. `nestedAccess` answers nesting and visibility, which is what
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
}
