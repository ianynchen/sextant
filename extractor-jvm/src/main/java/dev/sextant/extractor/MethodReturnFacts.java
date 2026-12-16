package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;
import java.util.TreeMap;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.InsnList;
import org.objectweb.asm.tree.MethodNode;
import org.objectweb.asm.tree.analysis.Frame;
import org.objectweb.asm.tree.analysis.SourceValue;

/** Emits the {@code method_return} facts of one method body. */
final class MethodReturnFacts {
    private MethodReturnFacts() {}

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
     *  an unreachable invoke does in {@link CallSiteFacts#callSites}: the position is a
     *  property of the instruction list, not of what the analyser reached. */
    static List<String> methodReturns(String documentId, String methodSymbol,
                                      MethodNode method) {
        Frame<SourceValue>[] frames = MethodFlow.analyze(methodSymbol, method);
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
}
