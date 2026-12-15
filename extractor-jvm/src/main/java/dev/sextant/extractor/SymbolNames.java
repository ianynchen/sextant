package dev.sextant.extractor;

import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;

/** Names the symbols of one scan. */
final class SymbolNames {
    /** D00 §1's "where a field has no meaning, write `.`". */
    private static final String NOT_APPLICABLE = ".";

    private final String packageManager;

    private final String coordinates;

    private final String version;

    /** Coordinates of {@code .} mean the module is unpublished (a Gradle project with no
     *  group, OI-273): no package manager publishes it, so its symbols write {@code .}
     *  for the manager too, never {@code maven}. */
    SymbolNames(String coordinates, String version) {
        this.packageManager = NOT_APPLICABLE.equals(coordinates) ? NOT_APPLICABLE : "maven";
        this.coordinates = coordinates;
        this.version = version;
    }

    /** D00 §1: overloads are disambiguated by **descriptor hash**, never by an
     *  ordinal, because "an ordinal changes when a sibling is added" and a
     *  symbol that moves is a symbol nothing downstream can join on — NFR-3,
     *  and every curation, link and blast radius that depends on it.
     *
     *  <p>Spent on every method, not only on names that are currently shared.
     *  Making its *presence* conditional reintroduces the very instability the
     *  rule forbids one level up: `save().` becomes `save(sig_…).` the day
     *  somebody adds an overload beside it, and the identity of a method
     *  nobody touched has moved. §1's bare `save().` is the common case
     *  written for readability; its stated reasoning is the binding part.
     *
     *  <p>The whole descriptor is hashed, return type included: two methods
     *  differing only in return type are legal bytecode, and a colliding
     *  symbol is the defect this exists to prevent. Prefixed rather than bare
     *  hexadecimal, for the reason the same section gives. */
    static String disambiguatorOf(String descriptor) {
        try {
            StringBuilder hex = new StringBuilder();
            byte[] digest = MessageDigest.getInstance("SHA-256").digest(descriptor.getBytes("UTF-8"));
            for (int i = 0; i < 4; i++) hex.append(String.format("%02x", digest[i]));
            return "sig_" + hex;
        } catch (NoSuchAlgorithmException | java.io.UnsupportedEncodingException impossible) {
            throw new IllegalStateException("SHA-256 or UTF-8 missing from this JVM", impossible);
        }
    }

    String symbolOf(String descriptorPath) {
        return "sextant-jvm " + packageManager + " " + coordinates + " " + version + " "
            + descriptorPath;
    }
}
