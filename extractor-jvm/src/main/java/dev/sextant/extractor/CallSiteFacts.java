package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import org.objectweb.asm.Handle;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.FieldInsnNode;
import org.objectweb.asm.tree.InsnList;
import org.objectweb.asm.tree.InvokeDynamicInsnNode;
import org.objectweb.asm.tree.MethodInsnNode;
import org.objectweb.asm.tree.MethodNode;
import org.objectweb.asm.tree.TypeInsnNode;
import org.objectweb.asm.tree.VarInsnNode;
import org.objectweb.asm.tree.analysis.Frame;
import org.objectweb.asm.tree.analysis.SourceValue;

/** Emits the {@code call_site} facts of one method body: which instruction produced
 *  each value an invoke consumes, as D00 §5's {@code call_site} facts.
 *
 *  <p>Value ids are instruction indices: deterministic by construction (NFR-1),
 *  and meaningless across methods on purpose. D00 §5 makes that a property, not
 *  a limitation — chain reconstruction is a within-method join, and a chain that
 *  crosses a method boundary stops honestly rather than being stitched by
 *  proximity. */
final class CallSiteFacts {
    private CallSiteFacts() {}

    /** One JSON line per invoke instruction — {@code invokedynamic} included,
     *  which is why an {@code ordinal} counts positions a reader of the source
     *  cannot always see: a string concatenation is an invoke to the JVM. */
    static List<String> callSites(String documentId, String callerSymbol, MethodNode method) {
        // A static method's parameter 0 lives in slot 0; an instance method's
        // slot 0 is `this`, which is a parameter of neither the descriptor nor
        // D00 §5's numbering.
        int[] parameterSlots = ValueSources.parameterSlotsOf(
            method.desc, (method.access & Opcodes.ACC_STATIC) != 0 ? 0 : 1);
        // A body the analyser cannot walk yields no call facts. The method's
        // own symbol was already emitted, so the loss is bounded and visible
        // as "a method with no call sites", never as a missing method.
        //
        // The same walk records the method's control-flow graph (`FlowGraph`), which is
        // where each site's `dominator` and `on_every_exit` come from (spec
        // 2026-11-02-per-path-truth rule 9). So a body the analyser cannot walk emits
        // neither — no site at all — and a reader never sees a site whose position in
        // control flow was not computed.
        FlowGraph graph = new FlowGraph(new MethodFlow.CopyTransparentSourceInterpreter());
        Frame<SourceValue>[] frames = MethodFlow.analyze(callerSymbol, method, graph);
        if (frames == null) return List.of();
        InsnList instructions = method.instructions;
        AbstractInsnNode[] insns = instructions.toArray();
        FlowGraph.Dominance dominance = graph.dominance(insns, frames);
        List<String> lines = new ArrayList<>();
        int ordinal = 0;
        for (int i = 0; i < insns.length; i++) {
            // `G-52`. An `ATHROW` leaves the method, and dropping it dropped half of
            // every exit path: MEASURED before this, a method whose only exit is a
            // throw published NO exit at all — a `call_site` for the exception's
            // CONSTRUCTOR and nothing saying the method then left through it. Building
            // an exception and throwing it are different acts, and code that builds one
            // to hand somewhere else read identically.
            //
            // It is still not a `method_return` — `MethodReturnFacts.methodReturns` refuses it for the
            // reason stated there, that an exception in the position a caller reads as a
            // returned value is a lie. D00 §5 reserves the other half and this produces
            // it: "the invoke-kind set includes `throw`: a throw site is a call-site-
            // shaped observation whose target is the thrown exception type".
            //
            // It shares the ORDINAL sequence, which renumbers the call sites that follow
            // a throw in the same method — measured on the fixture, 13 methods of 750.
            // That is forced rather than chosen: `ordinal` is D00's "index within its
            // method, assigned in instruction order", `call_edges` carries `(caller,
            // ordinal)` as its position, and a second sequence would put two rows there
            // meaning different things.
            if (insns[i].getOpcode() == Opcodes.ATHROW) {
                Frame<SourceValue> throwFrame = frames[i];
                // Unreachable, exactly as an unreachable invoke is: the ordinal is a
                // property of the instruction list, not of what the analyser reached.
                if (throwFrame == null) {
                    ordinal++;
                    continue;
                }
                lines.add(throwSiteJson(documentId, callerSymbol, ordinal++,
                    thrownType(throwFrame), dominance.dominator(i), dominance.onEveryExit(i),
                    dominance.postDominator(i), dominance.reachesReturn(i),
                    dominance.loopGroup(i)));
                continue;
            }
            CallTargets.Target target = CallTargets.targetOf(insns[i]);
            if (target == null) continue;
            Frame<SourceValue> frame = frames[i];
            // Unreachable code: no frame ever reached this invoke. It keeps its
            // ordinal — the position is a property of the instruction list, not
            // of what the analyser managed to reach — but has no values to read.
            // Nor a place in control flow: no path reaches it, so it would have no
            // `dominator` and `on_every_exit` false, and since it emits no fact at
            // all, it is no site's `dominator` either (`Dominance`).
            if (frame == null) {
                ordinal++;
                continue;
            }
            Type[] argumentTypes = Type.getArgumentTypes(target.descriptor());
            // Stack layout at an invoke: ... receiver? arg0 .. argN-1. ASM's
            // frame keeps one stack entry per value, long and double included,
            // so a slot index is an argument index.
            int base = frame.getStackSize() - argumentTypes.length;
            List<String> arguments = new ArrayList<>();
            for (int a = 0; a < argumentTypes.length; a++) {
                arguments.add(ArgumentJson.argumentJson(frame.getStack(base + a), argumentTypes[a], instructions,
                                           parameterSlots, frames, i));
            }
            Integer receiver = target.hasReceiver()
                ? sourceId(frame.getStack(base - 1), instructions)
                : null;
            // The other half of what `sourceId` cannot say. A receiver that arrives as a
            // parameter has no producing instruction, so `receiver` is null — the same
            // null a field receiver and an unreadable one get. The parameter marker the
            // interpreter mints is right there, and the argument grammar has read it as
            // `{"kind":"parameter"}` since 9.8; this reads it for the receiver slot and
            // names the index, so a walk can tell "the lambda's own parameter" from
            // "something I cannot see". Written only where there is an index to write.
            Integer receiverParameter = target.hasReceiver()
                ? parameterIndex(frame.getStack(base - 1), parameterSlots)
                : null;
            // A third thing `sourceId` cannot say: a receiver read by GETSTATIC, or by
            // GETFIELD on `this`, keeps the read's own id, which no other fact names, so
            // nothing joined it to the field. The field's symbol is what an argument read the
            // same way already carries (`field`/`enum`), so a walk can reach the field's
            // writer from the receiver too — Kotlin's file-level `val client = …` followed by
            // `client.config { … }`, and a client a constructor stored in `this.client`.
            String receiverField = target.hasReceiver()
                ? receiverFieldOf(frame.getStack(base - 1), instructions, frames,
                                  (method.access & Opcodes.ACC_STATIC) != 0)
                : null;
            // Which of the two reads named it: a field of `this` says so, because the symbol
            // alone reads the same as a static field's (`Owner#name.`), and a reader writing
            // the call as source would otherwise write `Owner.name.call()` for `this.name`.
            boolean receiverOnThis = receiverField != null
                && ValueSources.singleSource(frame.getStack(base - 1)).getOpcode() == Opcodes.GETFIELD;
            Integer result = Type.getReturnType(target.descriptor()).getSort() == Type.VOID ? null : i;
            lines.add(callSiteJson(documentId, callerSymbol, target, ordinal++, receiver,
                                   receiverParameter, receiverField, receiverOnThis, result,
                                   implementationOf(insns[i]), arguments,
                                   dominance.dominator(i), dominance.onEveryExit(i),
                                   dominance.postDominator(i), dominance.reachesReturn(i),
                                   dominance.loopGroup(i)));
        }
        return lines;
    }

    /** Capability 9.17: the method a call site's DISPATCH will land in, where
     *  the instruction's own target does not name it — or null wherever the
     *  target already is the answer.
     *
     *  <p>Only an {@code invokedynamic} has the gap, and only some of those.
     *  {@link CallTargets#targetOf} records the bootstrap method's owner, which is what
     *  says what the site MEANS; the body the site will actually run is a
     *  different thing and until now was recorded nowhere at all. A lambda's
     *  code is lifted into a synthetic method of the enclosing class — a method
     *  whose own symbol and call sites are already facts, and which nothing
     *  could reach, because no fact named it from the site that creates it. So
     *  {@code list.forEach(x -> mapper.insert(x))} loses its {@code insert} to
     *  a traversal that follows targets: the body is extracted and orphaned.
     *
     *  <p>**Not every {@code invokedynamic} is a lambda**, and this records what
     *  the bootstrap actually names rather than assuming. A {@code
     *  StringConcatFactory} site's bootstrap arguments are a format recipe and
     *  a set of constants — there is no implementation method, so there is no
     *  symbol, and writing the recipe's owner here would claim a call to code
     *  that does not exist. {@link IndyArguments#lambdaHandle} is the gate: null for every
     *  bootstrap but {@code LambdaMetafactory}'s two. */
    private static String implementationOf(AbstractInsnNode insn) {
        if (!(insn instanceof InvokeDynamicInsnNode indy)) return null;
        Handle implementation = IndyArguments.lambdaHandle(indy);
        return implementation == null ? null : IndyArguments.lambdaSymbol(implementation);
    }

    /** The value id of a value with exactly one producer, or null. Several
     *  producers means a branch merged two of them, and D00 §5's answer to that
     *  is silence rather than a guess. */
    private static Integer sourceId(SourceValue value, InsnList instructions) {
        AbstractInsnNode producer = ValueSources.singleSource(value);
        // A parameter marker is not in this method's instruction list, so it
        // has no index to report: a receiver that arrives as a parameter or as
        // `this` stays null, the answer it has given since copy transparency
        // landed. Reporting the marker would emit an id that joins to nothing.
        if (producer == null || producer instanceof VarInsnNode) return null;
        return instructions.indexOf(producer);
    }

    /** The parameter index a value arrives as, or null: the same test `ArgumentJson.argumentJson`
     *  makes for a `parameter`-kind argument — a `VarInsnNode` producer is the
     *  interpreter's parameter marker and nothing else — applied to the receiver slot.
     *  `this` and the second half of a wide parameter are no numbered parameter and
     *  stay null, exactly as they do for an argument. */
    private static Integer parameterIndex(SourceValue value, int[] parameterSlots) {
        AbstractInsnNode producer = ValueSources.singleSource(value);
        if (!(producer instanceof VarInsnNode parameter)) return null;
        int index = ValueSources.indexOfSlot(parameterSlots, parameter.var);
        return index < 0 ? null : index;
    }

    /** The field a receiver was read from, as the argument grammar spells a field
     *  (`owner#name.`), or null: one producer, and that producer a GETSTATIC, or a GETFIELD
     *  whose object is `this` — the `ALOAD 0` of an instance method, the one object whose
     *  field writes are facts too (`FieldWriteFact`, the same rule). A GETFIELD on any other
     *  object (`box.link`) gets no key: the field is read per object (object-identity
     *  ruling 1), and naming it would join `box`'s field to whoever wrote `this`'s. Static
     *  reads were ruled in on 2026-10-26, `this`'s fields on 2026-10-31 (D00 §5). */
    private static String receiverFieldOf(SourceValue value, InsnList instructions,
                                          Frame<SourceValue>[] frames, boolean isStatic) {
        AbstractInsnNode producer = ValueSources.singleSource(value);
        if (!(producer instanceof FieldInsnNode field)) return null;
        if (field.getOpcode() == Opcodes.GETFIELD) {
            Frame<SourceValue> read = frames[instructions.indexOf(field)];
            if (isStatic || read == null) return null;
            AbstractInsnNode object = ValueSources.singleSource(read.getStack(read.getStackSize() - 1));
            if (!(object instanceof VarInsnNode load) || load.var != 0) return null;
        } else if (field.getOpcode() != Opcodes.GETSTATIC) {
            return null;
        }
        return field.owner + "#" + field.name + ".";
    }

    private static String callSiteJson(String documentId, String callerSymbol, CallTargets.Target invoke,
                                       int ordinal, Integer receiver, Integer receiverParameter,
                                       String receiverField, boolean receiverOnThis,
                                       Integer result, String implementation,
                                       List<String> arguments, Integer dominator,
                                       boolean onEveryExit, Integer postDominator,
                                       boolean reachesReturn, Integer loopGroup) {
        TreeMap<String, String> target = new TreeMap<>();
        // The owner goes through the same symbol grammar every type reference
        // uses, so an array receiver reads as `java/lang/String#[]` here too
        // rather than as the raw descriptor ASM hands back.
        target.put("owner", JsonOut.string(TypeRefs.descriptorName(Type.getObjectType(invoke.owner()))));
        target.put("name", JsonOut.string(invoke.name()));
        // D00 §5: the descriptor is what makes the target unambiguous — two
        // methods named `execute` are not the same method.
        target.put("descriptor", JsonOut.string(invoke.descriptor()));

        TreeMap<String, String> fact = new TreeMap<>();
        fact.put("kind", JsonOut.string("call_site"));
        fact.put("document_id", JsonOut.string(documentId));
        fact.put("caller", JsonOut.string(callerSymbol));
        fact.put("target", JsonOut.object(target));
        fact.put("invoke_kind", JsonOut.string(invoke.invokeKind()));
        // Capability 9.17, written only where a dispatch names a body its
        // target does not — which today is a `LambdaMetafactory` indy and
        // nothing else. Absent rather than null on every other site, for the
        // reason an argument's own optional keys are absent: a key on every
        // call site would rewrite every fact file to say "not applicable"
        // 2,500 times, and D00 §5 already makes an absent optional key
        // unambiguous.
        if (implementation != null) fact.put("implementation", implementation);
        fact.put("ordinal", String.valueOf(ordinal));
        fact.put("receiver", receiver == null ? "null" : String.valueOf(receiver));
        // Absent rather than null on every site whose receiver is not a parameter — the
        // rule `implementation` follows two lines up, for the same reason.
        if (receiverParameter != null) fact.put("receiver_parameter", String.valueOf(receiverParameter));
        // Absent on every site whose receiver is not a GETSTATIC or a GETFIELD on `this`, by
        // the same rule.
        if (receiverField != null) fact.put("receiver_field", JsonOut.string(receiverField));
        // Written only for a field of `this`; absent, a named receiver field is a static one.
        if (receiverOnThis) fact.put("receiver_field_kind", JsonOut.string("instance"));
        fact.put("result", result == null ? "null" : String.valueOf(result));
        fact.put("arguments", JsonOut.array(arguments));
        putPosition(fact, dominator, onEveryExit, postDominator, reachesReturn, loopGroup);
        return JsonOut.object(fact);
    }

    /** Rule 9's five fields (D00 §5). {@code dominator}, {@code post_dominator} and
     *  {@code loop_group} are absent where no site dominates or post-dominates this one, or it
     *  is in no loop — the rule {@code implementation} follows — and {@code on_every_exit} and
     *  {@code reaches_return} are written on every site, false included: absent, a reader takes
     *  the position as not computed, never as "runs on every path" or "reaches a return". */
    private static void putPosition(TreeMap<String, String> fact, Integer dominator,
                                    boolean onEveryExit, Integer postDominator,
                                    boolean reachesReturn, Integer loopGroup) {
        if (dominator != null) fact.put("dominator", String.valueOf(dominator));
        fact.put("on_every_exit", String.valueOf(onEveryExit));
        if (postDominator != null) fact.put("post_dominator", String.valueOf(postDominator));
        fact.put("reaches_return", String.valueOf(reachesReturn));
        if (loopGroup != null) fact.put("loop_group", String.valueOf(loopGroup));
    }

    /** The type an {@code ATHROW} leaves with, or null where the stack value names
     *  none. The exception object is the top of stack; its producing instruction is a
     *  {@code NEW} for the overwhelmingly common `throw new Foo(...)`, an invoke for a
     *  helper-built one ({@link #typeOf} reads its declared return type as a bound), and
     *  anything else — a caught exception rethrown, a field read — does not name a type
     *  here without a resolution pass this one is not.
     *
     *  <p>Null rather than a guess. A throw whose type could not be read still emits its
     *  site, because the EXIT is the fact and the type is the detail: silence about the
     *  exit is the defect being fixed, and replacing it with silence about unreadable
     *  exits would fix half of it. */
    private static String thrownType(Frame<SourceValue> frame) {
        SourceValue thrown = frame.getStack(frame.getStackSize() - 1);
        // EVERY producer, then exactly one distinct answer or none — never the first one
        // iteration happens to reach. Two reasons, and either alone would be enough.
        //
        // Determinism (NFR-1). `SourceValue.insns` is ASM's `SmallSet` while it holds at
        // most two producers and a `java.util.HashSet` beyond that, and
        // `AbstractInsnNode` overrides neither `hashCode` nor `equals` — so past two
        // branches the iteration order is IDENTITY-HASH order, which varies between runs
        // of the same JVM on the same bytes. Measured: one class file, six runs under
        // different `-XX:hashCode=` strategies, four different answers. Fact files are
        // byte-compared across runs.
        //
        // And the rule `ValueSources` and `MethodReturnFacts` apply. `singleSource` refuses a value
        // merged from two producers, and `MethodReturnFacts.methodReturns` refuses to pick between two
        // `return` statements — "two possible answers and no single one; picking either
        // would be a fact about code that may never run". A `throw` merged from two
        // branches is the same shape and gets the same answer.
        String only = null;
        for (AbstractInsnNode source : thrown.insns) {
            String candidate = typeOf(source);
            if (candidate == null) return null;
            if (only == null) {
                only = candidate;
            } else if (!only.equals(candidate)) {
                return null;
            }
        }
        return only;
    }

    /** The type one producer of a thrown value names, or null where it names none.
     *
     *  <p>{@code NEW} is the exact runtime type. An invoke's DECLARED RETURN type is a
     *  BOUND — a subclass may be what actually flies — and it is recorded anyway because
     *  the class file states it, which is the difference between a bound and a guess.
     *  MEASURED on the fixture: the {@code NEW} walk alone read 14 of 39 sites and this
     *  takes it to 34, because a helper-built exception is how Kotlin's {@code Intrinsics}
     *  and most factory methods throw. The five that still read none are rethrows, whose
     *  type lives in the try-catch table this pass does not read. */
    private static String typeOf(AbstractInsnNode source) {
        if (source.getOpcode() == Opcodes.NEW) {
            return ((TypeInsnNode) source).desc;
        }
        if (source instanceof MethodInsnNode call) {
            Type returned = Type.getReturnType(call.desc);
            return returned.getSort() == Type.OBJECT ? returned.getInternalName() : null;
        }
        return null;
    }

    /** D00 §5's throw site: a call-site-shaped fact whose target is the thrown type.
     *
     *  <p>{@code name} and {@code descriptor} are ABSENT rather than empty. There is no
     *  method here, and an empty string would be a name that matches nothing while
     *  looking like one — the same reason {@code implementation} is absent on every site
     *  that is not a lambda. Consumers joining `target` to method symbols therefore find
     *  nothing, which is correct: a throw dispatches to no body.
     *
     *  <p>{@code receiver} and {@code result} are null for the same reason. A throw
     *  returns nothing to anybody. */
    private static String throwSiteJson(String documentId, String callerSymbol, int ordinal,
                                         String thrownOwner, Integer dominator,
                                         boolean onEveryExit, Integer postDominator,
                                       boolean reachesReturn, Integer loopGroup) {
        TreeMap<String, String> target = new TreeMap<>();
        target.put("owner", thrownOwner == null ? "null" : JsonOut.string(thrownOwner + "#"));

        TreeMap<String, String> fact = new TreeMap<>();
        fact.put("kind", JsonOut.string("call_site"));
        fact.put("document_id", JsonOut.string(documentId));
        fact.put("caller", JsonOut.string(callerSymbol));
        fact.put("target", JsonOut.object(target));
        fact.put("invoke_kind", JsonOut.string("throw"));
        fact.put("ordinal", String.valueOf(ordinal));
        fact.put("receiver", "null");
        fact.put("result", "null");
        fact.put("arguments", JsonOut.array(List.of()));
        putPosition(fact, dominator, onEveryExit, postDominator, reachesReturn, loopGroup);
        return JsonOut.object(fact);
    }
}
