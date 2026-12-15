package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.HashSet;
import java.util.List;
import java.util.Set;
import org.objectweb.asm.Opcodes;
import org.objectweb.asm.tree.AbstractInsnNode;
import org.objectweb.asm.tree.analysis.Analyzer;
import org.objectweb.asm.tree.analysis.Frame;
import org.objectweb.asm.tree.analysis.SourceInterpreter;
import org.objectweb.asm.tree.analysis.SourceValue;

/** The analyser, recording the method's control-flow graph as it walks it: every
 *  normal edge and every exception-handler edge ASM's own {@code Analyzer} follows,
 *  once each (it re-visits an instruction whenever a frame merged into it changes).
 *  JSR/RET subroutines, still found in old library jars, are followed as ASM follows
 *  them.
 *
 *  <p>Recording what the analyser follows, rather than re-deriving the graph from the
 *  instruction list, means the two can never disagree about which instructions are
 *  reachable: a site with a frame is exactly a site with a node. */
final class FlowGraph extends Analyzer<SourceValue> {
    private final Set<Long> seen = new HashSet<>();
    private final List<int[]> normal = new ArrayList<>();
    private final List<int[]> exceptional = new ArrayList<>();

    FlowGraph(SourceInterpreter interpreter) {
        super(interpreter);
    }

    @Override
    protected void newControlFlowEdge(int insnIndex, int successorIndex) {
        if (seen.add(((long) insnIndex << 32) | successorIndex)) {
            normal.add(new int[] {insnIndex, successorIndex});
        }
    }

    @Override
    protected boolean newControlFlowExceptionEdge(int insnIndex, int successorIndex) {
        // Negated so the two kinds of edge between one pair of instructions keep their
        // own entries: `~` maps every index, 0 included, to a negative.
        if (seen.add(((long) ~insnIndex << 32) | successorIndex)) {
            exceptional.add(new int[] {insnIndex, successorIndex});
        }
        return true;
    }

    /** Each instruction's dominators over the recorded graph (spec
     *  2026-11-02-per-path-truth rule 9), by Cooper, Harvey and Kennedy's iterative
     *  algorithm ("A Simple, Fast Dominance Algorithm", 2001): near-linear on the
     *  reducible graphs compilers emit, and it runs on every method of every jar named
     *  in {@code extract_libraries}.
     *
     *  <p>**Two nodes per instruction: before it runs and after it completed.** An
     *  exception handler can be entered while an instruction in its range is running —
     *  a call that throws has not completed — so a handler edge leaves the BEFORE node,
     *  and a normal edge the AFTER node. A call dominates a later point only where it
     *  COMPLETED on every path there: {@code try { a(); } catch (E e) { b(); }} does not
     *  put {@code a} before {@code b}, since {@code b} runs exactly when {@code a} did
     *  not finish. Node 0 is the method's entry, before instruction 0. */
    Dominance dominance(AbstractInsnNode[] insns, Frame<SourceValue>[] frames) {
        int n = insns.length;
        // Node 2n + 1 is the method's normal EXIT, after every reached `*RETURN`: the
        // root of the reverse graph the post-dominators are read from.
        int exit = 2 * n + 1;
        int nodes = exit + 1;
        List<List<Integer>> successors = new ArrayList<>(nodes);
        List<List<Integer>> predecessors = new ArrayList<>(nodes);
        for (int node = 0; node < nodes; node++) {
            successors.add(new ArrayList<>(2));
            predecessors.add(new ArrayList<>(2));
        }
        if (n > 0) edge(successors, predecessors, 0, before(0));
        for (int i = 0; i < n; i++) {
            if (frames[i] != null) edge(successors, predecessors, before(i), after(i));
        }
        for (int[] e : normal) edge(successors, predecessors, after(e[0]), before(e[1]));
        for (int[] e : exceptional) edge(successors, predecessors, before(e[0]), before(e[1]));
        for (int i = 0; i < n; i++) {
            if (frames[i] != null && isReturn(insns[i].getOpcode())) {
                edge(successors, predecessors, after(i), exit);
            }
        }
        boolean[] site = new boolean[n];
        for (int i = 0; i < n; i++) {
            site[i] = frames[i] != null && isSite(insns[i]);
        }

        Tree dominators = Tree.of(0, successors, predecessors, site);

        // What dominates every normal return: the chain above their common dominator.
        // No reachable return, nothing does.
        boolean[] onEveryExit = new boolean[nodes];
        int common = -1;
        for (int i = 0; i < n; i++) {
            if (frames[i] == null || !isReturn(insns[i].getOpcode())) continue;
            common = common == -1 ? before(i) : dominators.intersect(before(i), common);
        }
        if (common != -1) {
            for (int node = common; ; node = dominators.idom[node]) {
                onEveryExit[node] = true;
                if (node == 0) break;
            }
        }

        // The same algorithm on the REVERSE graph, rooted at the exit (rule 9, ruled by
        // the user 2026-11-03, "A: add post_dominator"). Only normal returns reach the
        // exit: a path that ends in a throw reaches no normal return, so it constrains
        // nothing, and a call from which EVERY path ends in a throw has no
        // post-dominator at all. That is the reading that never proves too much: a call
        // `c` with post-dominator `u` is one from which a normal return is reachable,
        // and every such path passes `u`, so a run with `c` reaches `u`.
        Tree postDominators = Tree.of(exit, predecessors, successors, site);

        // Which nodes reach a normal return on EVERY path (rule 9, ruled by the user
        // 2026-11-03, option A: `reaches_return`). A node is not one where it cannot reach
        // the exit at all (every path from it throws or loops forever), or where any
        // successor is not one — propagated backwards from those, once per node. A reached
        // `ATHROW`'s AFTER node leads nowhere, so the throw fails even where a handler
        // covers it: which exceptions a handler catches is a matter of types this pass does
        // not compare, so a covered throw is still read as one that may leave the method.
        boolean[] fails = new boolean[nodes];
        List<Integer> pending = new ArrayList<>();
        for (int node = 0; node < nodes; node++) {
            if (node != exit && postDominators.order[node] == -1) {
                fails[node] = true;
                pending.add(node);
            }
        }
        while (!pending.isEmpty()) {
            int node = pending.remove(pending.size() - 1);
            for (int predecessor : predecessors.get(node)) {
                if (!fails[predecessor]) {
                    fails[predecessor] = true;
                    pending.add(predecessor);
                }
            }
        }
        return new Dominance(insns, dominators.nearest, onEveryExit, postDominators.nearest,
                             fails, loopGroups(insns, frames));
    }

    /** Each reached site's {@code loop_group} (rule 9, ruled by the user 2026-11-03, option
     *  A for M1): the strongly connected components of the INSTRUCTION graph — every normal
     *  and exception-handler edge the analyser followed — by Tarjan's algorithm, iteratively,
     *  one linear pass. A component is a loop where it holds more than one instruction or an
     *  instruction with an edge to itself; its id is the lowest ordinal of any site in it.
     *  Two sites with one id can each reach the other; a nested loop's instructions lie in
     *  the enclosing loop's component, so they share its id. -1 where a site is in no loop.
     *
     *  <p>One node per instruction, not two: a handler edge leaves an instruction while it
     *  runs, and a cycle through it is still a cycle the instruction is on. */
    private int[] loopGroups(AbstractInsnNode[] insns, Frame<SourceValue>[] frames) {
        int n = insns.length;
        List<List<Integer>> out = new ArrayList<>(n);
        for (int i = 0; i < n; i++) out.add(new ArrayList<>(2));
        boolean[] selfLoop = new boolean[n];
        for (List<int[]> edges : List.of(normal, exceptional)) {
            for (int[] e : edges) {
                out.get(e[0]).add(e[1]);
                if (e[0] == e[1]) selfLoop[e[0]] = true;
            }
        }
        int[] index = new int[n];
        int[] low = new int[n];
        Arrays.fill(index, -1);
        boolean[] onStack = new boolean[n];
        int[] stack = new int[n];
        int top = 0;
        int[] callStack = new int[n];
        int[] next = new int[n];
        int counter = 0;
        int[] component = new int[n];
        Arrays.fill(component, -1);
        int components = 0;
        for (int root = 0; root < n; root++) {
            if (index[root] != -1 || frames[root] == null) continue;
            int depth = 0;
            callStack[depth++] = root;
            index[root] = low[root] = counter++;
            stack[top++] = root;
            onStack[root] = true;
            while (depth > 0) {
                int node = callStack[depth - 1];
                List<Integer> successors = out.get(node);
                if (next[node] < successors.size()) {
                    int successor = successors.get(next[node]++);
                    if (index[successor] == -1) {
                        index[successor] = low[successor] = counter++;
                        stack[top++] = successor;
                        onStack[successor] = true;
                        callStack[depth++] = successor;
                    } else if (onStack[successor]) {
                        low[node] = Math.min(low[node], index[successor]);
                    }
                    continue;
                }
                depth--;
                if (depth > 0) {
                    int parent = callStack[depth - 1];
                    low[parent] = Math.min(low[parent], low[node]);
                }
                if (low[node] == index[node]) {
                    int member;
                    do {
                        member = stack[--top];
                        onStack[member] = false;
                        component[member] = components;
                    } while (member != node);
                    components++;
                }
            }
        }
        int[] size = new int[components];
        for (int i = 0; i < n; i++) {
            if (component[i] >= 0) size[component[i]]++;
        }
        int[] lowest = new int[components];
        Arrays.fill(lowest, -1);
        int ordinal = 0;
        for (int i = 0; i < n; i++) {
            if (!isSite(insns[i])) continue;
            int c = component[i];
            if (frames[i] != null && c >= 0 && lowest[c] == -1) lowest[c] = ordinal;
            ordinal++;
        }
        int[] group = new int[n];
        Arrays.fill(group, -1);
        for (int i = 0; i < n; i++) {
            int c = component[i];
            if (c >= 0 && (size[c] > 1 || selfLoop[i])) group[i] = lowest[c];
        }
        return group;
    }

    /** One dominator tree by Cooper, Harvey and Kennedy over {@code forward} from
     *  {@code root} ({@code backward} is the same graph's edges reversed), and the
     *  nearest site above each node. Read with the edges flipped and the exit as the
     *  root, it is the post-dominator tree. */
    private static final class Tree {
        final int[] idom;
        final int[] order;
        final int[] nearest;

        private Tree(int[] idom, int[] order, int[] nearest) {
            this.idom = idom;
            this.order = order;
            this.nearest = nearest;
        }

        static Tree of(int root, List<List<Integer>> forward, List<List<Integer>> backward,
                       boolean[] site) {
            int nodes = forward.size();
            // Reverse postorder from the root, iteratively: a method can be long enough
            // that a recursive walk would overflow the stack.
            int[] order = new int[nodes];
            Arrays.fill(order, -1);
            int[] reversePostorder = new int[nodes];
            int count = 0;
            boolean[] visited = new boolean[nodes];
            int[] stack = new int[nodes];
            int[] next = new int[nodes];
            int depth = 0;
            stack[depth++] = root;
            visited[root] = true;
            List<Integer> postorder = new ArrayList<>(nodes);
            while (depth > 0) {
                int node = stack[depth - 1];
                List<Integer> out = forward.get(node);
                if (next[node] < out.size()) {
                    int successor = out.get(next[node]++);
                    if (!visited[successor]) {
                        visited[successor] = true;
                        stack[depth++] = successor;
                    }
                } else {
                    depth--;
                    postorder.add(node);
                }
            }
            for (int k = postorder.size() - 1; k >= 0; k--) {
                int node = postorder.get(k);
                order[node] = count;
                reversePostorder[count++] = node;
            }

            int[] idom = new int[nodes];
            Arrays.fill(idom, -1);
            idom[root] = root;
            boolean changed = true;
            while (changed) {
                changed = false;
                for (int k = 1; k < count; k++) {
                    int node = reversePostorder[k];
                    int chosen = -1;
                    for (int predecessor : backward.get(node)) {
                        if (idom[predecessor] == -1) continue;
                        chosen = chosen == -1 ? predecessor
                            : FlowGraph.intersect(predecessor, chosen, idom, order);
                    }
                    if (chosen != -1 && idom[node] != chosen) {
                        idom[node] = chosen;
                        changed = true;
                    }
                }
            }

            // The nearest site above each node — a site's AFTER node, so "above" means
            // the site completed — filled in reverse postorder so a node's immediate
            // dominator is always done first: one pass, however long the chains of
            // non-call instructions between sites are. A node the walk never reached
            // (cannot reach the root) keeps -1.
            int[] nearest = new int[nodes];
            Arrays.fill(nearest, -1);
            for (int k = 1; k < count; k++) {
                int node = reversePostorder[k];
                int above = idom[node];
                // An AFTER node is even and at least 2; the entry (0) and the exit (odd)
                // are no site.
                boolean siteAbove = above >= 2 && above % 2 == 0 && site[(above - 2) / 2];
                nearest[node] = siteAbove ? (above - 2) / 2 : nearest[above];
            }
            return new Tree(idom, order, nearest);
        }

        int intersect(int one, int other) {
            return FlowGraph.intersect(one, other, idom, order);
        }
    }

    private static int before(int insn) {
        return 2 * insn + 1;
    }

    private static int after(int insn) {
        return 2 * insn + 2;
    }

    private static void edge(List<List<Integer>> successors, List<List<Integer>> predecessors,
                             int from, int to) {
        successors.get(from).add(to);
        predecessors.get(to).add(from);
    }

    private static int intersect(int one, int other, int[] idom, int[] order) {
        while (one != other) {
            while (order[one] > order[other]) one = idom[one];
            while (order[other] > order[one]) other = idom[other];
        }
        return one;
    }

    /** Whether an instruction is one {@code CallSiteFacts.callSites} numbers: an invoke or a throw. */
    private static boolean isSite(AbstractInsnNode insn) {
        return insn.getOpcode() == Opcodes.ATHROW || CallTargets.targetOf(insn) != null;
    }

    /** {@code call_site}'s {@code dominator} and {@code on_every_exit} for each reached
     *  instruction (D00 §5, spec 2026-11-02-per-path-truth rule 9).
     *
     *  <p>{@code dominator} is the ordinal of the nearest site that completed on every path
     *  from the entry to this one, null where none did. {@code on_every_exit} is whether this
     *  site completed on every path from the entry to a normal return; a method with no
     *  normal return (it always throws) has none on every exit, since a value an exception
     *  carried out is never used. {@code post_dominator} is the ordinal of the nearest site
     *  that completed on every path from this one's completion to a normal return, null where
     *  none did or no normal return is reachable. All three are written on a throw site too,
     *  which shares the ordinal sequence: a throw completes nothing, so it dominates no other
     *  site and post-dominates none, and it has no post-dominator itself. */
    static final class Dominance {
        private final int[] ordinals;
        private final int[] nearest;
        private final boolean[] onEveryExit;
        private final int[] nearestAfter;
        private final boolean[] fails;
        private final int[] loopGroups;

        private Dominance(AbstractInsnNode[] insns, int[] nearest, boolean[] onEveryExit,
                          int[] nearestAfter, boolean[] fails, int[] loopGroups) {
            // Every invoke and throw takes an ordinal, reached or not (`CallSiteFacts.callSites`).
            this.ordinals = new int[insns.length];
            int ordinal = 0;
            for (int i = 0; i < insns.length; i++) {
                ordinals[i] = isSite(insns[i]) ? ordinal++ : -1;
            }
            this.nearest = nearest;
            this.onEveryExit = onEveryExit;
            this.nearestAfter = nearestAfter;
            this.fails = fails;
            this.loopGroups = loopGroups;
        }

        /** The loop group of the site at {@code insn}, or null where it is in no loop. */
        Integer loopGroup(int insn) {
            return loopGroups[insn] < 0 ? null : loopGroups[insn];
        }

        /** Whether every path from this site's completion ends at a normal return: none in a
         *  throw, none looping forever. False on a throw site, which completes nothing. */
        boolean reachesReturn(int insn) {
            return !fails[FlowGraph.after(insn)];
        }

        /** The nearest site that completes on every path from this one's completion to a
         *  normal return, or null where none does — including where no normal return is
         *  reachable from it at all. */
        Integer postDominator(int insn) {
            int below = nearestAfter[FlowGraph.after(insn)];
            return below < 0 ? null : ordinals[below];
        }

        Integer dominator(int insn) {
            int above = nearest[FlowGraph.before(insn)];
            return above < 0 ? null : ordinals[above];
        }

        boolean onEveryExit(int insn) {
            return onEveryExit[FlowGraph.after(insn)];
        }
    }

    /** The six return opcodes, contiguous in the JVM's own numbering from
     *  {@code IRETURN} to {@code RETURN} — the five typed ones plus the void
     *  one, which is the last of them. */
    static boolean isReturn(int opcode) {
        return opcode >= Opcodes.IRETURN && opcode <= Opcodes.RETURN;
    }
}
