package dev.sextant.extractor;

import java.util.ArrayList;
import java.util.List;

/** Keeps what the class file has stated so far about its class. */
final class ClassFacts {
    String typeSymbol;
    // ASM's internal name for the class's own direct supertype, kept from
    // `visit` because a method visitor sees no class-level context: it is
    // what tells a generated Avro record apart from any other class whose
    // <clinit> parses a schema (DescriptorHarvest).
    String superName;
    // Held from `visit` until `visitEnd`, so the class symbol can carry the
    // enclosing relationship the InnerClasses/EnclosingMethod attributes
    // state (W4). Before this, every nested class reported `enclosing: null`
    // — measured on the fixture: OrderResult$Detail and 4 others.
    String internalName;
    int classAccess;
    String classSignature;
    String nestHost;
    final List<String> nestMembers = new ArrayList<>();
    final java.util.TreeSet<String> unreadAttributes = new java.util.TreeSet<>();
    final List<String> permittedSubclasses = new ArrayList<>();
    String[] classInterfaces;
    String enclosingSymbol;
    // `kotlin-defaultimpls`: the interface this class is the `$DefaultImpls` holder
    // of, by name and `InnerClasses` entry (`KotlinDefaultImpls.holderOf`), or null.
    // Whether its members have the holder's shape is settled per method as they are
    // visited — `defaultImplsMethods` counts them and `defaultImplsShape` is cleared
    // by the first that does not — so the class's own fact, emitted last, can state
    // the whole conjunction.
    String defaultImplsOf;
    int defaultImplsMethods;
    boolean defaultImplsShape = true;
    // R2 (spec §3b): a lambda kotlinc compiled as a class, recognised from its
    // superclass in `visit`. Which of its methods is the BODY is settled per method
    // as they are visited — the typed `invoke` and `invokeSuspend`, each as the
    // bare symbol a `lambda` argument spells — so the class's own fact, emitted
    // last, can name it (`lambda_body`).
    boolean kotlinLambdaClass;
    String lambdaTypedInvoke;
    String lambdaInvokeSuspend;
    // Populated from @Metadata before any field is visited (ASM visits class-level
    // annotations before fields — see `ClassScanner`'s visitAnnotation); empty for every
    // non-Kotlin class, which leaves Java's rule as the only source.
    KotlinNullability.Decoded kotlinNullability = KotlinNullability.NONE;
    /** The output lines that belong to this class's OWN source file, or null when
     *  every line does. Set from `SourceDebugExtension` before any method is
     *  visited — ASM delivers `visitSource` ahead of `visitMethod`. */
    int[][] ownLines;
}
