package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.Comparator;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.TreeMap;
import org.objectweb.asm.Handle;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.FieldInsnNode;
import org.objectweb.asm.tree.InsnList;
import org.objectweb.asm.tree.IntInsnNode;
import org.objectweb.asm.tree.InvokeDynamicInsnNode;
import org.objectweb.asm.tree.LdcInsnNode;
import org.objectweb.asm.tree.MethodInsnNode;
import org.objectweb.asm.tree.TypeInsnNode;
import org.objectweb.asm.tree.VarInsnNode;
import org.objectweb.asm.tree.analysis.Frame;
import org.objectweb.asm.tree.analysis.SourceValue;

/** Writes one value as an argument entry of a fact. */
final class ArgumentJson {
    private ArgumentJson() {}

    /** One argument slot. The slot is always written, whatever the pass could
     *  make of it: an omitted slot silently renumbers every argument after it,
     *  which is why D00 §5 makes {@code unresolved} a first-class answer rather
     *  than an absence.
     *
     *  <p>{@code declaredType} is the descriptor's own argument type, and it is
     *  load-bearing: a boolean and an int both arrive as {@code ICONST_*}, and
     *  only the descriptor tells them apart. Reporting a flag as {@code 1}
     *  throws away the distinction the flag exists for.
     *
     *  <p>{@code frames} and {@code invokeIndex} exist only for capability
     *  9.15's array branch, which needs the whole method's frames to find the
     *  stores into an array and the consuming invoke's own position to bound
     *  them. **A null {@code frames} means "do not expand an array here"**, and
     *  the one caller that passes null is that branch itself, reading an
     *  array's elements: an element that is itself a constructed array reads
     *  {@code unresolved}. That is what makes the recursion terminate on
     *  {@code Object[] a = new Object[1]; a[0] = a;} — legal Java, whose
     *  element's producer is the very array being expanded — rather than
     *  needing a cycle check for a shape nothing useful is spelled in. */
    static String argumentJson(SourceValue value, Type declaredType, InsnList instructions,
                                       int[] parameterSlots, Frame<SourceValue>[] frames,
                                       int invokeIndex) {
        if (value == null || value.insns.isEmpty()) return argument("unresolved", null, null, null);
        if (value.insns.size() == 1) {
            return producerJson(value.insns.iterator().next(), declaredType, instructions,
                                parameterSlots, frames, invokeIndex);
        }
        // **Capability 9.19: a value with SEVERAL producers writes them all as candidates**
        // (spec 2026-10-21-merged-values-design.md §3a). `path = path.substring(1)` on one
        // branch leaves the consuming call with the parameter OR the call's result, and
        // this used to collapse to a bare `unresolved` with no `source` — a wall the value
        // walk could not see past, measured as 68 outgoing calls on `apollo-portal` whose
        // written paths reached no row. Nothing is chosen here: each producer is rendered
        // exactly as it would be alone, in instruction order (the parameter marker, which
        // indexes nothing, first), and the fact says "one of these" — strictly more than
        // `unresolved` said and exactly as true. Identical candidates are one: two branches
        // producing the same literal are no ambiguity at all, and the single survivor is
        // written as itself rather than as a merge of one.
        List<AbstractInsnNode> producers = new ArrayList<>(value.insns);
        producers.sort(Comparator.comparingInt(instructions::indexOf));
        LinkedHashSet<String> candidates = new LinkedHashSet<>();
        for (AbstractInsnNode producer : producers) {
            candidates.add(producerJson(producer, declaredType, instructions, parameterSlots,
                                        frames, invokeIndex));
        }
        if (candidates.size() == 1) return candidates.iterator().next();
        TreeMap<String, String> merge = new TreeMap<>();
        merge.put("kind", JsonOut.string("merge"));
        merge.put("candidates", JsonOut.array(new ArrayList<>(candidates)));
        return JsonOut.object(merge);
    }

    /** One PRODUCER rendered in the argument grammar — the body `argumentJson` applies to a
     *  single-producer value and, since 9.19, to each candidate of a merged one. */
    static String producerJson(AbstractInsnNode producer, Type declaredType,
                                       InsnList instructions, int[] parameterSlots,
                                       Frame<SourceValue>[] frames, int invokeIndex) {
        // The only VarInsnNode that can ever be a producer is the parameter
        // marker MethodFlow.CopyTransparentSourceInterpreter.newParameterValue mints: a
        // real load moves a value without producing it. The slot it names is a
        // parameter's own starting slot, or `this` / the second half of a wide
        // parameter — neither of which is a parameter D00 §5 numbers, so those
        // stay the honest `unresolved`.
        if (producer instanceof VarInsnNode parameter) {
            int index = ValueSources.indexOfSlot(parameterSlots, parameter.var);
            return index < 0
                ? argument("unresolved", null, null, null)
                : argument("parameter", String.valueOf(index), null, null);
        }
        if (producer instanceof LdcInsnNode constant) {
            String entry = literalEntry(constant.cst, declaredType);
            // A float, a double, a method type, a method handle, a condy: no kind
            // in D00 §5's table, and inventing one is worse than saying so.
            return entry != null ? entry : argument("unresolved", null, null, null);
        }
        if (producer instanceof IntInsnNode push
                && (push.getOpcode() == Opcodes.BIPUSH || push.getOpcode() == Opcodes.SIPUSH)) {
            return argument("int", String.valueOf(push.operand), null, null);
        }
        // GETSTATIC of a field whose type is its own owner: a **named constant of
        // its own type** — an enum, or something shaped exactly like one. That,
        // not "an enum", is the rule this implements, and the breadth is
        // deliberate rather than a tolerated imprecision. A closed set of named
        // constants declared as plain static finals instead of as a language
        // enum is the same fact to every consumer, libraries migrate between the
        // two spellings without changing what they mean, and an ACC_ENUM test
        // would silently drop half of them. The flag is not available here
        // anyway: it lives on the owning class, which this pass has not read and
        // may never see.
        //
        // The cost is named rather than hidden. A Kotlin `object`'s INSTANCE,
        // `BigDecimal.ZERO`, `Duration.ZERO` — all take this shape, all land
        // here. None of that is a defect to filter at emission: the referenced
        // type's own `construct_kind` settles true enum-ness (D00 §5b) and is
        // already a fact on disk, so the consumer that needs the distinction can
        // join for it. Guessing here, in the one place that cannot know, would
        // only make the answer unavailable to everyone.
        if (producer instanceof FieldInsnNode field && field.getOpcode() == Opcodes.GETSTATIC
                && Type.getType(field.desc).getSort() == Type.OBJECT
                && Type.getType(field.desc).getInternalName().equals(field.owner)) {
            return argument("enum", null, JsonOut.string(field.owner + "#" + field.name + "."), null);
        }
        // Any remaining GETFIELD/GETSTATIC producer — the enum-constant shape
        // above always wins first, so this is everything that shape rejected:
        // an instance field read, or a static field whose type is not its own
        // owner. D00 §5's `field` kind, the cross-language "this argument
        // reads a declared field" contract; the JVM mapping is a symbol
        // reference to the field itself, the same bare-descriptor grammar the
        // `enum` branch above already uses.
        if (producer instanceof FieldInsnNode field) {
            return argument("field", null, JsonOut.string(field.owner + "#" + field.name + "."), null);
        }
        // `NEW Type; DUP; INVOKESPECIAL <init>` — and the value that reaches an
        // argument slot is the one the NEW pushed, never the constructor's:
        // `<init>` returns void and produces no value at all. So the NEW is the
        // *only* instruction that names the concrete type here, and the concrete
        // type is what D00 §5a's PTR carrier and D02's one-hop body follow both
        // read.
        //
        // The `source` is that same NEW's index, and it is what makes D02 §2h's
        // one-hop follow a join rather than a search: the constructor call site
        // in this method whose `receiver` equals this id is the one that built
        // this value, and its arguments are the payload. That agreement is only
        // true because MethodFlow.CopyTransparentSourceInterpreter keeps the DUP from
        // standing between the two.
        if (producer instanceof TypeInsnNode created && created.getOpcode() == Opcodes.NEW) {
            return argument("instance", null,
                            JsonOut.string(TypeRefs.descriptorName(Type.getObjectType(created.desc))),
                            String.valueOf(instructions.indexOf(producer)));
        }
        // Capability 9.15: the array a varargs call site builds at an argument
        // slot. `foo("a", "b")` against `foo(String...)` compiles to `ICONST_2;
        // ANEWARRAY String; DUP; ICONST_0; LDC "a"; AASTORE; DUP; ICONST_1;
        // LDC "b"; AASTORE; INVOKE…` — the value reaching the slot is the one
        // ANEWARRAY produced, never the LDCs, so without this branch every
        // element falls out of the fact stream entirely and eight different
        // ways of spelling a destination collapse to one byte-identical
        // `unresolved` (measured: scripts/probes/spring-integration-destinations.md).
        //
        // **An explicitly written `new String[]{"a", "b"}` is the same
        // bytecode** — javac erases the varargs sugar at the call site and the
        // callee's ACC_VARARGS flag lives on a class this pass has not read.
        // The two are therefore reported identically, and that is correct
        // rather than tolerated: they *are* the same call, and `elements`
        // states what the callee receives, which is one array either way.
        //
        // The shape is self-describing for exactly that reason. A consumer
        // reading `{"kind":"array","elements":[…]}` sees one argument that
        // happens to be an array, with its own contents beside it, and can
        // never mistake it for N arguments — an unpacked element list would
        // have renumbered every slot after it and made arity unreadable, the
        // same reason D00 §5 makes `unresolved` an answer rather than an
        // absence.
        //
        // Only a one-dimensional array is expanded: `Type#getElementType`
        // returns an array type's INNERMOST element type, so a
        // `String[]...` parameter's own elements are arrays and reporting
        // them against `java/lang/String` would mis-type every one. Higher
        // dimensions, and MULTIANEWARRAY with them, stay `unresolved`.
        if (frames != null && isArrayCreation(producer) && declaredType.getSort() == Type.ARRAY
                && declaredType.getDimensions() == 1) {
            String elements = arrayElementsJson(producer, declaredType.getElementType(),
                                                instructions, parameterSlots, frames, invokeIndex);
            // Null means the construction was not readable end to end — and
            // the slot then reads `unresolved` with no `source`, exactly as it
            // did before 9.15. The ANEWARRAY's own index would be an id that
            // joins to nothing (no fact is emitted for it, unlike the NEW an
            // `instance` argument points at, whose `<init>` call site names it
            // as a receiver), so writing one would be a dangling join.
            if (elements != null) return argument("array", null, null, null, elements);
        }
        if (producer instanceof InvokeDynamicInsnNode indy) {
            // A string built by joining pieces. javac does not assemble it in the
            // bytecode: it emits one `invokedynamic` plus a RECIPE holding the
            // literal parts, with a marker where each runtime value goes. The
            // literals are right there in the class file and were being thrown
            // away, so `"/api/" + version + "/orders"` reached a catalog as
            // `unresolved` — an outbound call naming nothing at all.
            //
            // What is recorded is the template: `/api/{}/orders`. The hole is
            // left unnamed on purpose. The class file carries a parameter's name
            // only when the build asked for it (`-parameters`), and the filler is
            // often not a parameter at all — `"/api/" + getVersion() + "/orders"`
            // has no name anywhere — so naming it would be invented half the
            // time. A template with a visible hole is the whole truth the class
            // file states.
            String template = concatTemplate(indy);
            if (template != null) {
                // JSON-encoded, like every other `value` in this grammar: the
                // helper writes what it is handed verbatim.
                return argument("concat", JsonOut.string(template), null,
                                String.valueOf(instructions.indexOf(producer)));
            }
            // A lambda's code is not here: the compiler lifted the body into a
            // method of its own and the call site only names it, in the bootstrap's
            // second argument. A method reference bootstraps identically and names
            // the referenced method itself.
            Handle implementation = IndyArguments.lambdaHandle(indy);
            // Now that an indy is a call site of its own, the value it produced
            // has a `result` id — so the same join a plain call's result gets
            // applies, whether or not the kind resolved to `lambda`.
            if (implementation == null) {
                return argument("unresolved", null, null, String.valueOf(instructions.indexOf(producer)));
            }
            // How many of the body's LEADING parameters are captured values. The
            // metafactory lays the body's parameters out as captured values first, then
            // the interface's, so the interface's parameter k is the body's parameter
            // `captures + k` — a walk into the body needs this number, and it is written
            // here, on the indy, where it is known exactly. The indy's own descriptor
            // lists the captured values; when the handle is an instance kind the first of
            // them becomes the body's receiver rather than a parameter, so it is not
            // counted. An unbound instance reference (no captured value, instance handle)
            // reads -1: the interface's FIRST parameter is the receiver, and parameter k
            // is the body's parameter k-1.
            int captured = Type.getArgumentTypes(indy.desc).length;
            int captures = isInstanceHandle(implementation) ? captured - 1 : captured;
            return lambdaArgument(IndyArguments.lambdaSymbol(implementation),
                                  String.valueOf(instructions.indexOf(producer)), captures);
        }
        if (producer instanceof MethodInsnNode) {
            // The value itself is out of reach, and the call that produced it is
            // not: this is the join that makes a chain split across two
            // statements — built here, passed there — reconstructable (D00 §5).
            return argument("unresolved", null, null, String.valueOf(instructions.indexOf(producer)));
        }
        return switch (producer.getOpcode()) {
            case Opcodes.ACONST_NULL -> argument("null", null, null, null);
            case Opcodes.ICONST_M1, Opcodes.ICONST_0, Opcodes.ICONST_1, Opcodes.ICONST_2,
                 Opcodes.ICONST_3, Opcodes.ICONST_4, Opcodes.ICONST_5 -> {
                int number = producer.getOpcode() - Opcodes.ICONST_0;
                yield declaredType.getSort() == Type.BOOLEAN
                    ? argument("boolean", String.valueOf(number != 0), null, null)
                    : argument("int", String.valueOf(number), null, null);
            }
            case Opcodes.LCONST_0, Opcodes.LCONST_1 ->
                argument("long", String.valueOf(producer.getOpcode() - Opcodes.LCONST_0), null, null);
            default -> argument("unresolved", null, null, null);
        };
    }

    /** The two single-dimension array-creation opcodes: {@code ANEWARRAY} for a
     *  reference element type ({@code String...}, {@code Queue...}) and {@code
     *  NEWARRAY} for a primitive one ({@code int...}, {@code boolean...}).
     *  {@code MULTIANEWARRAY} is deliberately absent — it builds more than one
     *  dimension, which the caller already refuses. */
    private static boolean isArrayCreation(AbstractInsnNode producer) {
        return producer.getOpcode() == Opcodes.ANEWARRAY || producer.getOpcode() == Opcodes.NEWARRAY;
    }

    /** The eight {@code xASTORE} opcodes, contiguous in the JVM's own numbering
     *  from {@code IASTORE} to {@code SASTORE}. All eight take the same three
     *  operands — array reference, index, value — and ASM's {@code Frame} keeps
     *  one stack entry per value, {@code long} and {@code double} included, so
     *  the three read at fixed depths whatever the element type is. */
    private static boolean isArrayStore(int opcode) {
        return opcode >= Opcodes.IASTORE && opcode <= Opcodes.SASTORE;
    }

    /** The constant {@code int} this instruction pushes, or null when it pushes
     *  something computed. An array's length and each store's index must both
     *  be constants for the construction to be a readable element list: a
     *  length or an index the pass cannot name is a loop counter or a branch
     *  result, and there is no element list to report for either. */
    private static Integer constantInt(AbstractInsnNode producer) {
        if (producer == null) return null;
        if (producer instanceof LdcInsnNode constant && constant.cst instanceof Integer number) {
            return number;
        }
        if (producer instanceof IntInsnNode push
                && (push.getOpcode() == Opcodes.BIPUSH || push.getOpcode() == Opcodes.SIPUSH)) {
            return push.operand;
        }
        int opcode = producer.getOpcode();
        if (opcode >= Opcodes.ICONST_0 && opcode <= Opcodes.ICONST_5) {
            return opcode - Opcodes.ICONST_0;
        }
        return null;
    }

    /** Capability 9.15's whole rule, as the JSON array of element arguments —
     *  or **null**, meaning the construction is not a readable element list and
     *  the slot stays {@code unresolved}. GUIDELINES §8: ambiguous evidence
     *  produces nothing, and a partial element list is an invention, because a
     *  consumer cannot tell one from a complete one.
     *
     *  <p>Every one of these must hold, and each rejects a shape that looks
     *  like varargs construction and is not:
     *
     *  <ul>
     *  <li>The length is a constant — a length computed at runtime has no
     *  element count to report.</li>
     *  <li>Every store into this array anywhere in the method sits strictly
     *  between the creation and this invoke. A store after the invoke is a
     *  mutation of the array the callee was handed, and the elements this slot
     *  would claim are then not what the callee sees for the rest of its
     *  life.</li>
     *  <li>Every store's index is a constant, and no two stores name the same
     *  one. A loop's {@code arr[i] = …} has a non-constant index; a
     *  conditionally populated {@code if (…) arr[0] = a; else arr[0] = b;} has
     *  two stores at index 0 and no single answer for it — the same merge rule
     *  {@link ValueSources#singleSource} applies one level down.</li>
     *  <li>Every index in {@code 0..length-1} is written. A partially populated
     *  array is a real shape ({@code new String[2]} with one store, the other
     *  element left null) and reporting the written half as the whole would
     *  assert an arity the call does not have.</li>
     *  <li>The array reference reaches no invoke other than this one — see
     *  {@link #consumedByInvoke}.</li>
     *  </ul>
     *
     *  <p>Not on the list, and deliberately: an array that arrives from
     *  somewhere else — a parameter, a field, another call's result — never
     *  gets here at all, because its producer is not an array creation. Those
     *  keep the ordinary {@code parameter}/{@code field}/{@code unresolved}
     *  answers they already had.
     *
     *  <p>A zero-length array — what {@code foo()} compiles to against {@code
     *  foo(String...)} — satisfies every clause vacuously and emits {@code
     *  {"kind":"array","elements":[]}}. The empty list is the fact: the callee
     *  is called with no varargs values, which is a different statement from
     *  "the array could not be read", and `unresolved` is what says the
     *  latter. */
    private static String arrayElementsJson(AbstractInsnNode creation, Type elementType,
                                            InsnList instructions, int[] parameterSlots,
                                            Frame<SourceValue>[] frames, int invokeIndex) {
        int creationIndex = instructions.indexOf(creation);
        Frame<SourceValue> creationFrame = frames[creationIndex];
        if (creationFrame == null || creationFrame.getStackSize() < 1) return null;
        Integer length =
            constantInt(ValueSources.singleSource(creationFrame.getStack(creationFrame.getStackSize() - 1)));
        if (length == null || length < 0) return null;
        String[] elements = new String[length];
        AbstractInsnNode[] insns = instructions.toArray();
        for (int j = 0; j < insns.length; j++) {
            Frame<SourceValue> frame = frames[j];
            if (frame == null || j == invokeIndex) continue;
            int top = frame.getStackSize();
            if (isArrayStore(insns[j].getOpcode())) {
                if (top < 3 || ValueSources.singleSource(frame.getStack(top - 3)) != creation) continue;
                if (j < creationIndex || j > invokeIndex) return null;
                Integer at = constantInt(ValueSources.singleSource(frame.getStack(top - 2)));
                if (at == null || at < 0 || at >= length || elements[at] != null) return null;
                elements[at] = argumentJson(frame.getStack(top - 1), elementType, instructions,
                                            parameterSlots, null, -1);
            } else if (consumedByInvoke(insns[j], frame, creation)) {
                return null;
            }
        }
        for (String element : elements) {
            if (element == null) return null;
        }
        return JsonOut.array(List.of(elements));
    }

    /** Whether this instruction is an invoke that consumes the array as a
     *  receiver or an argument. Any such call may mutate the array — {@code
     *  System.arraycopy}, {@code Arrays.fill}, or any method at all that keeps
     *  the reference — so an element list read at a later call site would be a
     *  claim about the array before that call rather than at it. A within-method
     *  pass cannot see what the callee does, so it declines rather than
     *  guesses; the invoke this slot belongs to is excluded by its caller.
     *
     *  <p>Only invokes are checked. Every other consumer of an array reference
     *  reads it or stores it ({@code ARRAYLENGTH}, {@code AALOAD}, {@code
     *  PUTFIELD}, {@code ARETURN}) and none of them changes an element. */
    private static boolean consumedByInvoke(AbstractInsnNode insn, Frame<SourceValue> frame,
                                            AbstractInsnNode creation) {
        CallTargets.Target target = CallTargets.targetOf(insn);
        if (target == null) return false;
        int consumed = Type.getArgumentTypes(target.descriptor()).length
            + (target.hasReceiver() ? 1 : 0);
        int top = frame.getStackSize();
        for (int k = 1; k <= consumed && k <= top; k++) {
            if (ValueSources.singleSource(frame.getStack(top - k)) == creation) return true;
        }
        return false;
    }

    /** The template a {@code StringConcatFactory} site composes, or null for any
     *  other bootstrap.
     *
     *  <p>The recipe is the first bootstrap argument: literal text with
     *  {@code \u0001} where a runtime value is spliced in and {@code \u0002}
     *  where one of the bootstrap's own constants is. The second marker is
     *  substituted — that constant IS known — while the first becomes {@code {}},
     *  a hole this analysis can see and cannot fill. */
    private static String concatTemplate(InvokeDynamicInsnNode indy) {
        if (indy.bsm == null
                || !"java/lang/invoke/StringConcatFactory".equals(indy.bsm.getOwner())
                || !"makeConcatWithConstants".equals(indy.bsm.getName())
                || indy.bsmArgs == null
                || indy.bsmArgs.length == 0
                || !(indy.bsmArgs[0] instanceof String recipe)) {
            return null;
        }
        StringBuilder out = new StringBuilder();
        int constant = 1;
        for (int i = 0; i < recipe.length(); i++) {
            char c = recipe.charAt(i);
            if (c == '\u0001') {
                out.append("{}");
            } else if (c == '\u0002') {
                out.append(constant < indy.bsmArgs.length
                    ? String.valueOf(indy.bsmArgs[constant++])
                    : "{}");
            } else {
                out.append(c);
            }
        }
        return out.toString();
    }

    private static boolean isInstanceHandle(Handle handle) {
        return handle.getTag() == Opcodes.H_INVOKEVIRTUAL
            || handle.getTag() == Opcodes.H_INVOKESPECIAL
            || handle.getTag() == Opcodes.H_INVOKEINTERFACE;
    }

    /** The `lambda` kind's own writer: three of the four keys every argument may
     *  carry (a lambda has no `value`), plus `captures`, which only a lambda has. */
    private static String lambdaArgument(String symbol, String source, int captures) {
        TreeMap<String, String> entry = new TreeMap<>();
        entry.put("kind", JsonOut.string("lambda"));
        entry.put("symbol", symbol);
        entry.put("source", source);
        entry.put("captures", String.valueOf(captures));
        return JsonOut.object(entry);
    }

    /** One {@code LDC} constant as an argument-grammar entry, or {@code null} for a
     *  constant D00 §5's table has no kind for.
     *
     *  <p>Two callers read the same mapping — a call site's argument and a FIELD WRITE from
     *  a constant ({@code FieldWriteFacts.fieldWrites}) — so it lives here once. Returning {@code null}
     *  rather than an {@code unresolved} entry is what lets them differ where they must: an
     *  argument slot must be filled whatever was found, because an absent slot renumbers its
     *  neighbours, while a field write with no readable value is better not emitted at all.
     *
     *  <p>{@code declaredType} is the type the CONSUMER declares, and it decides one case:
     *  the JVM has no boolean constant, so {@code LDC 1} is a {@code boolean} where the
     *  field or parameter is one and an {@code int} otherwise.
     */
    static String literalEntry(Object literal, Type declaredType) {
        if (literal instanceof String text) return argument("string", JsonOut.string(text), null, null);
        if (literal instanceof Integer number) {
            return declaredType != null && declaredType.getSort() == Type.BOOLEAN
                ? argument("boolean", String.valueOf(number.intValue() != 0), null, null)
                : argument("int", String.valueOf(number), null, null);
        }
        if (literal instanceof Long number) return argument("long", String.valueOf(number), null, null);
        // An LDC of a Type is a class constant *only* for the two sorts a class constant can
        // have. ASM models a MethodType constant — legal in any class file since Java 7, and
        // what a method-handle-shaped call site loads — as a Type of sort METHOD, on which
        // `descriptorName`'s fallback calls `getClassName()` and ASM throws an AssertionError.
        // That is an Error, not an Exception, so it escapes Main's catch and takes the whole
        // extraction down: no fact files, no "extractor failed:" line, one class file's
        // constant pool silently costing every other class its facts.
        if (literal instanceof Type type
                && (type.getSort() == Type.OBJECT || type.getSort() == Type.ARRAY)) {
            return argument("class", null, JsonOut.string(TypeRefs.descriptorName(type)), null);
        }
        return null;
    }

    private static String argument(String kind, String value, String symbol, String source) {
        return argument(kind, value, symbol, source, null);
    }

    /** {@code elements} is capability 9.15's own key and belongs to the {@code
     *  array} kind alone. It is written **whenever the array was read**, empty
     *  list included — the one place in this grammar where an empty value says
     *  something an absent key would not, since a zero-length varargs call is a
     *  real call and not a failure to read one. */
    private static String argument(String kind, String value, String symbol, String source,
                                   String elements) {
        TreeMap<String, String> entry = new TreeMap<>();
        entry.put("kind", JsonOut.string(kind));
        // Written only when they say something. Unlike an argument slot, whose
        // absence would renumber its neighbours, an absent key here is
        // unambiguous: D00 §5's grammar makes all three optional.
        if (value != null) entry.put("value", value);
        if (symbol != null) entry.put("symbol", symbol);
        if (source != null) entry.put("source", source);
        if (elements != null) entry.put("elements", elements);
        return JsonOut.object(entry);
    }
}
