package io.litematica.restorer;

import java.io.*;
import java.nio.ByteBuffer;
import java.nio.channels.FileChannel;
import java.nio.channels.FileLock;
import java.nio.channels.OverlappingFileLockException;
import java.nio.channels.SeekableByteChannel;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributeView;
import java.nio.file.attribute.BasicFileAttributes;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.*;
import java.util.concurrent.TimeUnit;

/**
 * Read-only, bounded export of saved Java Edition chunks. The caller supplies
 * coordinates and an opaque selection, never a filesystem path or a command.
 * Used unchanged from both Android's user service and the local root helper.
 */
public final class WorldReader {
    private static final String[] PACKAGES = {"com.tungsten.fcl", "com.movtery.zalithlauncher.v2",
            "com.tungsten.fcl.debug", "com.movtery.zalithlauncher.v2.debug"};
    private static final String[] LEGACY = {"", "/DIM-1", "/DIM1"};
    private static final String[] MODERN = {"/dimensions/minecraft/overworld",
            "/dimensions/minecraft/the_nether", "/dimensions/minecraft/the_end"};
    private static final String[] TITLES = {"主世界", "下界", "末地"};
    private static final long MAX_BYTES = 1L << 30;
    private static final int MAX_LIST = 256, MAX_CHUNKS = 128, LIMIT = 30_000_000;
    private static final Set<OpenOption> READ = Collections.unmodifiableSet(
            new HashSet<OpenOption>(Arrays.asList(StandardOpenOption.READ, LinkOption.NOFOLLOW_LINKS)));

    private WorldReader() {}

    public static void serve(int user, int app, String id, int ax, int az, int bx, int bz,
                             DataOutputStream out) throws IOException {
        validate(user, app, id, ax, az, bx, bz);
        serveAt(Paths.get("/storage/emulated", Integer.toString(user)), user, app, id,
                ax, az, bx, bz, id.isEmpty() ? pid(app) : 0, out);
    }

    private static void validate(int user, int app, String id, int ax, int az, int bx, int bz)
            throws IOException {
        if (user < 0 || user > 21474 || app < 0 || app >= PACKAGES.length ||
                id == null || (!id.isEmpty() && !id.matches("[0-9a-f]{64}")))
            throw new IOException("启动器或世界选择无效，请刷新");
        for (int v : new int[]{ax, az, bx, bz}) {
            if (v < -LIMIT || v > LIMIT) throw new IOException("选区超出世界坐标范围");
        }
        if ((1L + Math.abs((ax >> 4) - (bx >> 4))) * (1L + Math.abs((az >> 4) - (bz >> 4))) > MAX_CHUNKS)
            throw new IOException("选区超过 128 个区块，请缩小范围");
    }

    // The PID is a hint, never proof that the player is in a particular world.
    private static int pid(int app) {
        Process p = null;
        try {
            String name = PACKAGES[app] + ((app & 1) == 1 ? ":game" : "");
            p = new ProcessBuilder("/system/bin/pidof", name).start();
            if (!p.waitFor(2, TimeUnit.SECONDS) || p.exitValue() != 0) return 0;
            try (BufferedReader in = new BufferedReader(new InputStreamReader(
                    p.getInputStream(), StandardCharsets.US_ASCII))) {
                String line = in.readLine();
                if (line != null && line.trim().matches("[1-9][0-9]{0,8}"))
                    return Integer.parseInt(line.trim());
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        } catch (IOException | RuntimeException ignored) {
        } finally {
            if (p != null) p.destroy();
        }
        return 0;
    }

    // Package-private fixture entry. Production always derives the root from the Android user.
    static void serveAt(Path storage, int user, int app, String id, int ax, int az, int bx, int bz,
                        int pid, DataOutputStream out) throws IOException {
        validate(user, app, id, ax, az, bx, bz);
        try {
            Path base = storage.toAbsolutePath().normalize();
            Catalogue catalogue = new Catalogue(user, app);
            catalogue.scan(base.resolve("Android/data/" + PACKAGES[app] + "/files/.minecraft"), "启动器");
            if ((app & 1) == 0) catalogue.scan(base.resolve("FCL/.minecraft"), "共享");
            if (id.isEmpty()) {
                catalogue.write(pid, out);
            } else {
                World w = catalogue.select(id);
                try (SecureDirectoryStream<Path> root = anchor(w.base);
                     SecureDirectoryStream<Path> dim = open(root, w.path)) {
                    new Export(dim).send(Math.min(ax,bx) >> 4, Math.min(az,bz) >> 4,
                            Math.max(ax,bx) >> 4, Math.max(az,bz) >> 4, out);
                }
            }
        } catch (AccessDeniedException | SecurityException e) {
            throw new IOException("无法读取启动器存档，请检查权限或导入世界副本");
        } catch (FileSystemException | DirectoryIteratorException e) {
            throw new IOException("存档文件不可用，请保存游戏后刷新");
        }
    }

    // Some devices allow search through Android/data but deny listing a parent.
    // Check each part without enumerating ancestors; only open the allowed game roots.
    private static Object directoryKey(Path base) throws IOException {
        Path cursor = base.getRoot();
        BasicFileAttributes attrs = null;
        for (Path part : base) {
            cursor = cursor.resolve(part);
            attrs = Files.readAttributes(cursor, BasicFileAttributes.class, LinkOption.NOFOLLOW_LINKS);
            if (!attrs.isDirectory()) throw new NotDirectoryException("");
        }
        if (attrs == null || attrs.fileKey() == null) throw new AccessDeniedException("");
        return attrs.fileKey();
    }

    private static SecureDirectoryStream<Path> anchor(Path base) throws IOException {
        Object before = directoryKey(base);
        DirectoryStream<Path> stream = Files.newDirectoryStream(base);
        try {
            if (!(stream instanceof SecureDirectoryStream))
                throw new IOException("系统不支持安全读取目录，请从文件选择器导入");
            SecureDirectoryStream<Path> dir = (SecureDirectoryStream<Path>) stream;
            Object pinned = dir.getFileAttributeView(BasicFileAttributeView.class).readAttributes().fileKey();
            if (!before.equals(pinned) || !before.equals(directoryKey(base))) throw changed();
            return dir;
        } catch (IOException | RuntimeException error) {
            stream.close();
            throw error;
        }
    }

    // Each open uses a single segment relative to an already-open directory descriptor.
    // Replacing a parent directory with a link cannot redirect a later read.
    private static SecureDirectoryStream<Path> open(SecureDirectoryStream<Path> root, String relative)
            throws IOException {
        Path path = Paths.get(relative);
        if (path.isAbsolute() || relative.isEmpty()) throw new IOException("存档目录无效");
        SecureDirectoryStream<Path> at = root;
        try {
            for (Path segment : path) {
                String name = segment.toString();
                if (name.equals(".") || name.equals("..") || name.indexOf('\\') >= 0)
                    throw new IOException("存档目录名无效");
                SecureDirectoryStream<Path> previous = at;
                at = at.newDirectoryStream(segment, LinkOption.NOFOLLOW_LINKS);
                if (previous != root) previous.close();
            }
            return at;
        } catch (IOException | RuntimeException e) {
            if (at != root) at.close();
            throw e;
        }
    }

    private static BasicFileAttributes stat(SecureDirectoryStream<Path> dir, String name) throws IOException {
        try {
            return dir.getFileAttributeView(Paths.get(name), BasicFileAttributeView.class,
                    LinkOption.NOFOLLOW_LINKS).readAttributes();
        } catch (NoSuchFileException e) {
            return null;
        }
    }

    private static boolean inUse(SecureDirectoryStream<Path> dir) {
        try {
            BasicFileAttributes a = stat(dir, "session.lock");
            if (a == null || !a.isRegularFile()) return false;
            try (SeekableByteChannel ch = dir.newByteChannel(Paths.get("session.lock"), READ)) {
                if (!(ch instanceof FileChannel)) return false;
                try (FileLock lock = ((FileChannel) ch).tryLock(0, Long.MAX_VALUE, true)) {
                    return lock == null;
                }
            }
        } catch (OverlappingFileLockException busy) {
            return true;
        } catch (IOException | UnsupportedOperationException ignored) {
            return false;
        }
    }

    private static MessageDigest digest() {
        try {
            return MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }

    private static final class World {
        final Path base;
        final String path, id, label;
        final long time;
        final boolean active;
        final int dimension;
        World(String key, Path base, String path, String label, boolean active, long time, int dimension) {
            this.base = base;
            this.path = path;
            this.active = active;
            this.time = time;
            this.dimension = dimension;
            this.label = label.replaceAll("[\\p{Cc}\\p{Cf}]", " ");
            byte[] hash = digest().digest((key + base.resolve(path)).getBytes(StandardCharsets.UTF_8));
            StringBuilder hex = new StringBuilder(64);
            for (byte b : hash) hex.append(Integer.toHexString((b & 255) | 256), 1, 3);
            this.id = hex.toString();
        }
    }

    private static final class Catalogue {
        final String key;
        final List<World> found = new ArrayList<>();
        int inspected;
        boolean readable, denied;
        Catalogue(int user, int app) {
            key = user + ":" + app + ":";
        }

        void scan(Path base, String source) throws IOException {
            try (SecureDirectoryStream<Path> root = anchor(base)) {
                saves(root, base, "saves", source);
                try (SecureDirectoryStream<Path> versions = open(root, "versions")) {
                    int n = 0;
                    for (Path entry : versions) {
                        if (++n > 512 || inspected >= 2048) break;
                        String instance = entry.getFileName().toString();
                        saves(root, base, "versions/" + instance + "/saves", source + " · " + instance);
                    }
                }
            } catch (AccessDeniedException e) {
                denied = true;
            } catch (FileSystemException ignored) {
                // The launcher or a non-default profile may not have created this folder.
            }
        }

        void saves(SecureDirectoryStream<Path> root, Path base, String path, String source) {
            try (SecureDirectoryStream<Path> saves = open(root, path)) {
                readable = true;
                for (Path entry : saves) {
                    if (++inspected > 2048) break;
                    String folder = entry.getFileName().toString();
                    try (SecureDirectoryStream<Path> world = open(saves, folder)) {
                        BasicFileAttributes level = stat(world, "level.dat");
                        if (level == null || !level.isRegularFile()) continue;
                        boolean active = inUse(world);
                        for (int i = 0; i < TITLES.length; i++) {
                            String dim = MODERN[i];
                            if (!hasRegions(world, dim)) {
                                dim = LEGACY[i];
                                if (!hasRegions(world, dim)) continue;
                            }
                            found.add(new World(key, base, path + "/" + folder + dim,
                                    folder + " · " + TITLES[i] + " · " + source, active,
                                    level.lastModifiedTime().toMillis(), i));
                        }
                    } catch (IOException ignored) {}
                }
            } catch (AccessDeniedException e) {
                denied = true;
            } catch (IOException ignored) {}
        }

        boolean hasRegions(SecureDirectoryStream<Path> world, String dim) {
            String path = dim.isEmpty() ? "region" : dim.substring(1) + "/region";
            try (SecureDirectoryStream<Path> region = open(world, path)) {
                return true;
            } catch (IOException e) { return false; }
        }

        void write(int pid, DataOutputStream out) throws IOException {
            if (denied && !readable) throw new AccessDeniedException("");
            found.sort((a,b) -> {
                int order = Boolean.compare(b.active, a.active);
                if (order == 0) order = Long.compare(b.time, a.time);
                if (order == 0) order = Integer.compare(a.dimension, b.dimension);
                return order != 0 ? order : a.label.compareTo(b.label);
            });
            int count = Math.min(found.size(), MAX_LIST);
            out.writeInt(pid);
            out.writeInt(count);
            for (World w : found.subList(0, count)) {
                out.writeUTF(w.id);
                out.writeUTF(w.label);
                out.writeBoolean(w.active);
            }
        }

        World select(String id) throws IOException {
            for (World w : found) if (w.id.equals(id)) return w;
            throw new IOException("未找到已选世界，请刷新列表");
        }
    }

    private static IOException changed() {
        return new IOException("游戏正在保存，未完成采集，请稍后重试");
    }

    private static final class Part {
        final String name;
        final BasicFileAttributes first;
        byte[] hash;
        Part(String name, BasicFileAttributes first) {
            this.name = name;
            this.first = first;
        }
        void verify(SecureDirectoryStream<Path> dir) throws IOException {
            BasicFileAttributes a = stat(dir, name);
            if (first == null && a == null) return;
            if (a == null || first == null || !a.isRegularFile() || a.size() != first.size()
                    || !a.lastModifiedTime().equals(first.lastModifiedTime())
                    || !Objects.equals(a.fileKey(), first.fileKey())) throw changed();
        }
    }

    private static final class Export {
        final SecureDirectoryStream<Path> dim;
        final byte[] buffer = new byte[65536];
        long total;

        Export(SecureDirectoryStream<Path> dim) { this.dim = dim; }

        void send(int x0, int z0, int x1, int z1, DataOutputStream out) throws IOException {
            try (SecureDirectoryStream<Path> region = open(dim, "region");
                 SecureDirectoryStream<Path> entities = optionalEntities()) {
                List<Part> blocks = plan(region, false, x0, z0, x1, z1);
                List<Part> mobs = entities == null ? Collections.emptyList() :
                        plan(entities, true, x0, z0, x1, z1);
                // Reject an inconsistent snapshot even if a save kept the same length and timestamp.
                for (Part p : blocks) transfer(region, p, "region/", null);
                for (Part p : mobs) transfer(entities, p, "entities/", null);
                for (Part p : blocks) transfer(region, p, "region/", out);
                for (Part p : mobs) transfer(entities, p, "entities/", out);
                for (Part p : blocks) p.verify(region);
                for (Part p : mobs) p.verify(entities);
                if (entities == null && stat(dim, "entities") != null) throw changed();
                out.writeUTF("");
            }
        }

        SecureDirectoryStream<Path> optionalEntities() throws IOException {
            return stat(dim, "entities") == null ? null : open(dim, "entities");
        }

        Part add(List<Part> list, SecureDirectoryStream<Path> dir, String name, boolean optional)
                throws IOException {
            BasicFileAttributes a = stat(dir, name);
            if (a == null && !optional) throw new IOException("缺少选区文件 " + name + "，请先在游戏中加载并保存");
            if (a != null) {
                if (!a.isRegularFile() || a.size() <= 0) throw new IOException("存档文件类型或大小无效");
                if (a.size() > MAX_BYTES - total) throw new IOException("选区文件超过 1 GiB，请缩小范围");
                total += a.size();
            }
            Part p = new Part(name, a);
            list.add(p);
            return p;
        }

        List<Part> plan(SecureDirectoryStream<Path> dir, boolean optional,
                        int x0, int z0, int x1, int z1) throws IOException {
            List<Part> list = new ArrayList<>();
            ByteBuffer table = ByteBuffer.allocate(4096), header = ByteBuffer.allocate(5);
            for (int rx = x0 >> 5; rx <= x1 >> 5; rx++) {
                for (int rz = z0 >> 5; rz <= z1 >> 5; rz++) {
                    Part p = add(list, dir, "r." + rx + "." + rz + ".mca", optional);
                    if (p.first == null) continue;
                    try (SeekableByteChannel ch = dir.newByteChannel(Paths.get(p.name), READ)) {
                        if (ch.size() < 8192) throw new IOException("区域文件头不完整");
                        read(ch, table, 0);
                        for (int x = Math.max(x0, rx * 32); x <= Math.min(x1, rx * 32 + 31); x++) {
                            for (int z = Math.max(z0, rz * 32); z <= Math.min(z1, rz * 32 + 31); z++) {
                                int loc = table.getInt(4 * ((x & 31) + 32 * (z & 31)));
                                if (loc == 0 && optional) continue;
                                long offset = (loc >>> 8) * 4096L;
                                int sectors = loc & 255;
                                if (loc == 0) throw new IOException("区块 " + x + "," + z + " 尚未生成，请先加载并保存");
                                if (offset < 8192 || sectors == 0 || offset + 5 > ch.size())
                                    throw new IOException("区域文件中的区块位置无效");
                                read(ch, header, offset);
                                int length = header.getInt(0);
                                if (length < 1 || length > sectors * 4096 - 4 || offset + 4 + length > ch.size())
                                    throw new IOException("区块数据长度无效");
                                if ((header.get(4) & 128) != 0) {
                                    Part ext = add(list, dir, "c." + x + "." + z + ".mcc", false);
                                    if (ext.first.size() > (64L << 20)) throw new IOException("外置区块超过 64 MiB");
                                }
                            }
                        }
                    }
                    p.verify(dir);
                }
            }
            return list;
        }

        void read(SeekableByteChannel ch, ByteBuffer b, long offset) throws IOException {
            ch.position(offset);
            b.clear();
            while (b.hasRemaining()) if (ch.read(b) <= 0) throw changed();
        }

        void transfer(SecureDirectoryStream<Path> dir, Part p, String prefix, DataOutputStream out)
                throws IOException {
            if (p.first == null) return;
            p.verify(dir);
            MessageDigest md = digest();
            try (SeekableByteChannel ch = dir.newByteChannel(Paths.get(p.name), READ)) {
                long left = p.first.size();
                if (ch.size() != left) throw changed();
                if (out != null) {
                    out.writeUTF(prefix + p.name);
                    out.writeLong(left);
                }
                while (left > 0) {
                    int n = ch.read(ByteBuffer.wrap(buffer, 0, (int) Math.min(left, buffer.length)));
                    if (n <= 0) throw changed();
                    md.update(buffer, 0, n);
                    if (out != null) out.write(buffer, 0, n);
                    left -= n;
                }
                if (ch.size() != p.first.size()) throw changed();
            }
            byte[] hash = md.digest();
            if (out == null) p.hash = hash;
            else if (!MessageDigest.isEqual(hash, p.hash)) throw changed();
            p.verify(dir);
        }
    }
}
