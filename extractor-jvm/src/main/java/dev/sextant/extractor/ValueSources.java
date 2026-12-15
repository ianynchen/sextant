package dev.sextant.extractor;

import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.analysis.SourceValue;

/** Names what a stack value came from. */
final class ValueSources {
    private ValueSources() {}

    /** The local slot each declared parameter starts at, counting from {@code
     *  firstSlot} — 1 where slot 0 holds {@code this} (a constructor is never
     *  static), 0 for a static method, which is the only difference between
     *  the two callers. {@code long}/{@code double} occupy two slots, so a
     *  parameter's own index and its starting slot agree only up to the first
     *  wide one — the mapping the two-slot fixture case pins. */
    static int[] parameterSlotsOf(String descriptor, int firstSlot) {
        Type[] parameterTypes = Type.getArgumentTypes(descriptor);
        int[] slots = new int[parameterTypes.length];
        int slot = firstSlot;
        for (int i = 0; i < parameterTypes.length; i++) {
            slots[i] = slot;
            slot += parameterTypes[i].getSize();
        }
        return slots;
    }

    /** The parameter index whose slot this is, or -1 when the loaded slot is
     *  not a parameter's own starting slot at all — {@code this} itself, a
     *  local declared inside the constructor body, or the second slot of a
     *  wide parameter loaded on its own (which no real bytecode does, since a
     *  {@code long}/{@code double} load always names the first slot). */
    static int indexOfSlot(int[] parameterSlots, int slot) {
        for (int i = 0; i < parameterSlots.length; i++) {
            if (parameterSlots[i] == slot) return i;
        }
        return -1;
    }

    static AbstractInsnNode singleSource(SourceValue value) {
        // Exactly one producer, or nothing. A parameter counts as one of them
        // — it carries the marker MethodFlow.CopyTransparentSourceInterpreter gave its
        // initial value — so a slot merged from a parameter and a literal is
        // two producers and reads as none, exactly as two literals do. That
        // costs recall against the empty set a parameter used to contribute,
        // and it is the point: reporting the literal there asserted one
        // branch's value as the whole argument.
        if (value == null || value.insns.size() != 1) return null;
        return value.insns.iterator().next();
    }
}
