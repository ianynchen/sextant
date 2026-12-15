package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeMap;
import org.objectweb.asm.Handle;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.FieldInsnNode;
import org.objectweb.asm.tree.IincInsnNode;
import org.objectweb.asm.tree.InsnList;
import org.objectweb.asm.tree.InvokeDynamicInsnNode;
import org.objectweb.asm.tree.JumpInsnNode;
import org.objectweb.asm.tree.LabelNode;
import org.objectweb.asm.tree.LdcInsnNode;
import org.objectweb.asm.tree.LookupSwitchInsnNode;
import org.objectweb.asm.tree.MethodInsnNode;
import org.objectweb.asm.tree.MethodNode;
import org.objectweb.asm.tree.TableSwitchInsnNode;
import org.objectweb.asm.tree.TryCatchBlockNode;
import org.objectweb.asm.tree.TypeInsnNode;
import org.objectweb.asm.tree.VarInsnNode;
import org.objectweb.asm.tree.analysis.Analyzer;
import org.objectweb.asm.tree.analysis.AnalyzerException;
import org.objectweb.asm.tree.analysis.Frame;
import org.objectweb.asm.tree.analysis.SourceInterpreter;
import org.objectweb.asm.tree.analysis.SourceValue;

/** Per-method dataflow: which instruction produced each value an invoke
 *  consumes, emitted as D00 §5's {@code call_site} facts.
 *
 *  <p>Uses ASM's {@code Analyzer} with {@code SourceInterpreter}, because a
 *  {@code SourceValue}'s instruction set holds exactly one element for a
 *  straight-line producer and several after a branch merge — which is precisely
 *  the resolved/unresolved line D00 §5 draws. A merged value is genuinely two
 *  possible producers, and picking one of them would be a fact about code that
 *  may never run.
 *
 *  <p>Value ids are instruction indices: deterministic by construction (NFR-1),
 *  and meaningless across methods on purpose. D00 §5 makes that a property, not
 *  a limitation — chain reconstruction is a within-method join, and a chain that
 *  crosses a method boundary stops honestly rather than being stitched by
 *  proximity. */
public final class MethodFlow {
    private MethodFlow() {}

    /** One JSON line per invoke instruction — {@code invokedynamic} included,
     *  which is why an {@code ordinal} counts positions a reader of the source
     *  cannot always see: a string concatenation is an invoke to the JVM. */
    public static List<String> callSites(String documentId, String callerSymbol, MethodNode method) {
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
        FlowGraph graph = new FlowGraph(new CopyTransparentSourceInterpreter());
        Frame<SourceValue>[] frames = analyze(callerSymbol, method, graph);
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
            // It is still not a `method_return` — `methodReturns` refuses it for the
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

    /** The per-method dataflow pass both fact kinds read, or **null** where the
     *  analyser could not walk the body. Shared rather than duplicated, so
     *  {@link #callSites} and {@link #methodReturns} can never disagree about
     *  which value a given instruction popped. */
    private static Frame<SourceValue>[] analyze(String callerSymbol, MethodNode method) {
        return analyze(callerSymbol, method, new Analyzer<>(new CopyTransparentSourceInterpreter()));
    }

    private static Frame<SourceValue>[] analyze(String callerSymbol, MethodNode method,
                                                Analyzer<SourceValue> analyzer) {
        try {
            return analyzer.analyze(ownerOf(callerSymbol), method);
        } catch (AnalyzerException unanalysable) {
            return null;
        }
    }

    /** D00 §5's {@code method_return} (capability 9.18): one line per return
     *  instruction, naming the value the method hands back.
     *
     *  <p>The value chain that makes a round trip readable is already extracted
     *  — an argument carries the {@code source} id of the call that produced it,
     *  and 993 of `mall-admin`'s 1,817 argument slots carry one — so
     *  {@code CommonPage#restPage}'s result flowing into {@code
     *  CommonResult#success} is a fact today. What was missing is the last link:
     *  nothing said that {@code success}'s result is what the METHOD returns.
     *  This is that link, and it is the same machinery one instruction further.
     *
     *  <p>**Every return form, not only {@code ARETURN}**, and the bytecode is
     *  modelled rather than collapsed:
     *
     *  <ul>
     *  <li>A primitive return reads through the same argument grammar an
     *  argument slot does, against the method's own declared return type — which
     *  is load-bearing for exactly the reason it is at a call site: a boolean
     *  and an int both arrive as {@code ICONST_*}.</li>
     *  <li>A {@code void} return pops nothing, and that is an ANSWER rather than
     *  a failure to read one: {@code value} is written as {@code null}, which no
     *  value-returning form can produce, so "returns nothing" is distinguishable
     *  from "returns something this pass could not name" ({@code
     *  {"kind":"unresolved"}}). The distinction is the whole reason the value is
     *  an argument entry and not a bare id.</li>
     *  <li>Several returns in one method are several facts, each with its own
     *  {@code ordinal}. A method with two {@code return} statements has two
     *  possible answers and no single one; picking either would be a fact about
     *  code that may never run, which is the same rule {@link ValueSources#singleSource}
     *  applies to a merged value.</li>
     *  </ul>
     *
     *  <p>{@code ATHROW} is deliberately not a return. It leaves the method
     *  without handing a value back, and D00 §5 already reserves a separate
     *  {@code throw} observation for it; recording one here would put an
     *  exception in the position a caller reads as a returned value.
     *
     *  <p>An unreachable return keeps its ordinal and emits nothing, exactly as
     *  an unreachable invoke does in {@link #callSites}: the position is a
     *  property of the instruction list, not of what the analyser reached. */
    public static List<String> methodReturns(String documentId, String methodSymbol,
                                             MethodNode method) {
        Frame<SourceValue>[] frames = analyze(methodSymbol, method);
        if (frames == null) return List.of();
        Type returnType = Type.getReturnType(method.desc);
        int[] parameterSlots = ValueSources.parameterSlotsOf(
            method.desc, (method.access & Opcodes.ACC_STATIC) != 0 ? 0 : 1);
        InsnList instructions = method.instructions;
        AbstractInsnNode[] insns = instructions.toArray();
        List<String> lines = new ArrayList<>();
        int ordinal = 0;
        for (int i = 0; i < insns.length; i++) {
            if (!FlowGraph.isReturn(insns[i].getOpcode())) continue;
            Frame<SourceValue> frame = frames[i];
            if (frame == null) {
                ordinal++;
                continue;
            }
            String value = insns[i].getOpcode() == Opcodes.RETURN
                ? null
                : ArgumentJson.argumentJson(frame.getStack(frame.getStackSize() - 1), returnType, instructions,
                               parameterSlots, frames, i);
            lines.add(methodReturnJson(documentId, methodSymbol, ordinal++, value));
        }
        return lines;
    }

    private static String methodReturnJson(String documentId, String methodSymbol, int ordinal,
                                           String value) {
        TreeMap<String, String> fact = new TreeMap<>();
        fact.put("kind", JsonOut.string("method_return"));
        fact.put("document_id", JsonOut.string(documentId));
        fact.put("method", JsonOut.string(methodSymbol));
        fact.put("ordinal", String.valueOf(ordinal));
        // Written even when null, unlike an argument's own optional keys: here
        // the null IS the fact — a void return hands nothing back — and an
        // absent key would be indistinguishable from an extractor that does
        // not produce this at all.
        fact.put("value", value == null ? "null" : value);
        return JsonOut.object(fact);
    }

    /** D00 §5's {@code field_write}: any method, direct traces only. A {@code PUTFIELD} on
     *  {@code this} or a {@code PUTSTATIC}, whose value is a bare load of a parameter the
     *  method never stores to, an
     *  {@code LDC} constant, or a CALL'S RESULT with nothing but a cast in between, in the
     *  write's own basic block — and each of those is the whole rule. A computed assignment
     *  (concatenation, a default expression, a value parked in a local first, a value two
     *  branches merge at the write) never presents one of them, so it
     *  emits nothing and the resolution that would have followed it degrades honestly
     *  rather than guessing a source.
     *
     *  <p>Scanned against the instruction list with label/line-number/frame
     *  pseudo-instructions filtered out first — they carry no opcode and are
     *  not computation, so their presence between the real instructions
     *  must not count as "something intervened". */
    public static List<String> fieldWrites(
            String documentId, String methodSymbol, MethodNode method) {
        // **ANY METHOD, not constructors only** (spec 2026-10-18-the-sixth-edge-design.md §0).
        // The `<init>` guard that stood here was never a soundness rule: a setter's
        // assignment is the same instruction sequence as a constructor's, which CP-33 row 1
        // measured — `aload_0; aload_1; putfield`, "the triple, unchanged". Lifting it was
        // measured too, by building this change and re-scanning: `spring-petclinic-rest` 86
        // field writes becomes 237 and `apollo-portal` 553 becomes 1,638, so the guard was
        // hiding about two thirds of the writes on real code. `OI-136` had always described
        // capability 9.19 as exactly this: "a write OUTSIDE an initialiser and a
        // method-filter change".
        //
        // **A static method's PUTFIELD stays out, and that is a soundness rule rather than a
        // filter.** Slot 0 holds `this` for an instance method, which is what the `ALOAD 0`
        // below reads; in a static method slot 0 is the FIRST PARAMETER, so the same
        // instructions write another object's field. Static methods are scanned now only for
        // `PUTSTATIC` (CP-33 row 6, 2026-10-26), whose parameters count from slot 0.
        boolean isStatic = (method.access & Opcodes.ACC_STATIC) != 0;
        int[] parameterSlots = ValueSources.parameterSlotsOf(method.desc, isStatic ? 0 : 1);
        List<AbstractInsnNode> real = new ArrayList<>();
        for (AbstractInsnNode insn : method.instructions) {
            if (insn.getOpcode() >= 0) real.add(insn);
        }
        int[] block = basicBlocks(method, real);
        Set<Integer> stored = storedSlots(real);
        // The dataflow pass, run only for the one shape that needs it — a call's result
        // written into a field, whose receiver load can sit any distance below the value —
        // and at most once per method. Every other shape is syntactic.
        Frame<SourceValue>[] frames = null;
        boolean analysed = false;
        List<String> lines = new ArrayList<>();
        for (int p = 0; p < real.size(); p++) {
            if (!(real.get(p) instanceof FieldInsnNode put)) continue;
            boolean onThis = put.getOpcode() == Opcodes.PUTFIELD;
            if (!onThis && put.getOpcode() != Opcodes.PUTSTATIC) continue;
            if (onThis && isStatic) continue;
            // **A write the SAME BASIC BLOCK overwrites never happens, and reporting it
            // publishes a value nothing can read.** `private String topic = "default";`
            // plus `this.topic = topic;` in the one constructor puts both writes in one
            // straight line — `ldc; putfield; aload_1; putfield`, measured — and the
            // initialiser is dead on every path. Found by review before this shipped, where
            // the dead literal was published as a `resolved` destination.
            //
            // **Only within one block, which is sound in the under-reporting direction.**
            // A later write behind a branch (`if (p) this.f = "b";`) leaves the earlier one
            // live when the branch is not taken, so it is kept. The case this therefore
            // still over-reports is an initialiser overwritten on EVERY branch of an
            // if/else, which needs post-dominance rather than a block comparison; the
            // register carries it rather than this comment pretending otherwise.
            if (overwrittenInBlock(real, block, p, put)) continue;
            AbstractInsnNode written = p > 0 ? real.get(p - 1) : null;
            // `PUTFIELD` needs its receiver to be `this`, which the triple reads as the
            // `ALOAD 0` right below the value; `PUTSTATIC` has no receiver at all, so the
            // value load alone is the pair.
            //
            // **And the pair or triple must sit in the write's OWN basic block.** The
            // instruction right below a write is the value only on the straight line into
            // it: where two branches join AT the write, it is the last branch's value and
            // the other branch's is just as live. `static String URL = PROD ? "https://prod…"
            // : "https://staging…"` compiles to `getstatic; ifeq L1; ldc prod; goto L2; L1:
            // ldc staging; L2: putstatic`, and reading `ldc staging` as the field's one
            // writer published a `resolved` staging address for a field that also holds the
            // production one — measured on javac 21 and on kotlinc 2.2's `?:` and `if`
            // expressions, before this rule (CP-33 row 9). A merged value emits nothing, and
            // a read of the field answers `no_writer`, which is true.
            boolean direct = p > 0 && block[p - 1] == block[p]
                && (!onThis
                    || (p >= 2 && block[p - 2] == block[p]
                        && real.get(p - 2) instanceof VarInsnNode receiverLoad
                        && receiverLoad.getOpcode() == Opcodes.ALOAD && receiverLoad.var == 0));
            // **Three kinds of write, and the last two were invisible until 2026-10-18 and
            // 2026-10-26.** `this.f = parameter` loads the value from a local slot; `private
            // String f = "literal"` loads it from the CONSTANT POOL, which javac compiles into
            // the constructor as `ALOAD 0; LDC; PUTFIELD` (`OI-138` cause 2); and `this.c =
            // Factory.make()` stores a call's result. The fact could only say "from parameter
            // N", so the other two had nothing to point at and no fact was emitted — the walk
            // then answered `no_writer` about a value one line above the read. Measured on
            // `spring-petclinic-microservices`, where an outbound HOST is held as a literal
            // and the published row carried no address at all; and on the CP-54 probe, where
            // every read of a Ktor client held in a top-level `val` answered the same.
            if (direct && written instanceof VarInsnNode valueLoad && isLoad(valueLoad.getOpcode())) {
                int parameterIndex = ValueSources.indexOfSlot(parameterSlots, valueLoad.var);
                // **A parameter's slot holds the parameter only where nothing stores to it.**
                // `if (!host.startsWith("https://")) host = "https://fallback…"; HOST = host;`
                // loads slot 0 right below the write, in the write's own block, and the slot
                // holds the caller's argument on one path and the fallback on the other;
                // `u = u.trim(); this.u = u;` holds the call's result on every path. Reported
                // as `from_parameter`, the caller's argument was published as the field's
                // value. Any store to the slot, anywhere in the method, refuses it — a
                // syntactic scan with no flow analysis, and sound in the under-reporting
                // direction.
                if (parameterIndex < 0 || stored.contains(valueLoad.var)) continue;
                lines.add(fieldWriteJson(documentId, methodSymbol, put, parameterIndex, null));
            } else if (direct && written instanceof LdcInsnNode constant) {
                // The declared type is handed over for the shared mapping's sake; for a
                // FIELD write it never decides anything, because javac has no `LDC` for an
                // int small enough to be a boolean. It is the call-site caller that needs
                // it.
                String value = ArgumentJson.literalEntry(constant.cst, Type.getType(put.desc));
                // A constant with no kind in D00 §5's table emits NOTHING rather than a
                // write whose value nobody can read.
                //
                // **The small-integer opcodes (`ICONST_*`, `BIPUSH`, `SIPUSH`) are not read
                // here, and the honest reason is not frequency.** A census over every
                // compiled module under `examples/` (3,568 classes, 56 modules) counts 7
                // `LDC` writes against 6 small-constant ones (`denyAll:Z`, `callCount:I`,
                // `accumulatedCallTime:J`), so "no measured input" would be false — what is
                // true is that none of the six is an ADDRESS or a destination, which is what
                // a consumer of this fact reads it for. An int arm would be a mechanism with
                // measured input and no measured consumer.
                if (value != null) {
                    lines.add(fieldWriteJson(documentId, methodSymbol, put, -1, value));
                }
            } else {
                // **A CALL'S RESULT** (CP-33 row 7; ruled "build both now", 2026-10-26). The
                // value is the argument-grammar entry a call argument fed by a call already
                // carries — `unresolved` with the call's `source` — so the walk resolves it in
                // the WRITER's frame exactly as it would that argument. Only an invoke with a
                // result qualifies: an `<init>` returns nothing (the value a `NEW` built is
                // the `NEW`'s, and is reported just below), and an `invokedynamic` is either a
                // concatenation — computed — or a lambda, which names a body and not a value.
                //
                // **A value built with `new X(…)` is the `NEW`'s** (ruling 1 of
                // 2026-10-30-object-identity-design.md): `aload_0; new X; dup; <args>;
                // invokespecial <init>; putfield`. The `<init>` right below the write is
                // void, so the value is found through the frame — the top of the stack at the
                // write has the `NEW` as its one source, the DUP minting no value of its own —
                // and reported as the `instance` entry a `new` argument carries, whose
                // `source` is the `NEW`'s index in the FULL instruction list, the id the
                // constructor call site's `receiver` carries. The `NEW` must sit in the
                // write's own basic block, the rule every other shape keeps.
                if (endsInConstructorCall(real, p)) {
                    if (!analysed) {
                        frames = analyze(methodSymbol, method);
                        analysed = true;
                    }
                    TypeInsnNode built = newBefore(frames, method.instructions, put);
                    if (built != null && block[real.indexOf(built)] == block[p]
                            && (!onThis || writesThis(frames, method.instructions, put))) {
                        lines.add(fieldWriteJson(documentId, methodSymbol, put, -1,
                            ArgumentJson.producerJson(built, Type.getType(put.desc), method.instructions,
                                         parameterSlots, null, -1)));
                        continue;
                    }
                }
                MethodInsnNode call = callBefore(real, block, p);
                if (call == null) continue;
                if (onThis) {
                    if (!analysed) {
                        frames = analyze(methodSymbol, method);
                        analysed = true;
                    }
                    if (!writesThis(frames, method.instructions, put)) continue;
                }
                lines.add(fieldWriteJson(documentId, methodSymbol, put, -1,
                    ArgumentJson.producerJson(call, Type.getType(put.desc), method.instructions,
                                 parameterSlots, null, -1)));
            }
        }
        return lines;
    }

    /** The invoke whose result is the value a write at {@code p} stores, or null. The value
     *  is the top of the stack, so the instruction right below the write produced it — with
     *  a {@code CHECKCAST} looked through, because a cast re-labels the same reference (the
     *  rule {@link CopyTransparentSourceInterpreter} already applies), and CP-33 row 7
     *  measured javac putting one there for a generic call's erased result.
     *
     *  <p>The call must be in the write's own basic block, the rule the load and constant
     *  shapes keep too: {@code if (f) HttpClient {…} else HttpClient {…}} ends each branch
     *  with its own factory call, and the one right below the write is only the else's. The
     *  CALL's block is compared, not the cast's, since a cast can sit after the join. */
    private static MethodInsnNode callBefore(List<AbstractInsnNode> real, int[] block, int p) {
        int at = p - 1;
        while (at >= 0 && real.get(at).getOpcode() == Opcodes.CHECKCAST) at--;
        if (at < 0 || block[at] != block[p]) return null;
        if (!(real.get(at) instanceof MethodInsnNode call)) return null;
        return Type.getReturnType(call.desc).getSort() == Type.VOID ? null : call;
    }

    /** Whether the instruction right below the write at {@code p} is a constructor call,
     *  the cheap test that keeps the dataflow pass off every method with no {@code new}
     *  stored into a field. */
    private static boolean endsInConstructorCall(List<AbstractInsnNode> real, int p) {
        return p > 0 && real.get(p - 1) instanceof MethodInsnNode call
            && call.getOpcode() == Opcodes.INVOKESPECIAL && "<init>".equals(call.name);
    }

    /** The {@code NEW} that built the value a write stores, read off the frame, or null. */
    private static TypeInsnNode newBefore(Frame<SourceValue>[] frames, InsnList instructions,
                                          FieldInsnNode put) {
        if (frames == null) return null;
        Frame<SourceValue> frame = frames[instructions.indexOf(put)];
        if (frame == null || frame.getStackSize() < 1) return null;
        return ValueSources.singleSource(frame.getStack(frame.getStackSize() - 1))
            instanceof TypeInsnNode created && created.getOpcode() == Opcodes.NEW ? created : null;
    }

    /** Whether the object a {@code PUTFIELD} writes into is {@code this} — read off the
     *  frame, because a call's arguments sit between the receiver load and the write
     *  ({@code aload_0; aload_1; iconst_0; invokeinterface; checkcast; putfield}, CP-33 row
     *  7), so no fixed distance finds it. {@code this} is slot 0's initial value, which the
     *  interpreter tags with its parameter marker; {@code other.f = …} loads something else
     *  and is refused, exactly as the triple's {@code ALOAD 0} refuses it. */
    private static boolean writesThis(Frame<SourceValue>[] frames, InsnList instructions,
                                      FieldInsnNode put) {
        if (frames == null) return false;
        Frame<SourceValue> frame = frames[instructions.indexOf(put)];
        if (frame == null || frame.getStackSize() < 2) return false;
        return ValueSources.singleSource(frame.getStack(frame.getStackSize() - 2))
            instanceof VarInsnNode receiver && receiver.var == 0;
    }

    /** Whether a LATER write to the same field sits in the same basic block as the write at
     *  {@code p}, which makes that write dead.
     *
     *  <p>Same field means same opcode, owner and name. A later {@code PUTFIELD} of the same
     *  name may write another object's field ({@code other.f = …}), and skipping the earlier
     *  write then under-reports — the sound direction, the one the branch rule takes too.
     */
    private static boolean overwrittenInBlock(
            List<AbstractInsnNode> real, int[] block, int p, FieldInsnNode put) {
        for (int j = p + 1; j < real.size(); j++) {
            if (block[j] != block[p]) return false;
            if (real.get(j) instanceof FieldInsnNode later
                    && later.getOpcode() == put.getOpcode()
                    && later.owner.equals(put.owner)
                    && later.name.equals(put.name)) {
                return true;
            }
        }
        return false;
    }

    /** A block number per REAL instruction: two instructions share one when control cannot
     *  enter or leave between them.
     *
     *  <p>A boundary is a jump or switch (control leaves), a {@code return}/{@code throw}
     *  (likewise), or a label something jumps to or a handler covers (control enters). A
     *  label javac emits only to anchor a line number is NOT a boundary — treating it as one
     *  would put every statement in its own block, which is how a first attempt at this left
     *  the dead-write case unfixed.
     */
    private static int[] basicBlocks(MethodNode method, List<AbstractInsnNode> real) {
        Set<LabelNode> entered = new HashSet<>();
        for (AbstractInsnNode insn : method.instructions) {
            if (insn instanceof JumpInsnNode jump) {
                entered.add(jump.label);
            } else if (insn instanceof TableSwitchInsnNode table) {
                entered.add(table.dflt);
                entered.addAll(table.labels);
            } else if (insn instanceof LookupSwitchInsnNode lookup) {
                entered.add(lookup.dflt);
                entered.addAll(lookup.labels);
            }
        }
        if (method.tryCatchBlocks != null) {
            for (TryCatchBlockNode handler : method.tryCatchBlocks) {
                entered.add(handler.handler);
                entered.add(handler.start);
                entered.add(handler.end);
            }
        }
        int[] block = new int[real.size()];
        int current = 0;
        int at = 0;
        for (AbstractInsnNode insn : method.instructions) {
            if (insn instanceof LabelNode label && entered.contains(label)) current++;
            if (insn.getOpcode() < 0) continue;
            block[at++] = current;
            int opcode = insn.getOpcode();
            boolean leaves = insn instanceof JumpInsnNode
                    || insn instanceof TableSwitchInsnNode
                    || insn instanceof LookupSwitchInsnNode
                    || (opcode >= Opcodes.IRETURN && opcode <= Opcodes.RETURN)
                    || opcode == Opcodes.ATHROW;
            if (leaves) current++;
        }
        return block;
    }

    /** Every local slot the method writes: an {@code xSTORE}'s, or an {@code IINC}'s. */
    private static Set<Integer> storedSlots(List<AbstractInsnNode> real) {
        Set<Integer> stored = new HashSet<>();
        for (AbstractInsnNode insn : real) {
            if (insn instanceof VarInsnNode store
                    && store.getOpcode() >= Opcodes.ISTORE && store.getOpcode() <= Opcodes.ASTORE) {
                stored.add(store.var);
            } else if (insn instanceof IincInsnNode increment) {
                stored.add(increment.var);
            }
        }
        return stored;
    }

    /** One of the five {@code xLOAD} opcodes — {@code ILOAD} through {@code
     *  ALOAD} are contiguous in the JVM's own numbering. */
    private static boolean isLoad(int opcode) {
        return opcode >= Opcodes.ILOAD && opcode <= Opcodes.ALOAD;
    }

    private static String fieldWriteJson(
            String documentId, String methodSymbol, FieldInsnNode field, int fromParameter,
            String value) {
        TreeMap<String, String> fact = new TreeMap<>();
        fact.put("kind", JsonOut.string("field_write"));
        fact.put("document_id", JsonOut.string(documentId));
        fact.put("field", JsonOut.string(field.owner + "#" + field.name + "."));
        // **WHICH method wrote it**, as the caller's own symbol form — the same string
        // `callSites` puts in `caller`, built by `ClassScanner` once per method. Without it
        // the fact says "some method's parameter N" and a reader has to guess among the
        // owner's methods: with the guard lifted a field commonly has several writers (a
        // constructor AND a setter, both assigning parameter 0), and guessing would cross to
        // the wrong method's callers and publish a value the field never held.
        //
        // The symbol rather than `name + desc`: the walk keys methods the way `call_edges`
        // names them, so carrying that form makes the edge a direct read instead of a
        // reconstruction nobody can check.
        fact.put("written_by", JsonOut.string(methodSymbol));
        // **Exactly one of the two**, and which one says what kind of write it was: a
        // parameter index, or the constant itself as an argument-grammar entry. `value` is
        // additive and absent by default, so every fact written before it reads unchanged
        // and `FACT_SCHEMA_VERSION` does not move — the property `written_by` and
        // `receiver_parameter` established, proved per release by
        // `scripts/probes/fact_additivity/run.py`.
        if (fromParameter >= 0) fact.put("from_parameter", String.valueOf(fromParameter));
        if (value != null) fact.put("value", value);
        return JsonOut.object(fact);
    }

    /** {@code SourceInterpreter}, except that **moving or re-typing a value is
     *  not producing it**. ASM's own {@code copyOperation} mints a fresh
     *  {@code SourceValue} attributed to the copying instruction; this one
     *  hands back the value it was given, so a value's source stays the
     *  instruction that computed it.
     *
     *  <p>{@code copyOperation} is called for exactly seventeen opcodes — the
     *  five loads, the five stores, the six DUPs and {@code SWAP} — and every
     *  one of them only relocates a value between the stack and a local. None
     *  computes anything, so none is an origin, and the rule needs no exception
     *  list.
     *
     *  <p>{@code CHECKCAST} does not arrive at {@code copyOperation} — ASM
     *  routes it through {@code unaryOperation} instead — but it earns the
     *  same treatment for the same reason: a successful cast is still the
     *  identical reference, only re-labelled with a narrower static type, so
     *  {@link #unaryOperation} special-cases it below rather than falling
     *  through to {@code SourceInterpreter}'s default (which would mint a new
     *  value, same as any other unary op that actually computes one).
     *
     *  <p>Three joins depend on this, and none is exotic:
     *
     *  <ul>
     *  <li>{@code NEW T; DUP; INVOKESPECIAL T.<init>} — without transparency the
     *  constructor's receiver names the DUP while the value handed to the
     *  enclosing call names the NEW, so one object carries two ids and D02 §2h's
     *  one-hop body follow has nothing to join on.</li>
     *  <li>{@code Request r = builder.build(); client.newCall(r);} — the shape
     *  every OkHttp caller actually writes. Without transparency the store and
     *  the reload sit between the two halves, {@code newCall}'s argument is an
     *  {@code unresolved} with no {@code source} at all, and a split builder
     *  chain cannot be reconstructed on honest code.</li>
     *  <li>{@code webClient.post().uri(...).bodyValue(...)} — a mid-chain hop
     *  inherited from a generic self-type interface ({@code UriSpec<S extends
     *  RequestHeadersSpec<S>>}) whose erased return type is the bound, not the
     *  caller's own narrower static type, so javac inserts a {@code CHECKCAST}
     *  between {@code uri(...)}'s result and {@code bodyValue(...)}'s receiver.
     *  Without transparency here, every WebClient/RestClient chain that sets a
     *  request body mid-chain stops one hop short of its terminal and derives
     *  nothing — proven live against the Phase 2C fixture's compiled
     *  {@code InventoryWebClient#reserve}/{@code OrdersRestClient#submitMirror}
     *  before this fix, both silently missing.</li>
     *  </ul>
     *
     *  <p>The cost, stated rather than discovered later: a receiver or argument
     *  that arrives as a **method parameter** has no producing instruction in
     *  this method — it existed before the first bytecode ran — so it now reads
     *  as null where it used to report the index of the load. That is the more
     *  honest answer, and nothing consumes the old one: a fluent root matches by
     *  owner and method, and a step join runs call-result to receiver. A local
     *  reassigned on two branches still merges to several producers and stays
     *  {@code unresolved}, which is the same honest silence as before.
     *
     *  <p>Second exception, and the reason the first one's cost is bounded:
     *  **a parameter's initial value names the slot it arrived in**. That
     *  emptiness above made an argument fed straight from a parameter
     *  indistinguishable from one the pass genuinely could not read — both a
     *  bare {@code unresolved}, which D00 §5's `parameter` kind now separates.
     *  It cannot be fixed by making the {@code xLOAD} a producer (that is the
     *  very thing the three joins above forbid), so the *initial* value carries
     *  a marker instead: a {@code VarInsnNode} naming the slot, deliberately
     *  **not in the instruction list**.
     *
     *  <p>Everything else then keeps working untouched, which is why the marker
     *  lives here rather than in a second scan of its own: copy transparency
     *  propagates it through a store and a reload, so a parameter parked in a
     *  local still reads as that parameter; a slot reassigned from a call
     *  carries the call's value and reports that; and two parameters merged on
     *  a branch are two producers, so they stay {@code unresolved} exactly as
     *  two merged literals do. Because the marker indexes nothing, it is never
     *  a value **id** — {@link #sourceId} refuses it, which is what keeps the
     *  receiver contract above true. */
    private static final class CopyTransparentSourceInterpreter extends SourceInterpreter {
        CopyTransparentSourceInterpreter() {
            super(Opcodes.ASM9);
        }

        @Override
        public SourceValue copyOperation(AbstractInsnNode insn, SourceValue value) {
            return value;
        }

        /** The marker described above. {@code this} is tagged the same way and
         *  costs nothing: slot 0 is no parameter of the descriptor, so it maps
         *  to no index and reads {@code unresolved}, exactly as it did before. */
        @Override
        public SourceValue newParameterValue(boolean isInstanceMethod, int local, Type type) {
            return new SourceValue(
                type.getSize(), new VarInsnNode(type.getOpcode(Opcodes.ILOAD), local));
        }

        /** {@code CHECKCAST} is the one unary op that re-labels a value's
         *  static type without computing a new one; every other unary op
         *  ({@code INSTANCEOF}, {@code ARRAYLENGTH}, {@code NEWARRAY}/
         *  {@code ANEWARRAY}, the numeric conversions, {@code GETFIELD}, …)
         *  genuinely produces a fresh value and keeps {@code
         *  SourceInterpreter}'s default behaviour. */
        @Override
        public SourceValue unaryOperation(AbstractInsnNode insn, SourceValue value) {
            return insn.getOpcode() == Opcodes.CHECKCAST ? value : super.unaryOperation(insn, value);
        }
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

    /** The owner's internal name, which is what {@code Analyzer.analyze} wants,
     *  read back out of the caller's symbol: the method symbol already carries
     *  it (D00 §1's {@code com/x/Y#member(sig_…).}), and a second parameter
     *  saying the same thing is a second place for it to disagree. */
    private static String ownerOf(String callerSymbol) {
        String descriptorPath = callerSymbol.substring(callerSymbol.lastIndexOf(' ') + 1);
        int member = descriptorPath.indexOf('#');
        return member < 0 ? descriptorPath : descriptorPath.substring(0, member);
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
        // And the rule this file already applies twice. `singleSource` refuses a value
        // merged from two producers, and `methodReturns` refuses to pick between two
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
