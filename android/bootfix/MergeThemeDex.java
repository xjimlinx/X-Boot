/* SPDX-License-Identifier: Apache-2.0 */
import java.io.File;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.Comparator;
import java.util.List;
import java.util.TreeSet;
import org.jf.dexlib2.DexFileFactory;
import org.jf.dexlib2.Opcodes;
import org.jf.dexlib2.iface.ClassDef;
import org.jf.dexlib2.iface.DexFile;
import org.jf.dexlib2.iface.MultiDexContainer;
import org.jf.dexlib2.writer.pool.DexPool;
import org.jf.dexlib2.writer.io.FileDataStore;

/** Replace only the observer and its private generated classes in existing DEX files. */
public final class MergeThemeDex {
    private static final String PREFIX = "Lcom/android/server/theming/ThemeInitializationObserver";
    private static final String MAIN = PREFIX + ";";
    private static final Opcodes OPS = Opcodes.forDexVersion(39);
    private static boolean patched(ClassDef c) {
        String t = c.getType();
        return t.equals(MAIN) || t.startsWith(PREFIX + "$");
    }
    private static List<ClassDef> classes(DexFile dex, boolean excludePatch) {
        List<ClassDef> list = new ArrayList<>();
        for (ClassDef c : dex.getClasses()) if (!excludePatch || !patched(c)) list.add(c);
        list.sort(Comparator.comparing(ClassDef::getType));
        return list;
    }
    private static void write(List<ClassDef> classes, Path path) throws Exception {
        DexPool pool = new DexPool(OPS);
        classes.sort(Comparator.comparing(ClassDef::getType));
        for (ClassDef c : classes) pool.internClass(c);
        if (pool.hasOverflowed()) throw new IllegalStateException("DEX reference limit: " + path);
        FileDataStore store = new FileDataStore(path.toFile());
        try { pool.writeTo(store); } finally { store.close(); }
    }
    public static void main(String[] args) throws Exception {
        if (args.length != 3) throw new IllegalArgumentException("original.jar patch.zip outputdir");
        Path out = Path.of(args[2]);
        Files.createDirectories(out);
        var original = DexFileFactory.loadDexContainer(new File(args[0]), OPS);
        var patch = DexFileFactory.loadDexContainer(new File(args[1]), OPS);
        List<ClassDef> replacements = new ArrayList<>();
        for (String name : patch.getDexEntryNames()) {
            for (ClassDef c : patch.getEntry(name).getDexFile().getClasses()) {
                if (!patched(c)) throw new IllegalArgumentException("Unexpected replacement: " + c.getType());
                replacements.add(c);
            }
        }
        if (replacements.stream().noneMatch(c -> c.getType().equals(MAIN)))
            throw new IllegalStateException("Missing replacement observer");
        String mainDex = null;
        TreeSet<String> oldTypes = new TreeSet<>(), newTypes = new TreeSet<>();
        for (String name : original.getDexEntryNames()) {
            for (ClassDef c : original.getEntry(name).getDexFile().getClasses()) {
                if (!oldTypes.add(c.getType())) throw new IllegalStateException("Duplicate original class");
                if (c.getType().equals(MAIN)) mainDex = name;
            }
        }
        if (mainDex == null) throw new IllegalStateException("Original observer missing");
        int unchanged = 0;
        for (String name : original.getDexEntryNames()) {
            DexFile before = original.getEntry(name).getDexFile();
            List<ClassDef> baseline = classes(before, true);
            List<ClassDef> merged = new ArrayList<>(baseline);
            if (name.equals(mainDex)) merged.addAll(replacements);
            Path output = out.resolve(name);
            write(merged, output);
            DexFile readback = DexFileFactory.loadDexFile(output.toFile(), OPS);
            // Canonical serialization proves every untouched class, instruction, debug
            // item and annotation survives reindexing; object equals compares only types.
            Path a = out.resolve(name + ".baseline"), b = out.resolve(name + ".readback");
            write(baseline, a);
            write(classes(readback, true), b);
            if (Files.mismatch(a, b) != -1)
                throw new IllegalStateException("Unrelated DEX behavior changed: " + name);
            unchanged += baseline.size();
            Files.delete(a); Files.delete(b);
            for (ClassDef c : readback.getClasses()) {
                if (!newTypes.add(c.getType())) throw new IllegalStateException("Duplicate result class");
            }
            System.out.println(name + ": " + baseline.size() + " unrelated classes identical");
        }
        TreeSet<String> expected = new TreeSet<>(oldTypes);
        expected.removeIf(t -> t.equals(MAIN) || t.startsWith(PREFIX + "$"));
        for (ClassDef c : replacements) expected.add(c.getType());
        if (!expected.equals(newTypes)) throw new IllegalStateException("Global class inventory changed");
        System.out.println("original_classes=" + oldTypes.size());
        System.out.println("result_classes=" + newTypes.size());
        System.out.println("unrelated_classes_identical=" + unchanged);
        System.out.println("replacement_classes=" + replacements.size());
        for (ClassDef c : replacements) System.out.println("replacement=" + c.getType());
    }
}
