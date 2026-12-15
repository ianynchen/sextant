package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import java.util.TreeMap;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.FieldInsnNode;
import org.objectweb.asm.tree.IincInsnNode;
import org.objectweb.asm.tree.InsnList;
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
import org.objectweb.asm.tree.analysis.Frame;
import org.objectweb.asm.tree.analysis.SourceValue;

/** Emits the {@code field_write} facts of one method body. */
final class FieldWriteFacts {
    private FieldWriteFacts() {}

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
    static List<String> fieldWrites(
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
                        frames = MethodFlow.analyze(methodSymbol, method);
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
                        frames = MethodFlow.analyze(methodSymbol, method);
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
     *  rule {@link MethodFlow.CopyTransparentSourceInterpreter} already applies), and CP-33 row 7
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
        // `CallSiteFacts.callSites` puts in `caller`, built by `ClassScanner` once per method. Without it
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
}
