package io.litematica.agent;

import java.io.BufferedReader;
import java.io.BufferedWriter;
import java.io.File;
import java.io.IOException;
import java.io.InputStreamReader;
import java.io.OutputStreamWriter;
import java.lang.instrument.Instrumentation;
import java.lang.reflect.Constructor;
import java.lang.reflect.Field;
import java.lang.reflect.InvocationTargetException;
import java.lang.reflect.Method;
import java.lang.reflect.Modifier;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.Paths;
import java.util.ArrayList;
import java.util.Base64;
import java.util.HashMap;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutionException;
import java.util.concurrent.FutureTask;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.TimeoutException;

/**
 * Pure-JDK in-process bridge. Loaded into the target game JVM via Attach API.
 * Executes commands through the client's own command sender on its main thread.
 * No keyboard, mouse, clipboard, chat screen, or process-memory byte patching.
 */
public final class RestorerAgent {
    private static final Object LOCK = new Object();
    private static volatile BridgeInstance current;

    private RestorerAgent() {
    }

    public static void premain(String args, Instrumentation inst) {
        if ("studio".equals(args) || "mobile".equals(args)) {
            Thread thread = new Thread(() -> startupBridge(inst, "mobile".equals(args)), "restorer-startup");
            thread.setDaemon(true);
            thread.start();
            return;
        }
        start(args, inst);
    }

    // Optional launcher mode. Never load game classes during premain.
    private static void startupBridge(Instrumentation inst, boolean onPhone) {
        Profile profile = new Profile("net.minecraft.client.Minecraft", "getInstance",
                "getConnection", "net.minecraft.client.multiplayer.ClientPacketListener",
                "sendCommand", "execute", "official-named", "level", "getBlockState",
                "hasChunk", "net.minecraft.core.BlockPos");
        try {
            for (int i=0; i<600; i++) {
                Thread.sleep(500);
                if (java.util.Arrays.stream(inst.getAllLoadedClasses())
                        .noneMatch(c -> profile.mc.equals(c.getName()))) continue;
                synchronized (LOCK) {
                    if (current != null) return;
                    if (onPhone) {
                        MobileSession session = new MobileSession();
                        BridgeInstance bridge = resolveAndCreate(session.port, session.key, List.of(profile), inst);
                        bridge.mobile = session;
                        current = bridge;
                        bridge.start();
                        return;
                    }
                    String token = java.util.UUID.randomUUID().toString() + java.util.UUID.randomUUID();
                    Path dir = Paths.get(System.getProperty("user.home"), ".lr-studio", "local-agent");
                    Files.createDirectories(dir);
                    Path dest = dir.resolve(ProcessHandle.current().pid() + ".txt");
                    BridgeInstance bridge = resolveAndCreate(0, token, List.of(profile), inst);
                    try {
                        Path tmp = Files.createTempFile(dir, "bridge-", ".tmp");
                        try {
                            Files.writeString(tmp, bridge.serverSocket.getLocalPort() + "\n" + token);
                            Files.move(tmp, dest, java.nio.file.StandardCopyOption.ATOMIC_MOVE,
                                    java.nio.file.StandardCopyOption.REPLACE_EXISTING);
                            dest.toFile().deleteOnExit();
                            current = bridge;
                            bridge.start();
                        } finally {
                            Files.deleteIfExists(tmp);
                        }
                    } catch (Exception e) {
                        bridge.close();
                        throw e;
                    }
                    return;
                }
            }
        } catch (Exception | LinkageError e) {
            System.err.println("[LitematicaRestorer] Startup bridge unavailable: " + e);
        }
    }

    public static void agentmain(String args, Instrumentation inst) {
        start(args, inst);
    }

    static void start(String args, Instrumentation inst) {
        if (args == null || args.trim().isEmpty()) {
            throw new IllegalArgumentException("Agent 缺少配置文件路径参数");
        }
        Path configPath = Paths.get(args.trim());
        Map<String, String> config;
        try {
            config = readConfig(configPath);
        } catch (IOException e) {
            throw new RuntimeException("无法读取 Agent 配置文件: " + e.getMessage(), e);
        } finally {
            try {
                Files.deleteIfExists(configPath);
            } catch (Exception ignored) {
                // Best-effort removal of the short-lived token file.
            }
        }

        try {
            int port = Integer.parseInt(required(config, "port"));
            String token = required(config, "token");
            List<Profile> profiles = parseProfiles(config);
            if (profiles.isEmpty()) {
                throw new IllegalArgumentException("Agent 配置中没有可用映射配置");
            }

            BridgeInstance bridge = resolveAndCreate(port, token, profiles, inst);
            synchronized (LOCK) {
                BridgeInstance previous = current;
                if (previous != null) {
                    previous.close();
                }
                current = bridge;
                bridge.start();
            }
            System.out.println("[LitematicaRestorer] Agent bridge listening on 127.0.0.1:" + port
                    + " profile=" + bridge.profile.label);
        } catch (Throwable t) {
            writeErrorReport(config.get("error_file"), t);
            if (t instanceof RuntimeException) throw (RuntimeException) t;
            if (t instanceof Error) throw (Error) t;
            throw new RuntimeException(t.getMessage(), t);
        }
    }

    private static BridgeInstance resolveAndCreate(int port, String token, List<Profile> profiles,
                                                   Instrumentation inst) {
        Map<String, Class<?>> loadedByName = new HashMap<>();
        Set<ClassLoader> candidateLoaders = new LinkedHashSet<>();
        ClassLoader sysLoader = ClassLoader.getSystemClassLoader();
        if (sysLoader != null) candidateLoaders.add(sysLoader);
        ClassLoader ctxLoader = Thread.currentThread().getContextClassLoader();
        if (ctxLoader != null) candidateLoaders.add(ctxLoader);
        Class<?>[] loaded = inst.getAllLoadedClasses();
        for (Class<?> cls : loaded) {
            if (cls == null) continue;
            loadedByName.putIfAbsent(cls.getName(), cls);
            String name = cls.getName();
            if ((name.startsWith("net.minecraft.") || name.startsWith("net.fabricmc."))
                    && cls.getClassLoader() != null) {
                candidateLoaders.add(cls.getClassLoader());
            }
        }

        List<String> attempted = new ArrayList<>();
        for (Profile profile : profiles) {
            attempted.add(profile.mc + " (" + profile.label + ")");
            Class<?> mc = loadedByName.get(profile.mc);
            if (mc == null) {
                for (ClassLoader loader : candidateLoaders) {
                    try {
                        mc = Class.forName(profile.mc, false, loader);
                        break;
                    } catch (Throwable ignored) {
                        // Try next game classloader.
                    }
                }
            }
            if (mc == null) continue;

            Method getInstance = findStaticFactory(mc, profile.getInstance);
            Method getConnection = findNoArgGetter(mc, profile.getConnection);
            Method execute = findExecutor(mc, profile.execute);
            if (getInstance == null || getConnection == null || execute == null) continue;

            try {
                return new BridgeInstance(port, token, profile, mc, getInstance, getConnection,
                        execute, profile.sendCommand);
            } catch (IOException e) {
                throw new RuntimeException("无法绑定本地 Agent 端口 " + port + ": " + e.getMessage(), e);
            }
        }
        throw new IllegalStateException("游戏主类尚未加载或映射不匹配，请进入游戏主界面后重试。尝试: "
                + String.join(", ", attempted));
    }

    private static Method findStaticFactory(Class<?> mc, String name) {
        for (Method m : mc.getMethods()) {
            if (m.getName().equals(name) && Modifier.isStatic(m.getModifiers())
                    && m.getParameterCount() == 0 && mc.isAssignableFrom(m.getReturnType())) {
                return m;
            }
        }
        return null;
    }

    private static Method findNoArgGetter(Class<?> mc, String name) {
        for (Method m : mc.getMethods()) {
            if (m.getName().equals(name) && !Modifier.isStatic(m.getModifiers())
                    && m.getParameterCount() == 0) {
                return m;
            }
        }
        return null;
    }

    private static Method findExecutor(Class<?> mc, String preferredName) {
        Method[] methods = mc.getMethods();
        for (Method m : methods) {
            if (m.getName().equals(preferredName) && m.getParameterCount() == 1
                    && m.getParameterTypes()[0].isAssignableFrom(Runnable.class)) {
                return m;
            }
        }
        if (!"execute".equals(preferredName)) {
            for (Method m : methods) {
                if (m.getName().equals("execute") && m.getParameterCount() == 1
                        && m.getParameterTypes()[0].isAssignableFrom(Runnable.class)) {
                    return m;
                }
            }
        }
        return null;
    }

    private static Method findSendCommand(Class<?> connClass, String name) {
        for (Method m : connClass.getMethods()) {
            if (m.getName().equals(name) && m.getParameterCount() == 1
                    && m.getParameterTypes()[0] == String.class) {
                return m;
            }
        }
        return null;
    }

    private static void writeErrorReport(String path, Throwable t) {
        if (path == null || path.isEmpty()) return;
        try {
            String msg = t.getMessage() == null ? t.getClass().getSimpleName() : t.getMessage();
            msg = msg.replace("\r", " ").replace("\n", " ");
            Files.writeString(Paths.get(path), msg, StandardCharsets.UTF_8);
        } catch (Throwable ignored) {
        }
    }

    private static Map<String, String> readConfig(Path path) throws IOException {
        Map<String, String> map = new HashMap<>();
        for (String line : Files.readAllLines(path, StandardCharsets.UTF_8)) {
            String trimmed = line.trim();
            if (trimmed.isEmpty() || trimmed.startsWith("#")) continue;
            int eq = trimmed.indexOf('=');
            if (eq > 0) {
                map.put(trimmed.substring(0, eq).trim(), trimmed.substring(eq + 1).trim());
            }
        }
        return map;
    }

    private static String required(Map<String, String> map, String key) {
        String value = map.get(key);
        if (value == null || value.isEmpty()) {
            throw new IllegalArgumentException("Agent 配置缺少键: " + key);
        }
        return value;
    }

    private static List<Profile> parseProfiles(Map<String, String> map) {
        List<Profile> list = new ArrayList<>();
        int count = Integer.parseInt(map.getOrDefault("profile.count", "0"));
        for (int i = 0; i < count; i++) {
            String p = "p" + i + ".";
            list.add(new Profile(
                    required(map, p + "mc"),
                    required(map, p + "getInstance"),
                    required(map, p + "getConnection"),
                    required(map, p + "conn"),
                    required(map, p + "sendCommand"),
                    map.getOrDefault(p + "execute", "execute"),
                    map.getOrDefault(p + "label", "profile-" + i),
                    map.getOrDefault(p + "levelField", ""),
                    map.getOrDefault(p + "getBlockState", ""),
                    map.getOrDefault(p + "hasChunk", ""),
                    map.getOrDefault(p + "blockPos", "")
            ));
        }
        return list;
    }

    private static final class Profile {
        final String mc;
        final String getInstance;
        final String getConnection;
        final String conn;
        final String sendCommand;
        final String execute;
        final String label;
        final String levelField;
        final String getBlockState;
        final String hasChunk;
        final String blockPos;

        Profile(String mc, String getInstance, String getConnection, String conn,
                String sendCommand, String execute, String label, String levelField,
                String getBlockState, String hasChunk, String blockPos) {
            this.mc = mc;
            this.getInstance = getInstance;
            this.getConnection = getConnection;
            this.conn = conn;
            this.sendCommand = sendCommand;
            this.execute = execute;
            this.label = label;
            this.levelField = levelField;
            this.getBlockState = getBlockState;
            this.hasChunk = hasChunk;
            this.blockPos = blockPos;
        }
    }

    private static final class LevelMethods {
        final Method getBlockState;
        final Method hasChunk;

        LevelMethods(Method getBlockState, Method hasChunk) {
            this.getBlockState = getBlockState;
            this.hasChunk = hasChunk;
        }
    }

    static final class BridgeInstance {
        MobileSession mobile;
        private final ServerSocket serverSocket;
        private final int port;
        private final String token;
        private final Profile profile;
        private final Class<?> mcClass;
        private final Method getInstanceMethod;
        private final Method getConnectionMethod;
        private final Method executeMethod;
        private final String sendCommandName;
        private final Map<Class<?>, Method> sendMethods = new ConcurrentHashMap<>();
        private final Field levelFieldObj;
        private final Constructor<?> blockPosCtor;
        private final Class<?> blockPosClass;
        private final Map<Class<?>, LevelMethods> levelMethodCache = new ConcurrentHashMap<>();
        private volatile boolean running = true;
        private volatile Socket currentClient;

        BridgeInstance(int port, String token, Profile profile, Class<?> mcClass,
                       Method getInstanceMethod, Method getConnectionMethod,
                       Method executeMethod, String sendCommandName) throws IOException {
            this.port = port;
            this.token = token;
            this.profile = profile;
            this.mcClass = mcClass;
            this.getInstanceMethod = getInstanceMethod;
            this.getConnectionMethod = getConnectionMethod;
            this.executeMethod = executeMethod;
            this.sendCommandName = sendCommandName;
            this.levelFieldObj = findLevelField(mcClass, profile.levelField);
            Class<?> bpClass = null;
            Constructor<?> ctor = null;
            try {
                if (!profile.blockPos.isEmpty()) {
                    ClassLoader loader = mcClass.getClassLoader() != null
                            ? mcClass.getClassLoader() : ClassLoader.getSystemClassLoader();
                    bpClass = Class.forName(profile.blockPos, false, loader);
                    ctor = bpClass.getConstructor(int.class, int.class, int.class);
                }
            } catch (Throwable ignored) {
                bpClass = null;
                ctor = null;
            }
            this.blockPosClass = bpClass;
            this.blockPosCtor = ctor;
            ServerSocket socket = new ServerSocket();
            socket.setReuseAddress(true);
            try {
                socket.bind(new InetSocketAddress(InetAddress.getByName("127.0.0.1"), port));
            } catch (IOException e) {
                try {
                    socket.close();
                } catch (IOException ignored) {
                }
                throw e;
            }
            this.serverSocket = socket;
        }

        void start() {
            Thread thread = new Thread(this::acceptLoop, "litematica-restorer-agent-" + port);
            thread.setDaemon(true);
            thread.start();
        }

        void close() {
            running = false;
            closeQuietly(currentClient);
            closeQuietly(serverSocket);
        }

        private void acceptLoop() {
            while (running) {
                try {
                    Socket client = serverSocket.accept();
                    currentClient = client;
                    try {
                        client.setTcpNoDelay(true);
                        handleClient(client);
                    } catch (Exception ignored) {
                        // Session ended (disconnect, timeout, or bad request); keep listening.
                    } finally {
                        currentClient = null;
                        closeQuietly(client);
                    }
                } catch (SocketException e) {
                    if (!running) break;
                } catch (IOException ignored) {
                    if (!running) break;
                }
            }
        }

        private void handleClient(Socket client) throws Exception {
            client.setSoTimeout(15000);
            BufferedReader reader = new BufferedReader(new InputStreamReader(
                    client.getInputStream(), StandardCharsets.UTF_8));
            BufferedWriter writer = new BufferedWriter(new OutputStreamWriter(
                    client.getOutputStream(), StandardCharsets.UTF_8));

            String first = readLineCapped(reader);
            if (mobile != null ? !mobile.authenticate(first, reader, writer) : first == null || !first.equals("AUTH\t" + token)) {
                writeLine(writer, "ERR\tAUTH\t令牌无效或会话不匹配");
                return;
            }
            writeLine(writer, "OK\tAUTH");
            client.setSoTimeout(0);

            String line;
            while (running && (line = readLineCapped(reader)) != null) {
                String[] parts = line.split("\t", 3);
                String type = parts[0];
                if (type.equals("PHONE") && mobile != null) {
                    mobile.handle(parts,writer);
                } else if (type.equals("QUIT")) {
                    writeLine(writer, "OK\tQUIT");
                    return;
                } else if (type.equals("QUERY") && parts.length == 3) {
                    String qid = cleanField(parts[1]);
                    int count = Integer.parseInt(parts[2].trim());
                    if (count < 1 || count > 1000) {
                        writeLine(writer, "ERR\t" + qid + "\t批次数量必须在 1~1000 之间");
                        continue;
                    }
                    List<int[]> coords = new ArrayList<>(count);
                    for (int i = 0; i < count; i++) {
                        String cl = readLineCapped(reader);
                        if (cl == null) {
                            throw new IOException("查询坐标行提前结束");
                        }
                        String[] xyz = cl.trim().split("\\s+");
                        if (xyz.length != 3) {
                            throw new IOException("查询坐标行格式无效");
                        }
                        coords.add(new int[]{
                                Integer.parseInt(xyz[0]),
                                Integer.parseInt(xyz[1]),
                                Integer.parseInt(xyz[2])
                        });
                    }
                    try {
                        String payload = onGameThread(() -> queryOnGameThread(coords), 45, TimeUnit.SECONDS);
                        writer.write("QOK\t" + qid + "\t" + coords.size() + "\n");
                        writer.write(payload);
                        writer.flush();
                    } catch (Exception e) {
                        writeLine(writer, "ERR\t" + qid + "\t" + cleanError(e));
                    }
                } else if (type.equals("CAPTURE")) {
                    try {
                        onGameThread(() -> {
                            try {
                                Method getVersion = Class.forName("net.minecraft.SharedConstants").getMethod("getCurrentVersion");
                                String version = (String)getVersion.getReturnType().getMethod("id").invoke(getVersion.invoke(null));
                                if (!version.matches("26[.][1-9][0-9]*([.][0-9]+)?"))
                                    throw new IOException("不支持的游戏版本 " + version);
                                int minor = Integer.parseInt(version.split("[.]")[1]);
                                String adapter = minor < 4 ? "studio.early.Capture" : "studio.Capture";
                                return Class.forName(adapter).getMethod("enable").invoke(null);
                            } catch (InvocationTargetException e) {
                                throw unwrap(e);
                            }
                        }, 12, TimeUnit.SECONDS);
                        writeLine(writer, "OK\tCAPTURE");
                    } catch (Exception | LinkageError e) {
                        writeLine(writer, "ERR\tCAPTURE\t请使用原版 26.1+ 和 Java 25，进入世界后重试。" + cleanError(e));
                    }
                } else if (type.equals("PING")) {
                    try {
                        String status = onGameThread(this::statusOnGameThread, 10, TimeUnit.SECONDS);
                        writeLine(writer, status);
                    } catch (Exception e) {
                        writeLine(writer, "ERR\tPING\t" + cleanError(e));
                    }
                } else if (type.equals("EXEC") && parts.length == 3) {
                    String id = cleanField(parts[1]);
                    String command = parts[2].trim();
                    String validationError = validateCommand(command);
                    if (validationError != null) {
                        writeLine(writer, "ERR\t" + id + "\t" + validationError);
                        continue;
                    }
                    final String normalized = command.startsWith("/") ? command.substring(1) : command;
                    try {
                        String result = onGameThread(() -> executeOnGameThread(normalized), 20, TimeUnit.SECONDS);
                        writeLine(writer, "OK\t" + id + "\t" + cleanField(result));
                    } catch (Exception e) {
                        writeLine(writer, "ERR\t" + id + "\t" + cleanError(e));
                    }
                } else {
                    writeLine(writer, "ERR\tUNKNOWN\t无法识别的请求");
                }
            }
        }

        private <T> T onGameThread(java.util.concurrent.Callable<T> callable, long timeout, TimeUnit unit)
                throws Exception {
            Object mc = getInstanceMethod.invoke(null);
            if (mc == null) throw new IllegalStateException("Minecraft 实例尚未初始化");
            FutureTask<T> future = new FutureTask<>(callable);
            try {
                executeMethod.invoke(mc, future);
            } catch (InvocationTargetException e) {
                throw unwrap(e);
            }
            try {
                return future.get(timeout, unit);
            } catch (TimeoutException e) {
                throw new IllegalStateException("游戏主线程未响应（游戏是否处于暂停、卡死或退出状态？）");
            } catch (ExecutionException e) {
                Throwable cause = e.getCause();
                if (cause instanceof Exception) throw (Exception) cause;
                if (cause instanceof Error) throw (Error) cause;
                throw new RuntimeException(cause);
            }
        }

        private String statusOnGameThread() throws Exception {
            Object mc = getInstanceMethod.invoke(null);
            Object conn = mc == null ? null : getConnectionMethod.invoke(mc);
            return "PONG\t" + (conn != null ? "1" : "0") + "\t" + cleanField(mcClass.getName())
                    + "\t" + cleanField(profile.label);
        }

        private String executeOnGameThread(String command) throws Exception {
            Object mc = getInstanceMethod.invoke(null);
            Object conn = mc == null ? null : getConnectionMethod.invoke(mc);
            if (conn == null) {
                throw new IllegalStateException("尚未进入世界或服务器（当前连接为空）");
            }
            Method sender = sendMethods.computeIfAbsent(conn.getClass(),
                    cls -> findSendCommand(cls, sendCommandName));
            if (sender == null) {
                throw new NoSuchMethodException("找不到指令发送方法 " + sendCommandName + "(String)");
            }
            try {
                sender.invoke(conn, command);
            } catch (InvocationTargetException e) {
                Throwable cause = e.getTargetException();
                if (cause == null) throw new RuntimeException("指令调用异常");
                String msg = cause.getMessage();
                throw new RuntimeException(msg == null || msg.isEmpty() ? cause.getClass().getSimpleName() : msg);
            }
            return "已调用游戏内指令接口";
        }

        private static Field findLevelField(Class<?> mc, String name) {
            if (name == null || name.isEmpty()) return null;
            try {
                return mc.getField(name);
            } catch (Throwable ignored) {
            }
            for (Field f : mc.getFields()) {
                if (f.getName().equals(name)) return f;
            }
            return null;
        }

        private LevelMethods resolveLevelMethods(Class<?> levelClass) {
            Method getBs = null;
            String[] bsNames = {profile.getBlockState, "getBlockState"};
            for (String candidateName : bsNames) {
                if (candidateName == null || candidateName.isEmpty()) continue;
                for (Method m : levelClass.getMethods()) {
                    if (!m.getName().equals(candidateName) || m.getParameterCount() != 1) continue;
                    Class<?> param = m.getParameterTypes()[0];
                    if (blockPosClass == null || param.isAssignableFrom(blockPosClass)) {
                        getBs = m;
                        break;
                    }
                }
                if (getBs != null) break;
            }
            Method hasChunk = null;
            String[] hcNames = {profile.hasChunk, "hasChunk"};
            for (String candidateName : hcNames) {
                if (candidateName == null || candidateName.isEmpty()) continue;
                for (Method m : levelClass.getMethods()) {
                    if (m.getName().equals(candidateName) && m.getParameterCount() == 2
                            && m.getParameterTypes()[0] == int.class
                            && m.getParameterTypes()[1] == int.class) {
                        hasChunk = m;
                        break;
                    }
                }
                if (hasChunk != null) break;
            }
            return new LevelMethods(getBs, hasChunk);
        }

        private String queryOnGameThread(List<int[]> coords) throws Exception {
            StringBuilder sb = new StringBuilder(coords.size() * 48);
            Object mc = getInstanceMethod.invoke(null);
            Object level = (levelFieldObj != null && mc != null) ? levelFieldObj.get(mc) : null;
            LevelMethods lm = level == null ? null : levelMethodCache.computeIfAbsent(
                    level.getClass(), this::resolveLevelMethods);
            for (int[] p : coords) {
                String token = "?";
                if (level != null && lm != null && lm.getBlockState != null && blockPosCtor != null) {
                    try {
                        if (lm.hasChunk != null && Boolean.FALSE.equals(
                                lm.hasChunk.invoke(level, p[0] >> 4, p[2] >> 4))) {
                            token = "?";
                        } else {
                            Object pos = blockPosCtor.newInstance(p[0], p[1], p[2]);
                            Object state = lm.getBlockState.invoke(level, pos);
                            if (state != null) {
                                byte[] bytes = state.toString().getBytes(StandardCharsets.UTF_8);
                                token = Base64.getEncoder().encodeToString(bytes);
                            }
                        }
                    } catch (Throwable ignored) {
                        token = "?";
                    }
                }
                sb.append(p[0]).append(' ').append(p[1]).append(' ').append(p[2]).append(' ').append(token).append('\n');
            }
            return sb.toString();
        }

        private static String validateCommand(String command) {
            if (command.isEmpty()) return "指令不能为空";
            if (command.indexOf('\r') >= 0 || command.indexOf('\n') >= 0) return "指令不能包含换行";
            String stripped = command.startsWith("/") ? command.substring(1) : command;
            if (stripped.length() > 256) {
                return "指令长度 " + stripped.length() + " 超过 256 字符限制";
            }
            return null;
        }

        static String readLineCapped(BufferedReader reader) throws IOException {
            StringBuilder sb = new StringBuilder();
            int ch;
            while ((ch = reader.read()) != -1) {
                if (ch == '\n') break;
                if (ch != '\r') sb.append((char) ch);
                if (sb.length() > 16384) throw new IOException("请求行超过长度限制");
            }
            return ch == -1 && sb.length() == 0 ? null : sb.toString();
        }

        private static void writeLine(BufferedWriter writer, String line) throws IOException {
            writer.write(line.replace("\r", " ").replace("\n", " "));
            writer.write("\r\n");
            writer.flush();
        }

        private static String cleanField(String text) {
            return text == null ? "" : text.replace('\t', ' ').replace('\r', ' ').replace('\n', ' ');
        }

        private static String cleanError(Throwable t) {
            Throwable cur = t;
            while (cur instanceof InvocationTargetException && cur.getCause() != null) {
                cur = cur.getCause();
            }
            String msg = cur.getMessage();
            String simple = cur.getClass().getSimpleName();
            return cleanField(msg == null || msg.isEmpty() ? simple : simple + ": " + msg);
        }

        private static Exception unwrap(InvocationTargetException e) {
            Throwable target = e.getTargetException() == null ? e : e.getTargetException();
            if (target instanceof Exception) return (Exception) target;
            if (target instanceof Error) throw (Error) target;
            return new RuntimeException(target);
        }

        private static void closeQuietly(AutoCloseable closeable) {
            if (closeable == null) return;
            try {
                closeable.close();
            } catch (Exception ignored) {
            }
        }
    }
}
