package dev.sextant.extractor;

import java.util.List;
import java.util.TreeMap;
import org.objectweb.asm.FieldVisitor;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;

/** Emits the facts of one field. */
final class FieldFacts {
    private final String documentId;
    private final List<String> lines;
    private final SymbolNames names;
    private final SymbolFacts symbols;
    private final AnnotationFacts annotations;

    FieldFacts(String documentId, List<String> lines, SymbolNames names, SymbolFacts symbols, AnnotationFacts annotations) {
        this.documentId = documentId;
        this.lines = lines;
        this.names = names;
        this.symbols = symbols;
        this.annotations = annotations;
    }

    FieldVisitor visitField(String typeSymbol, KotlinNullability.Decoded kotlinNullability,
                            int access, String name, String descriptor, String sig, Object value) {
        // Compiler machinery — an enumeration's constant array, a captured
        // outer instance — is not a declaration: nobody wrote it, so there is
        // no fact to make about it. A modifier would be the wrong answer,
        // because that says "somebody declared this, and it stays off the
        // wire"; this is a member no source file contains, and a symbol graph
        // carrying it answers questions about code that does not exist.
        if ((access & Opcodes.ACC_SYNTHETIC) != 0) return null;
        String owner = typeSymbol.substring(typeSymbol.lastIndexOf(' ') + 1);
        String fieldSymbol = names.symbolOf(owner + name + ".");
        Type type = Type.getType(descriptor);
        // null when this field is not a Kotlin property (every Java field, and any
        // Kotlin field @Metadata did not name) — Java's rule still applies to those.
        Boolean kotlinNullable = kotlinNullability.properties().get(name);

        return new FieldVisitor(Opcodes.ASM9) {
            @Override
            public org.objectweb.asm.AnnotationVisitor visitAnnotation(String d, boolean visible) {
                return annotations.annotationVisitor(fieldSymbol, d, visible);
            }

            @Override
            public org.objectweb.asm.AnnotationVisitor visitTypeAnnotation(
                    int typeRef, org.objectweb.asm.TypePath typePath, String d, boolean visible) {
                return annotations.typeAnnotationVisitor(fieldSymbol, typePath, d, visible);
            }

            @Override
            public void visitEnd() {
                symbols.emit(fieldSymbol, "field", typeSymbol, fieldSignatureJson(type, sig, kotlinNullable), access,
                             kotlinNullable == null ? null : kotlinExt(kotlinNullable), modifiersJson(access));
                // D00 §5's `constant`, which had no producer until now. JVMS
                // 4.7.2's `ConstantValue` is what ASM hands over as the
                // `value` parameter above, and it was being ignored.
                //
                // Its stated consumer is topic and URL resolution:
                // `static final String TOPIC = "orders"` is how a great many
                // real listeners name their destination, and without this the
                // address resolves to an unresolved reference instead of a
                // wire identity.
                //
                // The class file carries the attribute ONLY for a static final
                // field of a primitive or String type — the shape that can be a
                // constant expression. A field initialised in `<clinit>` has no
                // such attribute and produces nothing here: what a static
                // initialiser computes is a different question, and answering
                // it from this attribute would be a guess.
                if (value != null) {
                    TreeMap<String, String> constant = new TreeMap<>();
                    constant.put("kind", JsonOut.string("constant"));
                    constant.put("document_id", JsonOut.string(documentId));
                    constant.put("symbol", JsonOut.string(fieldSymbol));
                    constant.put("value", constantJson(value));
                    lines.add(JsonOut.object(constant));
                }
            }
        };
    }

    /** A `ConstantValue` as JSON, in its own native type.
     *
     *  <p>ASM hands back an Integer, Long, Float, Double or String — the only
     *  types JVMS 4.7.2 admits. Kept as a JSON number or string rather than
     *  stringified, because a consumer resolving an address needs the string
     *  and one reading a port needs the number; re-parsing text downstream
     *  would put a guess between the reader and the class file.
     *
     *  <p>`boolean`, `byte`, `short` and `char` constants are stored as
     *  Integer by the format itself — the class file does not distinguish
     *  them here, and the field's own descriptor is where that lives. This
     *  reports what the attribute holds and does not reconstruct a type the
     *  attribute did not record. */
    private static String constantJson(Object value) {
        if (value instanceof String text) return JsonOut.string(text);
        // NaN and the infinities are NOT JSON. RFC 8259 has no such
        // literals, and `String.valueOf` writes them as bare tokens —
        // `"value":NaN` — which a conforming parser rejects outright. It
        // went unnoticed because Python's `json` accepts them by default
        // and DuckDB tolerates them, so the whole pipeline stays green
        // while emitting a fact file somebody else's reader refuses. A
        // bundle is published FOR other consumers, so their parser is the
        // one that matters.
        //
        // Written as their Java spelling in a STRING, which is what the
        // field genuinely holds and is the only representation JSON has
        // for it. The field's own descriptor says it is a double, so a
        // reader can tell this apart from a String constant that happens
        // to read "NaN".
        if (value instanceof Double d && (d.isNaN() || d.isInfinite())) {
            return JsonOut.string(String.valueOf(d));
        }
        if (value instanceof Float f && (f.isNaN() || f.isInfinite())) {
            return JsonOut.string(String.valueOf(f));
        }
        // Long and Double are otherwise written plainly: JSON has one
        // number type, and a reader that needs the width has the
        // field's descriptor.
        return String.valueOf(value);
    }

    /** A field has no parameter list, only the type reference D00 §5a says it
     *  carries "the same way" a return type does. {@code TypeRefs.fieldRef} reads
     *  the field's generic {@code Signature} when present, so `List<CustomerRef>`
     *  keeps `CustomerRef` rather than erasing to plain `List` (D00 §5a) — the
     *  erased {@code type} is still passed as the fallback for a field whose
     *  descriptor carries no type argument to lose, and never gets one.
     *
     *  <p>{@code kotlinNullable} overrides only the top-level nullability, never a
     *  nested type argument: Kotlin's `@Metadata` resolves a property's own
     *  nullability, not its generic arguments' (out of this task's scope either
     *  way, same as it is for an unannotated Java field's arguments). */
    private String fieldSignatureJson(Type type, String genericSignature, Boolean kotlinNullable) {
        TreeMap<String, String> signature = new TreeMap<>();
        signature.put("returns", TypeRefs.fieldRef(type, genericSignature, kotlinNullable));
        return JsonOut.object(signature);
    }

    /** D00 §6: the raw @Metadata read stays recoverable behind the extension
     *  namespace even once it has been projected onto the shared field above —
     *  the projection must not be the only place the answer survives. */
    private String kotlinExt(boolean nullable) {
        TreeMap<String, String> kotlin = new TreeMap<>();
        kotlin.put("nullable", String.valueOf(nullable));
        TreeMap<String, String> ext = new TreeMap<>();
        ext.put("kotlin", JsonOut.object(kotlin));
        return JsonOut.object(ext);
    }

    /** The declaration modifiers that decide whether a field reaches a payload at
     *  all, beside `visibility` and in the same language-blind spelling: `static`
     *  is a value bound to the type rather than to an instance, `transient` a
     *  declaration the language marks as not serialized. Neither is nullability
     *  and neither is visibility — a public constant is as public as any field
     *  and still on no payload — so a consumer filtering on what it already had
     *  would have to guess.
     *
     *  <p>Both keys are always written, never only the true one: an absent key
     *  cannot be told apart from a scanner that does not report the modifier. */
    private String modifiersJson(int access) {
        TreeMap<String, String> modifiers = new TreeMap<>();
        modifiers.put("static", String.valueOf((access & Opcodes.ACC_STATIC) != 0));
        modifiers.put("transient", String.valueOf((access & Opcodes.ACC_TRANSIENT) != 0));
        // W7. `final` on a field is what tells a constant apart from a mutable
        // one, and `volatile` is a declaration about concurrency the language
        // makes and nothing here could read.
        modifiers.put("final", String.valueOf((access & Opcodes.ACC_FINAL) != 0));
        modifiers.put("volatile", String.valueOf((access & Opcodes.ACC_VOLATILE) != 0));
        // JVMS 4.7.15 `Deprecated`, which ASM folds into the access flags. A
        // declaration the language itself marks as on its way out — distinct from
        // `@Deprecated`, the annotation, which a catalog reads separately: a class
        // file can carry either, both, or neither.
        modifiers.put("deprecated", String.valueOf((access & Opcodes.ACC_DEPRECATED) != 0));
        return JsonOut.object(modifiers);
    }
}
