package dev.sextant.extractor;

import org.objectweb.asm.Opcodes;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.InvokeDynamicInsnNode;
import org.objectweb.asm.tree.MethodInsnNode;

/** Reads what one call instruction invokes. */
final class CallTargets {
    private CallTargets() {}

    /** What a call site needs to know about its callee, read from whichever of
     *  the JVM's two invoke shapes this instruction is — or null when it is not
     *  an invoke at all.
     *
     *  <p>An {@code invokedynamic} is a call site (D00 §5's {@code dynamic}
     *  dispatch form) and skipping it would be silent: the value it produces is
     *  already reachable as another argument's {@code source}, so an unemitted
     *  indy leaves that join pointing at nothing — a string concatenation, a
     *  lambda, a record's {@code toString} all dead-end there. */
    static Target targetOf(AbstractInsnNode insn) {
        if (insn instanceof MethodInsnNode invoke) {
            return new Target(invoke.owner, invoke.name, invoke.desc,
                              invokeKind(invoke.getOpcode()),
                              invoke.getOpcode() != Opcodes.INVOKESTATIC);
        }
        if (insn instanceof InvokeDynamicInsnNode indy) {
            // An indy has no receiver, and therefore no owner in the sense every
            // other call site means it: the name and descriptor on the
            // instruction describe the *call site's* signature, not a method on
            // some type. What does say what the site means is the bootstrap
            // method's owner — `LambdaMetafactory`, `StringConcatFactory`,
            // `ObjectMethods` — so that is what `owner` records, and a consumer
            // reading the target triple learns which of them it is looking at
            // rather than "a method called `apply` on nothing in particular".
            return new Target(indy.bsm.getOwner(), indy.name, indy.desc, "dynamic", false);
        }
        return null;
    }

    /** One invoke's callee, in the two spellings the JVM has for it. */
    record Target(String owner, String name, String descriptor, String invokeKind,
                  boolean hasReceiver) {}

    /** D00 §5's dispatch forms, named after the JVM's own five —
     *  {@code dynamic} is settled at {@link #targetOf}, where the instruction
     *  shape rather than an opcode decides it. */
    private static String invokeKind(int opcode) {
        return switch (opcode) {
            case Opcodes.INVOKESTATIC -> "static";
            case Opcodes.INVOKEINTERFACE -> "interface";
            case Opcodes.INVOKESPECIAL -> "special";
            default -> "virtual";
        };
    }
}
