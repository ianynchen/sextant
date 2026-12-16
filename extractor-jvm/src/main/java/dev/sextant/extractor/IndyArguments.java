package dev.sextant.extractor;

import org.objectweb.asm.Handle;
import org.objectweb.asm.tree.InvokeDynamicInsnNode;

/** Reads what the bootstrap arguments of an {@code invokedynamic} site name. */
final class IndyArguments {
    private IndyArguments() {}

    /** The handle of the method a {@code LambdaMetafactory} call site will
     *  invoke, or null when this indy is bootstrapped by something else — a
     *  string concatenation, a record's generated {@code equals}, a framework's
     *  own bootstrap. Those are honest {@code unresolved}s: there is no
     *  implementation method to name.
     *
     *  <p>Both {@code metafactory} and {@code altMetafactory} put the
     *  implementation handle in the same slot, behind the SAM method type. The
     *  gate is the bootstrap's OWNER for that reason, never its name.
     *
     *  <p>Two readers, asking the same question at different sites: the {@code
     *  lambda} argument kind, where a lambda is HANDED to another call, and
     *  {@link CallSiteFacts#implementationOf} (capability 9.17), where the indy is the call
     *  site itself. The second exists because the first only fires where the
     *  lambda fills an argument slot — a lambda that is returned, stored in a
     *  field, or invoked through its own interface reaches no slot, and its
     *  body was then named nowhere. The first also reads the handle's KIND, to
     *  count captured values, which is why the handle and not its symbol is
     *  what this returns. */
    static Handle lambdaHandle(InvokeDynamicInsnNode indy) {
        if (!"java/lang/invoke/LambdaMetafactory".equals(indy.bsm.getOwner())) return null;
        if (indy.bsmArgs.length < 2 || !(indy.bsmArgs[1] instanceof Handle implementation)) return null;
        return implementation;
    }

    /** The symbol of the method a {@link #lambdaHandle} names, spelled as the
     *  **bare descriptor path** — {@code java/lang/String#trim(sig_…).} —
     *  with no coordinates prefix, exactly like the {@code class}, {@code enum}
     *  and {@code instance} kinds beside it. A method reference is very often
     *  into a library, and D00 §1 requires that two modules seeing the same
     *  library type produce the same string: stamping the *caller's* module
     *  coordinates onto {@code java/lang/String} would mint a different symbol
     *  for {@code String::trim} in every module that used it, and none of them
     *  would join to the other. An in-module reference is joined to its own
     *  method fact by the descriptor suffix, which is what every consumer of
     *  these symbols already keys on. */
    static String lambdaSymbol(Handle implementation) {
        return JsonOut.string(implementation.getOwner() + "#" + implementation.getName()
            + "(" + SymbolNames.disambiguatorOf(implementation.getDesc()) + ").");
    }
}
