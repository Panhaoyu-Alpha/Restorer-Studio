package io.litematica.restorer;

import java.io.*;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.file.*;
import java.nio.file.attribute.FileTime;
import java.nio.file.attribute.PosixFilePermission;
import java.nio.file.attribute.PosixFilePermissions;
import java.util.concurrent.atomic.AtomicBoolean;
import java.util.*;

/** Plain JVM fixture. No launcher, shell permissions, or game data required. */
public final class WorldReaderTest {
    private static final String FCL = "Android/data/com.tungsten.fcl/files/.minecraft/";
    private static final String ZL = "Android/data/com.movtery.zalithlauncher.v2/files/.minecraft/";
    private static final int USER = 10;
    private final Path base;
    private int checks;

    private WorldReaderTest(Path root) { base = root; }

    private void check(boolean ok) {
        if (!ok) throw new AssertionError("Check " + (checks + 1));
        checks++;
    }

    interface Action { void run() throws IOException; }

    private void reject(Action action) throws IOException {
        try {
            action.run();
            throw new AssertionError("Unexpected success");
        } catch (IOException expected) {
            check(!String.valueOf(expected.getMessage()).contains(base.toString()));
        }
    }

    private Path world(String path) throws IOException {
        Path dir = Files.createDirectories(base.resolve(path));
        Files.write(dir.resolve("level.dat"), new byte[]{1});
        return dir;
    }

    // A region with a single chunk in sector 2. The Java reader copies the payload as-is.
    private Path chunk(Path dir, int x, int z, boolean external) throws IOException {
        Files.createDirectories(dir);
        ByteBuffer region = ByteBuffer.allocate(3 * 4096);
        region.putInt(4 * ((x & 31) + 32 * (z & 31)), 0x201);
        region.putInt(8192, external ? 1 : 2);
        region.put(8196, (byte) (external ? 0x83 : 3));
        region.put(8197, (byte) 42);
        if (external) Files.write(dir.resolve("c." + x + "." + z + ".mcc"), new byte[]{0, 42});
        return Files.write(dir.resolve("r." + (x >> 5) + "." + (z >> 5) + ".mca"), region.array());
    }

    private DataInputStream request(int app, String id, int ax, int az, int bx, int bz) throws IOException {
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        WorldReader.serveAt(base, USER, app, id, ax, az, bx, bz, 3030, new DataOutputStream(bytes));
        return new DataInputStream(new ByteArrayInputStream(bytes.toByteArray()));
    }

    private Map<String, String> list(int app) throws IOException {
        DataInputStream in = request(app, "", 0, 0, 0, 0);
        check(in.readInt() == 3030);
        int n = in.readInt();
        check(n >= 0 && n <= 256);
        Map<String, String> result = new LinkedHashMap<>();
        for (int i = 0; i < n; i++) {
            String id = in.readUTF();
            check(id.matches("[0-9a-f]{64}"));
            String name = in.readUTF();
            boolean active = in.readBoolean();
            result.put((active ? "busy " : "") + name, id);
        }
        check(in.available() == 0);
        return result;
    }

    private void data(String id, Path source) throws IOException {
        // Reversed corners, x=-1 and x=0 are in adjacent regions. z=-513 crosses two negative boundaries.
        DataInputStream in = request(0, id, 0, -513, -1, -513);
        Set<String> expected = new HashSet<>(Arrays.asList("region/r.-1.-2.mca",
                "region/r.0.-2.mca", "region/c.-1.-33.mcc", "entities/r.0.-2.mca", "entities/c.0.-33.mcc"));
        String name;
        while (!(name = in.readUTF()).isEmpty()) {
            check(expected.remove(name));
            long size = in.readLong();
            check(size == Files.size(source.resolve(name)));
            byte[] copy = new byte[(int) size];
            in.readFully(copy);
            check(Arrays.equals(Files.readAllBytes(source.resolve(name)), copy));
        }
        check(expected.isEmpty() && in.available() == 0);
    }

    private void receive(DataInputStream in, String name, long max, boolean cancel) throws IOException {
        WorldSnapshot.receive(in, base.resolve(name).toFile(), 0, -513, -1, -513,
                max, new AtomicBoolean(cancel));
    }

    private DataInputStream malformed(String name, long length, boolean duplicate) throws IOException {
        ByteArrayOutputStream buffer = new ByteArrayOutputStream();
        DataOutputStream data = new DataOutputStream(buffer);
        for (int i = 0; i < (duplicate ? 2 : 1); i++) {
            data.writeUTF(name);
            data.writeLong(length);
            data.writeByte(11);
        }
        data.writeUTF("");
        return new DataInputStream(new ByteArrayInputStream(buffer.toByteArray()));
    }

    private void receiver(String id, Path original) throws IOException {
        long cap = 1L << 30;
        DataInputStream valid = request(0, id, -1, -513, 0, -513);
        receive(valid, "accepted", cap, false);
        check(valid.available() == 0);
        for (String path : Arrays.asList("region/r.-1.-2.mca", "region/r.0.-2.mca",
                "region/c.-1.-33.mcc", "entities/r.0.-2.mca", "entities/c.0.-33.mcc")) {
            check(Arrays.equals(Files.readAllBytes(original.resolve(path)),
                    Files.readAllBytes(base.resolve("accepted").resolve(path))));
        }
        check(!Files.exists(base.resolve("accepted/region/c.0.-33.mcc")));
        reject(() -> receive(request(0, id, -1, -513, 0, -513), "small", 16384, false));
        reject(() -> receive(request(0, id, -1, -513, 0, -513), "cancel", cap, true));
        String region = "region/r.0.-2.mca";
        reject(() -> receive(malformed(region, 1, true), "dup", cap, false));
        reject(() -> receive(malformed(region, cap + 1, false), "huge", cap, false));
        reject(() -> receive(malformed(region, -1, false), "negative", cap, false));
        reject(() -> receive(malformed(region, 8192, false), "truncated", cap, false));
        for (String invalid : Arrays.asList("../outside.mca", "/region/r.0.-2.mca", "region/../r.0.-2.mca",
                "region/r.1.-2.mca", "entities/r.-2.-2.mca", "region/r.0.-2.mcc",
                "region/c.0.-32.mcc", "level.dat", "assets/r.0.-2.mca")) {
            reject(() -> receive(malformed(invalid, 1, false), "reject-" + checks, cap, false));
        }
        check(!Files.exists(base.resolve("outside.mca")));
    }

    private void testPermissionScope(String id) throws IOException {
        Set<PosixFilePermission> original = Files.getPosixFilePermissions(base);
        try {
            Files.setPosixFilePermissions(base, PosixFilePermissions.fromString("--x------"));
            check(list(0).containsValue(id));
            check(request(0, id, -1, -513, 0, -513).available() > 0);
        } finally {
            Files.setPosixFilePermissions(base, original);
        }
    }

    private void run() throws IOException {
        Path w = world(FCL + "versions/26.4.1 Fabric/saves/示例 世界");
        Path modern = w.resolve("dimensions/minecraft/overworld");
        Path old = world("FCL/.minecraft/saves/旧版");
        Path oldMca = chunk(old.resolve("region"), 0, 0, false);
        chunk(w.resolve("region"), 0, 0, false); // migrated world: modern layout wins
        Path main = chunk(modern.resolve("region"), -1, -33, true);
        chunk(modern.resolve("region"), 0, -33, false);
        chunk(modern.resolve("entities"), 0, -33, true);
        chunk(modern.resolve("region"), 75, 15, true); // must not be exported
        Files.write(modern.resolve("region/c.0.-33.mcc"), new byte[]{8}); // unreferenced
        chunk(w.resolve("dimensions/minecraft/the_nether/region"), 0, 0, false);
        chunk(w.resolve("dimensions/minecraft/the_end/region"), 0, 0, false);
        chunk(old.resolve("DIM-1/region"), 0, 0, false);
        chunk(old.resolve("DIM1/region"), 0, 0, false);
        chunk(world(ZL + "saves/Zalith").resolve("region"), 0, 0, false);
        chunk(world(ZL.replace(".v2/", ".v2.debug/") + "saves/ZDebug").resolve("region"), 0, 0, false);
        chunk(world(FCL.replace(".fcl/", ".fcl.debug/") + "saves/FDebug").resolve("region"), 0, 0, false);
        Files.createDirectories(base.resolve(FCL + "saves/NoLevel/region"));
        Map<String, String> before = list(0);
        check(before.size() == 6 && list(1).size() == 1 && list(2).size() == 4 && list(3).size() == 1);
        check(list(1).keySet().iterator().next().contains("Zalith"));
        check(list(3).keySet().iterator().next().contains("ZDebug"));
        String key = "示例 世界 · 主世界 · 启动器 · 26.4.1 Fabric";
        String id = before.get(key);
        check(id != null);
        Path marker = w.resolve("session.lock");
        try (FileChannel file = FileChannel.open(marker, StandardOpenOption.CREATE, StandardOpenOption.WRITE);
             FileLock held = file.lock()) {
            Map<String, String> live = list(0);
            check(held.isValid() && live.keySet().iterator().next().equals("busy " + key));
            check(id.equals(live.get("busy " + key)));
            data(id, modern);
        }
        check(Files.size(marker) == 0 && id.equals(list(0).get(key)));
        check(!Files.exists(old.resolve("session.lock")));

        receiver(id, modern);
        testPermissionScope(id);
        String oldId = before.get("旧版 · 主世界 · 共享");
        DataInputStream content = request(0, oldId, 0, 0, 15, 15);
        check(content.readUTF().equals("region/r.0.0.mca") && content.readLong() == Files.size(oldMca));
        check(content.skipBytes((int) Files.size(oldMca)) == Files.size(oldMca));
        check(content.readUTF().isEmpty() && !Files.exists(old.resolve("entities")));
        reject(() -> request(0, id, 22, 33, 44, 55));
        reject(() -> request(0, id, Integer.MIN_VALUE, 0, 0, 0));
        reject(() -> request(0, id, 0, 0, 30000001, 0));
        reject(() -> request(0, id, 0, 0, 1024, 1024));
        reject(() -> request(0, "", 0, 0, 2048, 0)); // 129 chunks
        check(request(0, "", 0, 0, 2047, 0).available() > 0); // 128 chunks
        reject(() -> request(-1, "", 0, 0, 0, 0));
        reject(() -> request(1, id, 0, 0, 0, 0));
        reject(() -> request(2, oldId, 0, 0, 0, 0));
        reject(() -> request(0, "../outside", 0, 0, 0, 0));
        reject(() -> WorldReader.serveAt(base, USER + 1, 0, id, -1, -513, 0, -513, 0, null));

        // Mutate the payload between verification and transmission without changing its size or mtime.
        FileTime stamp = Files.getLastModifiedTime(main);
        DataOutputStream mutator = new DataOutputStream(new ByteArrayOutputStream() {
            boolean changed;
            @Override public void write(byte[] bytes, int start, int len) {
                if (changed) return;
                changed = true;
                try (RandomAccessFile file = new RandomAccessFile(main.toFile(), "rw")) {
                    file.seek(8197);
                    file.write(40);
                    Files.setLastModifiedTime(main, stamp);
                } catch (IOException e) { throw new AssertionError(e); }
            }
        });
        reject(() -> WorldReader.serveAt(base, USER, 0, id, -1, -513, 0, -513, 0, mutator));

        Path outside = Files.createDirectories(base.resolve("outside"));
        Path ext = modern.resolve("region/c.-1.-33.mcc");
        Files.delete(ext);
        reject(() -> request(0, id, -1, -513, 0, -513));
        Files.createSymbolicLink(ext, main);
        reject(() -> request(0, id, -1, -513, 0, -513));
        Files.move(main, outside.resolve("other.mca"));
        Files.createSymbolicLink(main, outside.resolve("other.mca"));
        reject(() -> request(0, id, -1, -513, 0, -513));
        Path folder = modern.resolve("region");
        Files.move(folder, outside.resolve("linked"));
        Files.createSymbolicLink(folder, outside.resolve("linked"));
        reject(() -> request(0, id, -1, -513, 0, -513));
        Files.createSymbolicLink(base.resolve(FCL + "saves/linked"), old);
        check(!list(0).toString().contains("linked"));

        try (RandomAccessFile huge = new RandomAccessFile(oldMca.toFile(), "rw")) {
            huge.setLength((1L << 30) + 1); // sparse, must be refused before allocation or transfer
        }
        reject(() -> request(0, oldId, 0, 0, 0, 0));
        Files.write(oldMca, new byte[]{0});
        reject(() -> request(0, oldId, 0, 0, 0, 0));
        // A linked game root is never enumerated, even if its target contains valid saves.
        Path gameRoot = base.resolve(ZL);
        Path alternate = base.resolve("alternate");
        Files.move(gameRoot, alternate);
        Files.createSymbolicLink(gameRoot, alternate);
        check(list(1).isEmpty());
        System.out.println("WorldReader OK (" + checks + " checks)");
    }

    public static void main(String[] args) throws Exception {
        Path temp = Files.createTempDirectory("restorer-world-test-");
        try {
            new WorldReaderTest(temp).run();
        } finally {
            try (java.util.stream.Stream<Path> files = Files.walk(temp)) {
                for (Path path : (Iterable<Path>) files.sorted(Comparator.reverseOrder())::iterator)
                    Files.delete(path);
            }
        }
    }
}
