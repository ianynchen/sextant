package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import java.util.function.Consumer;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;

/** Emits the {@code annotation} facts of one class. */
final class AnnotationFacts {
    private final String documentId;
    private final List<String> lines;

    AnnotationFacts(String documentId, List<String> lines) {
        this.documentId = documentId;
        this.lines = lines;
    }

    /** A type- or method-level annotation is a fact of its own (D00 §5, "annotation"). */
    org.objectweb.asm.AnnotationVisitor annotationVisitor(
            String target, String descriptor, boolean visible) {
        return useCollectingVisitor(descriptor, use -> {
            TreeMap<String, String> fact = new TreeMap<>();
            fact.put("kind", JsonOut.string("annotation"));
            fact.put("document_id", JsonOut.string(documentId));
            fact.put("target", JsonOut.string(target));
            fact.put("use", use);
            fact.put("retention", JsonOut.string(visible ? "runtime" : "class"));
            lines.add(JsonOut.object(fact));
        });
    }

    /** A type-use annotation (JSR 308) is the same `annotation` fact as
     *  {@link #annotationVisitor}, plus the `type_path` ASM hands back through
     *  {@code TypePath}. That path is the only thing that tells
     *  {@code @Nullable List<String>} apart from {@code List<@Nullable String>}
     *  (D00 §5a) — dropping it collapses both to "a Nullable sits somewhere on
     *  this field", which a later task cannot attach to the right reference.
     *
     *  <p>Read from **both** retention tables: the caller passes {@code visible}
     *  from whichever of {@code RuntimeVisibleTypeAnnotations} or
     *  {@code RuntimeInvisibleTypeAnnotations} ASM is currently walking.
     *  JSpecify's annotations are {@code RUNTIME}; {@code javax.annotation.Nullable}
     *  and the JetBrains spellings are mostly {@code CLASS} — a module compiled
     *  over a decade carries several spellings at different retentions, and
     *  reading only one table silently misses the others. */
    org.objectweb.asm.AnnotationVisitor typeAnnotationVisitor(
            String target, org.objectweb.asm.TypePath typePath, String descriptor, boolean visible) {
        // null renders as "the outer type" per the TypePath contract, not as
        // the four-character string "null".
        String typePathString = typePath == null ? "" : String.valueOf(typePath);
        return useCollectingVisitor(descriptor, use -> {
            TreeMap<String, String> fact = new TreeMap<>();
            fact.put("kind", JsonOut.string("annotation"));
            fact.put("document_id", JsonOut.string(documentId));
            fact.put("target", JsonOut.string(target));
            fact.put("use", use);
            fact.put("retention", JsonOut.string(visible ? "runtime" : "class"));
            fact.put("type_path", JsonOut.string(typePathString));
            lines.add(JsonOut.object(fact));
        });
    }

    /** A parameter-level annotation is not a fact: it attaches inline on the
     *  parameter's entry in the signature (D00 §5a — "annotations attach without
     *  the parameter needing a symbol of its own"). */
    org.objectweb.asm.AnnotationVisitor parameterAnnotationVisitor(
            String descriptor, List<String> sink) {
        return useCollectingVisitor(descriptor, sink::add);
    }

    /** A method's type-use annotation attaches the same way — inline on the
     *  return type or the matching parameter's entry, never a flat fact —
     *  but unlike a declaration-level parameter annotation it also carries
     *  `retention` and `type_path`: D00 §5a's per-reference value is what
     *  tells `@Nullable List<String>` apart from `List<@Nullable String>`,
     *  and both retention tables land here (see {@link #typeAnnotationVisitor}). */
    org.objectweb.asm.AnnotationVisitor typeAnnotationEntryVisitor(
            org.objectweb.asm.TypePath typePath, String descriptor, boolean visible, List<String> sink) {
        String typePathString = typePath == null ? "" : String.valueOf(typePath);
        return useCollectingVisitor(descriptor, use -> {
            TreeMap<String, String> entry = new TreeMap<>();
            entry.put("use", use);
            entry.put("retention", JsonOut.string(visible ? "runtime" : "class"));
            entry.put("type_path", JsonOut.string(typePathString));
            sink.add(JsonOut.object(entry));
        });
    }

    /** Collects one annotation's argument values and hands the finished
     *  {@code {"annotation":...,"args":{...}}} JSON to {@code onUse}.
     *
     *  <p>The annotation-use grammar is also for a SECOND producer: {@link TypeHeaders}
     *  reads the class-level annotations of a dependency type's header and must write
     *  them in exactly the shape every `annotation` fact carries, or the engines'
     *  `use.annotation` / `use.args` reads diverge by producer. The helpers behind this
     *  are static and keep no state; this makes that fact usable instead of copying
     *  them. */
    static org.objectweb.asm.AnnotationVisitor useCollectingVisitor(
            String descriptor, java.util.function.Consumer<String> onUse) {
        return useCollectingVisitor(descriptor, 0, onUse);
    }

    /** How many levels of annotation may nest BELOW the outermost one before
     *  the collector stops descending. The outermost annotation is depth 0,
     *  so {@code @RabbitListener(bindings = @QueueBinding(value = @Queue(…)))}
     *  reaches depth 2 and the deepest shape in the estate
     *  ({@code …@Queue(arguments = @Argument(…))}) reaches depth 3.
     *
     *  <p>The Java language bounds this on its own — javac rejects a cyclic
     *  annotation element type, so a chain cannot revisit a type and is
     *  bounded by the number of distinct annotation types written — but the
     *  extractor reads CLASS FILES, which need not have come from javac. A
     *  hand-built or corrupt one can nest to any depth, and an unbounded
     *  recursion here is a StackOverflowError in the middle of a scan rather
     *  than a fact. Five is comfortably past the deepest real shape and far
     *  short of any stack limit. */
    private static final int MAX_NESTED_ANNOTATION_DEPTH = 5;

    /** {@code depth} is this annotation's own nesting level, 0 for the
     *  outermost. Below {@link #MAX_NESTED_ANNOTATION_DEPTH} a nested
     *  annotation is collected recursively into the SAME
     *  {@code {"annotation":…,"args":{…}}} shape the outer one uses (D00 §5a's
     *  literal model, extended by capability 9.16 rather than duplicated);
     *  at the bound it becomes
     *  {@code {"annotation":…,"unresolved":"depth_limit"}} — the type is real
     *  evidence read off the descriptor and is kept, the arguments were never
     *  read and so no {@code args} key is written at all. An EMPTY
     *  {@code args} would be a silent truncation: indistinguishable from an
     *  annotation genuinely written with no arguments (GUIDELINES §8). */
    private static org.objectweb.asm.AnnotationVisitor useCollectingVisitor(
            String descriptor, int depth, java.util.function.Consumer<String> onUse) {
        String annotation = Type.getType(descriptor).getInternalName() + "#";
        TreeMap<String, String> args = new TreeMap<>();
        return new org.objectweb.asm.AnnotationVisitor(Opcodes.ASM9) {
            @Override public void visit(String name, Object value) {
                args.put(name == null ? "value" : name, literal(value));
            }
            @Override public void visitEnum(String name, String descriptor, String constant) {
                args.put(name == null ? "value" : name, enumReference(descriptor, constant));
            }
            @Override public org.objectweb.asm.AnnotationVisitor visitAnnotation(
                    String name, String descriptor) {
                String key = name == null ? "value" : name;
                return nestedUseVisitor(descriptor, depth, use -> args.put(key, use));
            }
            @Override public org.objectweb.asm.AnnotationVisitor visitArray(String name) {
                List<String> items = new ArrayList<>();
                return new org.objectweb.asm.AnnotationVisitor(Opcodes.ASM9) {
                    @Override public void visit(String ignored, Object value) {
                        items.add(literal(value));
                    }
                    @Override public void visitEnum(
                            String ignored, String descriptor, String constant) {
                        items.add(enumReference(descriptor, constant));
                    }
                    // An ARRAY of annotations, which is what javac folds two or
                    // more of a @Repeatable annotation into: `@Scheduled` twice
                    // on one method compiles to a single `@Schedules({…,…})`, so
                    // without this override a method with two schedules carries
                    // no trigger at all while a method with one carries its own.
                    @Override public org.objectweb.asm.AnnotationVisitor visitAnnotation(
                            String ignored, String descriptor) {
                        return nestedUseVisitor(descriptor, depth, items::add);
                    }
                    @Override public void visitEnd() {
                        args.put(name == null ? "value" : name, JsonOut.array(items));
                    }
                };
            }
            @Override public void visitEnd() {
                TreeMap<String, String> use = new TreeMap<>();
                use.put("annotation", JsonOut.string(annotation));
                use.put("args", JsonOut.object(args));
                onUse.accept(JsonOut.object(use));
            }
        };
    }

    /** A single UNNAMED annotation value — what `AnnotationDefault` carries.
     *
     *  <p>The same grammar an annotation ARGUMENT already uses (scalar, enum
     *  reference, nested use, or an array of those), reached through the
     *  same helpers, because a default and an argument are the same kind of
     *  value written in two places. ASM delivers it with a null name, which
     *  is why this cannot simply reuse `useCollectingVisitor`: that one is
     *  built around a whole annotation USE and its named arguments. */
    org.objectweb.asm.AnnotationVisitor defaultValueVisitor(
            java.util.function.Consumer<String> onValue) {
        return new org.objectweb.asm.AnnotationVisitor(Opcodes.ASM9) {
            @Override public void visit(String ignored, Object value) {
                onValue.accept(literal(value));
            }
            @Override public void visitEnum(String ignored, String descriptor, String constant) {
                onValue.accept(enumReference(descriptor, constant));
            }
            @Override public org.objectweb.asm.AnnotationVisitor visitAnnotation(
                    String ignored, String descriptor) {
                return nestedUseVisitor(descriptor, 0, onValue);
            }
            @Override public org.objectweb.asm.AnnotationVisitor visitArray(String ignored) {
                List<String> items = new ArrayList<>();
                return new org.objectweb.asm.AnnotationVisitor(Opcodes.ASM9) {
                    @Override public void visit(String i2, Object value) {
                        items.add(literal(value));
                    }
                    @Override public void visitEnum(String i2, String d, String constant) {
                        items.add(enumReference(d, constant));
                    }
                    @Override public org.objectweb.asm.AnnotationVisitor visitAnnotation(
                            String i2, String d) {
                        return nestedUseVisitor(d, 0, items::add);
                    }
                    @Override public void visitEnd() {
                        onValue.accept(JsonOut.array(items));
                    }
                };
            }
        };
    }

    /** One nested annotation value, at {@code parentDepth + 1}. Returning
     *  {@code null} at the bound is ASM's own "skip this sub-tree" contract —
     *  the value is already recorded as unresolved by then, so nothing is lost
     *  silently. */
    private static org.objectweb.asm.AnnotationVisitor nestedUseVisitor(
            String descriptor, int parentDepth, java.util.function.Consumer<String> onUse) {
        if (parentDepth + 1 > MAX_NESTED_ANNOTATION_DEPTH) {
            TreeMap<String, String> use = new TreeMap<>();
            use.put("annotation",
                JsonOut.string(Type.getType(descriptor).getInternalName() + "#"));
            use.put("unresolved", JsonOut.string("depth_limit"));
            onUse.accept(JsonOut.object(use));
            return null;
        }
        return useCollectingVisitor(descriptor, parentDepth + 1, onUse);
    }

    /** ASM reports an enum-valued argument through {@code visitEnum}, never
     *  {@code visit}, so it needs its own override at both levels: a scalar
     *  argument and an element inside an array. D00 §5a's literal model calls
     *  for an enum reference, so it carries its owning type rather than the
     *  bare constant name. Dropping it would make {@code @RequestMapping} with
     *  no method indistinguishable from one that names every method. */
    private static String enumReference(String descriptor, String constant) {
        return JsonOut.string(
            Type.getType(descriptor).getInternalName() + "#" + constant + ".");
    }

    private static String literal(Object value) {
        if (value instanceof String text) return JsonOut.string(text);
        // NaN and the infinities are NOT JSON (RFC 8259 has no such
        // literals), so `String.valueOf` would write a bare token that a
        // conforming reader refuses. Quoted, as `FieldFacts.constantJson` does — the
        // descriptor says the field is a double, so this cannot be confused
        // with a String that happens to read "NaN".
        if (value instanceof Double d && (d.isNaN() || d.isInfinite())) {
            return JsonOut.string(String.valueOf(d));
        }
        if (value instanceof Float f && (f.isNaN() || f.isInfinite())) {
            return JsonOut.string(String.valueOf(f));
        }
        if (value instanceof Boolean || value instanceof Number) return String.valueOf(value);
        if (value instanceof Type type) return JsonOut.string(type.getInternalName() + "#");
        // A PRIMITIVE array. ASM does not call `visitArray` for one — it
        // hands over the whole `int[]`/`long[]`/`char[]`/`boolean[]` here —
        // and the fallthrough below stringified it, producing `[I@2a70a3d8`:
        // an identity hash that DIFFERS ON EVERY RUN. That is a byte-stability
        // violation (NFR-1), and it is already committed in a golden fixture.
        // Expanded into the array grammar the annotation's own values use.
        if (value != null && value.getClass().isArray()) {
            List<String> items = new ArrayList<>();
            int length = java.lang.reflect.Array.getLength(value);
            for (int i = 0; i < length; i++) {
                items.add(literal(java.lang.reflect.Array.get(value, i)));
            }
            return JsonOut.array(items);
        }
        return JsonOut.string(String.valueOf(value));
    }
}
