package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;
import java.util.function.Consumer;
import org.objectweb.asm.ClassReader;
import org.objectweb.asm.ClassVisitor;
import org.objectweb.asm.FieldVisitor;
import org.objectweb.asm.MethodVisitor;
import org.objectweb.asm.Opcodes;

/** Scans one class file into facts. */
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

    /** Hands ASM's callbacks to the writers of each fact. */
    private final class Visitor extends ClassVisitor {
        private final Consumer<String> onKotlinMetadataUnsupported;
        private final Consumer<String> onSourceFile;
        private final AnnotationFacts annotations;
        private final ClassFacts state = new ClassFacts();
        private final FieldFacts fields;
        private final MethodFacts methods;
        private final TypeFacts type;

        Visitor(List<String> lines, String documentId, Consumer<String> onKotlinMetadataUnsupported,
                 Consumer<String> onSourceFile) {
            super(Opcodes.ASM9);
            this.onKotlinMetadataUnsupported = onKotlinMetadataUnsupported;
            this.onSourceFile = onSourceFile;
            annotations = new AnnotationFacts(documentId, lines);
            SymbolFacts symbols = new SymbolFacts(documentId, lines, names, state);
            fields = new FieldFacts(documentId, lines, names, symbols, annotations);
            methods = new MethodFacts(documentId, lines, names, state, symbols, annotations);
            type = new TypeFacts(lines, names, state, symbols);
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
         *  <p>`debug` (the second parameter, `SourceDebugExtension`) does not name the
         *  file: it goes to `SourceMap.outputLinesOf`, which reads it only to bound the
         *  lines that belong to `source`. It is a SEPARATE attribute with its own entry
         *  in §2.3's ledger, and no fact publishes it. */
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

        @Override
        public void visitEnd() {
            type.visitEnd();
        }
    }
}
