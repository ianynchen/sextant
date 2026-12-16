package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import kotlin.metadata.KmType;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;

/** Writes the {@code signature} of a method. */
final class MethodSignatures {
    private MethodSignatures() {}

    static String signatureJson(KotlinNullability.Decoded kotlinNullability,
                                String methodName, String descriptor, String genericSignature,
                                String[] parameterNames, int[] parameterFlags,
                                String declaredThrows,
                                List<List<String>> parameterAnnotations,
                                List<List<String>> parameterTypeAnnotations,
                                List<String> returnTypeAnnotations,
                                KotlinDefaultBridge defaultBridge) {
        Type[] argumentTypes = Type.getArgumentTypes(descriptor);
        // W5: the descriptor has already erased every type argument and every type
        // variable by the time it reaches here — `List<String>` is `List`, and `T` is
        // whatever it happens to erase to. The `Signature` attribute is the only place
        // either survives, and it was read for the RETURN type and for fields while
        // parameters kept taking the erased one.
        List<TypeRefs.Node> genericParameters = TypeRefs.parametersFromSignature(genericSignature);
        int[] genericOf = alignedSignature(argumentTypes.length, genericParameters.size(),
                                            parameterFlags);
        // Q2's `suspend fun` obligation. kotlinc erases a suspending function's
        // declared return to `Object` and appends a `Continuation` parameter nobody
        // wrote, so the facts published a parameter absent from the source and a
        // return type absent from the language. The declared type survives as that
        // `Continuation`'s own type argument and its NULLABILITY survives only in
        // `@kotlin.Metadata` — measured: `fetch(String): KotlinSample` and
        // `maybe(String): KotlinSample?` compile to one descriptor, one signature
        // hash, and kotlinc stamps `@Nullable` on BOTH, so no annotation separates
        // them either.
        //
        // Read back, a `suspend fun` is an ordinary function: the trailing parameter
        // is dropped and the return is the type the author declared. Nothing
        // downstream has to know coroutines exist, which is the whole point — the
        // synthetic is symmetric, appearing identically here and at every call site,
        // and the SYMBOL's identity hashes the raw descriptor (`SymbolNames.disambiguatorOf`),
        // so dropping it here cannot move an identity or break descriptor matching.
        // Null for every Java method and for any Kotlin one `@Metadata` did not name —
        // Java's rule still applies to those, and it is right for them.
        //
        // `OI-81`: a `$default` bridge is one metadata never names — it is compiler
        // output, not a declaration — so `copy` read `nullable: false` beside a
        // `copy$default` reading `true`, for one declared type. The bridge is read
        // under its SIBLING's key: the function it stands for declared its return
        // and its parameters, and the bridge's own slots are the sibling's
        // (measured, kotlinc 2.2.0: `greet$default` is
        // `(Ldev/sextant/extractor/KotlinDefaultsSample;Ljava/lang/String;ZILjava/lang/Object;)Ljava/lang/String;`
        // — receiver, the function's slots, an `int` mask per 32 parameters, an
        // `Object` marker). The receiver, masks and marker are nobody's declaration
        // and keep Java's rule, which is what `defaultBridge.receiverSlots()` and
        // `declaredSlots()` bound below. The `Continuation` a suspend sibling's
        // bridge carries sits INSIDE the declared range and is subtracted from it
        // the way the sibling's own read drops it, so the slots still line up.
        // A bridge whose sibling could not be settled (`siblingKey() == null`) is read
        // under its own key, which metadata never holds: Java's rule everywhere.
        String methodKey = defaultBridge == null || defaultBridge.siblingKey() == null
            ? methodName + descriptor
            : defaultBridge.siblingKey();
        Boolean kotlinReturnNullable = kotlinNullability.returnNullable().get(methodKey);
        // TWO conjuncts, and each rules out a measured class of wrong answer.
        //
        // `suspendMethods` is metadata's own statement. The structural test alone —
        // "the last parameter is a `Continuation`" — fires on a Java method that
        // declares one, on a Kotlin `fun` that merely takes one, and above all on the
        // `<init>` of every generated coroutine state-machine class, which would then
        // stop reporting `returns: void#`.
        //
        // The DESCRIPTOR's own last slot has to be the `Continuation` as well, because
        // the truncation below removes a descriptor slot while the recovery reads a
        // SIGNATURE position, and those two coincide only when the signature is
        // full-length. It is routinely not: an inner class's constructor carries the
        // enclosing instance in its descriptor and omits it from its signature, so
        // trusting the signature alone deleted the author's own declared parameter and
        // kept the synthetic — the exact inversion W5's alignment exists to prevent.
        boolean continuationLast = argumentTypes.length > 0
            && argumentTypes[argumentTypes.length - 1].getSort() == Type.OBJECT
            && "kotlin/coroutines/Continuation".equals(
                argumentTypes[argumentTypes.length - 1].getInternalName());
        // `OI-80`: the `Continuation`'s type argument spells `Int` as `Integer`, because
        // a type argument cannot be a primitive. Metadata's classifier and nullability
        // together say whether the source wrote the primitive — `Int?` did not.
        String coroutineReturn =
            kotlinNullability.suspendMethods().contains(methodKey) && continuationLast
                ? TypeRefs.coroutineReturnFromSignature(genericSignature, kotlinReturnNullable,
                                                        kotlinNullability.primitiveReturn(methodKey))
                : null;
        int declaredParameters = coroutineReturn == null
            ? argumentTypes.length
            : argumentTypes.length - 1;
        // `OI-82`, the PARAMETER half of `G-63`. Kotlin states a parameter's
        // nullability in its TYPE, and Java's rule — every reference permits null —
        // is wrong for every Kotlin declaration that does not write `?`. Applied only
        // where metadata's parameter count matches the slots this rule is confident
        // about, because metadata lists what the SOURCE declared while the descriptor
        // may carry synthetics, and those are not always trailing: javac puts an
        // inner class's enclosing instance and an enum's name/ordinal FIRST, a local
        // class's captures LAST, and kotlinc appends a suspend function's
        // `Continuation` (already removed from the count above). A partial alignment
        // would move a nullability onto the wrong parameter, which is worse than not
        // reading it, so where the counts differ every parameter keeps Java's rule.
        List<KmType> kotlinParameterTypes = kotlinNullability.parameterTypes().get(methodKey);
        // The descriptor slots metadata's list is laid against: every declared one for
        // an ordinary method; for a `$default` bridge, the sibling's own slots past
        // the receiver, less the `Continuation` a suspend sibling's bridge still
        // carries there (its own read dropped it from `declaredParameters` above; the
        // bridge's last slot is the marker, so `continuationLast` cannot).
        int ownSlots = defaultBridge == null ? 0 : defaultBridge.receiverSlots();
        // `kotlin-extension-functions`: an extension's receiver (`fun String.shout()`)
        // is a parameter to the JVM and a receiver to the author. Measured (kotlinc
        // 2.2.0): it is the FIRST slot the function owns — descriptor slot 0 of a
        // top-level extension's static method in the file facade and of a member
        // extension's instance method alike, and the first slot after the owner in a
        // `$default` bridge (a member `fun String.m(n: Int = 1)`'s is
        // `m$default(Owner;Ljava/lang/String;IILjava/lang/Object;)`; a top-level one's
        // has no owner) — and metadata's value parameters do not list it, so the
        // declared types are laid from the slot after it. The slot is emitted with
        // `receiver: true` rather than dropped: a call site names the method by its
        // full descriptor, and the receiver's type is real evidence; a consumer that
        // wants the declared signature drops it by the flag. Its own type keeps
        // Java's rule.
        boolean extension = kotlinNullability.extensionReceivers().contains(methodKey);
        int receiverSlot = extension ? ownSlots : -1;
        int alignedFrom = ownSlots + (extension ? 1 : 0);
        int alignedCount = (defaultBridge == null
            ? declaredParameters
            : defaultBridge.declaredSlots()
                - (kotlinNullability.suspendMethods().contains(methodKey) ? 1 : 0))
            - (extension ? 1 : 0);
        boolean parametersAligned = kotlinParameterTypes != null
            && kotlinParameterTypes.size() == alignedCount;
        List<String> parameters = new ArrayList<>();
        for (int i = 0; i < declaredParameters; i++) {
            TreeMap<String, String> parameter = new TreeMap<>();
            parameter.put("annotations", JsonOut.array(parameterAnnotations.get(i)));
            // Absent means false, as `bridge_of` is absent rather than null.
            if (i == receiverSlot) parameter.put("receiver", "true");
            List<Boolean> kotlinDefaults = kotlinNullability.parameterDefaults().get(methodKey);
            // R1 (spec §3c): the default-value flag rides the same alignment nullability
            // does — a partial alignment would put a default on the wrong parameter,
            // which is worse than not reading it. Absent means false, as `receiver` is.
            if (parametersAligned && kotlinDefaults != null
                    && i >= alignedFrom && i < alignedFrom + alignedCount
                    && kotlinDefaults.get(i - alignedFrom)) {
                parameter.put("declares_default", "true");
            }
            parameter.put("name", parameterNames[i] == null ? "null" : JsonOut.string(parameterNames[i]));
            // The erased descriptor type wherever the alignment declined to answer.
            // It is never wrong, only less specific.
            TypeRefs.Node type = genericOf[i] >= 0
                ? genericParameters.get(genericOf[i])
                : TypeRefs.nodeFromType(argumentTypes[i]);
            if (parametersAligned && i >= alignedFrom && i < alignedFrom + alignedCount) {
                type = TypeRefs.withDeclaredNullability(
                    type, kotlinParameterTypes.get(i - alignedFrom));
            }
            parameter.put("type", TypeRefs.toJson(type));
            // The DESCRIPTOR's own symbol for this position, kept beside the
            // signature's rather than replaced by it.
            //
            // Reading the signature is what lets `List<String>` keep `String`, but it
            // also makes a parameter declared `T` report the symbol `T` — and a type
            // variable's name is scoped to the declaration that introduced it. An
            // interface calls it `E` where its implementation calls it `T`, for one
            // method. Four consumers compare parameter symbols ACROSS declarations —
            // an overload dedup key, a bridge-recognition rule, a supertype selector
            // matched against catalog-declared types, and a payload-type lookup that
            // reads annotations off the named type — and every one of them needs a
            // symbol that means the same thing in both places. Emitting only the
            // signature's answer did not change that symbol so much as DELETE the one
            // they were using, with no way back to it from the fact.
            //
            // Written on EVERY parameter, not only where it differs. A JSON path
            // wildcard drops elements whose key is missing (measured in DuckDB), so a
            // sparse key yields a SHORTER list and silently misaligns against the
            // parameter it belongs to — the same class of defect as the descriptor /
            // signature skew above.
            parameter.put("erased_symbol",
                JsonOut.string(TypeRefs.descriptorName(argumentTypes[i])));
            // Type-use annotations on this parameter's type — distinct from
            // "annotations" above, which are declaration-level (D00 §5a).
            parameter.put("type_annotations", JsonOut.array(parameterTypeAnnotations.get(i)));
            parameters.add(JsonOut.object(parameter));
        }
        String generic = TypeRefs.returnFromSignature(genericSignature, kotlinReturnNullable);
        String returns = coroutineReturn != null
            ? coroutineReturn
            : generic != null
                ? generic
                // `fieldRef` with no signature is `fromType` plus the override —
                // the erased descriptor type, which is where a method with no
                // `Signature` attribute has always got its return.
                : TypeRefs.fieldRef(Type.getReturnType(descriptor), null, kotlinReturnNullable);
        TreeMap<String, String> signature = new TreeMap<>();
        signature.put("parameters", JsonOut.array(parameters));
        signature.put("returns", returns);
        signature.put("return_type_annotations", JsonOut.array(returnTypeAnnotations));
        // `throws` belongs to the SIGNATURE rather than beside it: it is part of what
        // a caller must handle to call this method, which is what a signature is.
        // Omitted entirely when the method declares none — most do not.
        if (declaredThrows != null) signature.put("throws", declaredThrows);
        return JsonOut.object(signature);
    }

    /** The DESCRIPTOR indices of the parameters a source file actually declared, in
     *  order — {@code slots[i]} is where the i-th declared parameter sits. Null when
     *  {@code MethodParameters} (JVMS 4.7.24) is absent or does not cover every slot,
     *  which is not the same as an empty result and must not be treated as one.
     *
     *  <p>`ACC_MANDATED` marks a parameter the language declares implicitly — an inner
     *  class's enclosing instance; `ACC_SYNTHETIC` marks one the compiler invented — an
     *  enum's name and ordinal, a local class's captured values.
     *
     *  <p>**They are not, however, "exactly the set the short tables omit", and this
     *  javadoc said so until a record proved otherwise.** `ACC_MANDATED` means
     *  IMPLICITLY DECLARED, which is not the same claim. A record's COMPACT canonical
     *  constructor has every slot flagged mandated — the constructor is what is
     *  implicit, not its parameters — while its tables omit nothing (measured: a
     *  two-parameter descriptor, both mandated, a full-length parameter-annotation
     *  table and a type annotation at `param_index=1`). So an EMPTY result here means
     *  "the flags say nothing useful", never "this method declares no parameters", and
     *  a caller must not read it as the latter. Each caller states which it does.
     *
     *  <p>ONE helper for every such table, and that is the point of it. Three
     *  attributes are indexed by declared parameters rather than by descriptor slots —
     *  {@code Signature} (4.7.9.1), {@code Runtime[In]VisibleParameterAnnotations}
     *  (4.7.18) and {@code METHOD_FORMAL_PARAMETER} type annotations (4.7.20.1) — and
     *  each of them was aligned by its own arithmetic on counts. Counting cannot answer
     *  it: javac puts an inner class's enclosing instance and an enum's name/ordinal
     *  FIRST but a local class's captures LAST, so the same difference-of-two-counts
     *  means opposite things. The flags say which slots they are, once, for all three. */
    static int[] sourceDeclaredSlots(int[] parameterFlags) {
        List<Integer> declared = new ArrayList<>();
        for (int slot = 0; slot < parameterFlags.length; slot++) {
            // -1 is the absent attribute, and it is not a flag value: with nothing
            // written about a slot there is nothing to align by.
            if (parameterFlags[slot] < 0) return null;
            if ((parameterFlags[slot] & (Opcodes.ACC_MANDATED | Opcodes.ACC_SYNTHETIC)) == 0) {
                declared.add(slot);
            }
        }
        int[] slots = new int[declared.size()];
        for (int i = 0; i < slots.length; i++) slots[i] = declared.get(i);
        return slots;
    }

    /** Which entry of the {@code Signature} attribute's parameter list — if any —
     *  belongs to each DESCRIPTOR parameter. {@code -1} means "no answer": the caller
     *  keeps the erased type there.
     *
     *  <p>The two lists are not always the same length. JVMS 4.7.9.1 lets a signature
     *  omit parameters that are implicitly declared, and a compiler may also leave out
     *  ones it synthesised. **The difference in COUNT does not say which slots those
     *  are**, and this is the correction to a rule that was written here as though it
     *  did. Measured, javac 26:
     *
     *  <ul>
     *    <li>an inner class's constructor gets the enclosing instance FIRST —
     *        {@code (LOuter;Ljava/util/List;)V} against {@code (Ljava/util/List<…>;)V};
     *    <li>an enum's constructor gets name and ordinal FIRST;
     *    <li>but a LOCAL class that captures gets its captures LAST —
     *        {@code (Ljava/util/List;Ljava/lang/StringBuilder;I)V} against the same
     *        one-parameter {@code (Ljava/util/List<…>;)V}.
     *  </ul>
     *
     *  <p>Aligning from the end is right for the first two and wrong for the third: it
     *  puts {@code List<String>} on an {@code int}, and the fact is WELL FORMED, so
     *  nothing downstream can notice. Deriving nothing would have been acceptable
     *  (§8.1 rule 2); deriving that is not.
     *
     *  <p>{@code MethodParameters} (JVMS 4.7.24) is what actually distinguishes them,
     *  and §8.1 rule 5 says to follow the provider where it makes a distinction rather
     *  than infer one: a parameter flagged {@code ACC_MANDATED} or {@code ACC_SYNTHETIC}
     *  is exactly one the signature may omit, wherever it sits. So the signature's
     *  entries are laid onto the slots flagged as neither, in order.
     *
     *  <p>The attribute is not always there — measured: a local class in a STATIC
     *  method has no {@code MethodParameters} at all, and it is also the shape with
     *  captures at the end. With the counts disagreeing and nothing saying why, there
     *  is no honest alignment, so every parameter keeps its erased type. Less specific,
     *  never wrong. */
    private static int[] alignedSignature(int declared, int generic, int[] parameterFlags) {
        int[] genericOf = new int[declared];
        java.util.Arrays.fill(genericOf, -1);
        if (generic == 0) return genericOf;
        // The overwhelming majority: the signature names every parameter, so the
        // question of which ones it dropped does not arise.
        if (generic == declared) {
            for (int i = 0; i < declared; i++) genericOf[i] = i;
            return genericOf;
        }
        int[] slots = sourceDeclaredSlots(parameterFlags);
        // No attribute to align by, or a disagreement its flags do not explain.
        // Nothing invented on top of either.
        if (slots == null || slots.length != generic) return genericOf;
        for (int i = 0; i < generic; i++) genericOf[slots[i]] = i;
        return genericOf;
    }
}
