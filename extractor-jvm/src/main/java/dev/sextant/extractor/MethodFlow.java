package dev.sextant.extractor;

import org.objectweb.asm.Opcodes;
import org.objectweb.asm.Type;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.MethodNode;
import org.objectweb.asm.tree.VarInsnNode;
import org.objectweb.asm.tree.analysis.Analyzer;
import org.objectweb.asm.tree.analysis.AnalyzerException;
import org.objectweb.asm.tree.analysis.Frame;
import org.objectweb.asm.tree.analysis.SourceInterpreter;
import org.objectweb.asm.tree.analysis.SourceValue;

/** Runs ASM's dataflow analysis over one method body.
 *
 *  <p>Uses ASM's {@code Analyzer} with {@code SourceInterpreter}, because a
 *  {@code SourceValue}'s instruction set holds exactly one element for a
 *  straight-line producer and several after a branch merge — which is precisely
 *  the resolved/unresolved line D00 §5 draws. A merged value is genuinely two
 *  possible producers, and picking one of them would be a fact about code that
 *  may never run. */
final class MethodFlow {
    private MethodFlow() {}

    /** The per-method dataflow pass the three fact kinds read, or **null** where the
     *  analyser could not walk the body. Shared rather than duplicated, so
     *  {@link CallSiteFacts#callSites}, {@link MethodReturnFacts#methodReturns} and
     *  {@link FieldWriteFacts#fieldWrites} can never disagree about
     *  which value a given instruction popped. */
    static Frame<SourceValue>[] analyze(String callerSymbol, MethodNode method) {
        return analyze(callerSymbol, method, new Analyzer<>(new CopyTransparentSourceInterpreter()));
    }

    static Frame<SourceValue>[] analyze(String callerSymbol, MethodNode method,
                                        Analyzer<SourceValue> analyzer) {
        try {
            return analyzer.analyze(ownerOf(callerSymbol), method);
        } catch (AnalyzerException unanalysable) {
            return null;
        }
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
     *  a value **id** — {@link CallSiteFacts#sourceId} refuses it, which is what keeps the
     *  receiver contract above true. */
    static final class CopyTransparentSourceInterpreter extends SourceInterpreter {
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

    /** The owner's internal name, which is what {@code Analyzer.analyze} wants,
     *  read back out of the caller's symbol: the method symbol already carries
     *  it (D00 §1's {@code com/x/Y#member(sig_…).}), and a second parameter
     *  saying the same thing is a second place for it to disagree. */
    private static String ownerOf(String callerSymbol) {
        String descriptorPath = callerSymbol.substring(callerSymbol.lastIndexOf(' ') + 1);
        int member = descriptorPath.indexOf('#');
        return member < 0 ? descriptorPath : descriptorPath.substring(0, member);
    }
}
