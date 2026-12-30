"""Optional MCC 519 companion. Only the upstream program handles Microsoft login."""

import base64, hashlib, hmac, os, re, secrets, socket, subprocess, sys, tempfile, threading, time, urllib.request
from pathlib import Path
from .world_copy import VERSIONS, layout
from .player_wire import Buffer, component
from .contents import unsafe, units

def prefix(dim):
    return "/execute if dimension minecraft:" + dim + " run "


def check(plan, version, dim):
    if VERSIONS[version][1] not in (775, 776):
        raise ValueError(
            "MCC 519 只支持 26.1、26.1.1、26.1.2 和 26.2，请核对真实服务端版本"
        )
    for cmd in plan.commands:
        if unsafe(cmd) or units(prefix(dim) + cmd) > 256:
            raise ValueError("附加维度检查后指令超过 256 字符，请改用存档或 RCON")


# No schematic data or user input is interpolated into C# source.
SCRIPT = r"""//MCCScript 1.0
//using System.Net.Sockets;
MCC.LoadBot(new RestorerBuild());
//MCCScript Extensions
public class RestorerBuild : ChatBot
{
    readonly TcpClient client = new TcpClient();
    volatile bool waiting, closed;
    string reply;
    readonly AutoResetEvent signal = new AutoResetEvent(false);
    public override void Initialize() {
        SetNetworkPacketEventEnabled(true);
        new Thread(Run) { IsBackground = true }.Start();
    }
    public override void OnUnload() { Stop(); SetNetworkPacketEventEnabled(false); }
    public override bool OnDisconnect(DisconnectReason reason, string message) { Stop(); return false; }
    void Stop() { closed = true; signal.Set(); client.Close(); }
    // For protocol 775 and 776, 121 is the clientbound system message.
    public override void OnNetworkPacket(int packetID, List<byte> data, bool isLogin, bool isInbound) {
        if (!waiting || !isInbound || isLogin || packetID != 121 || data.Count < 2 || data.Count > 32768 || data[data.Count-1]!=0) return;
        var packet = data.ToArray();
        if (!Encoding.UTF8.GetString(packet).Contains("commands.")) return;
        waiting = false;
        reply = Convert.ToBase64String(packet);
        signal.Set();
    }
    void Run() {
        try {
            client.Connect("127.0.0.1", @PORT@);
            client.ReceiveTimeout = 15000;
            using var stream = client.GetStream();
            using var input = new StreamReader(stream, new UTF8Encoding(false));
            using var output = new StreamWriter(stream, new UTF8Encoding(false)) { AutoFlush=true, NewLine="\n" };
            output.WriteLine("@KEY@\t"+GetServerHost()+"\t"+GetServerPort()+"\t"+GetUsername()+"\t"+GetProtocolVersion());
            if (input.ReadLine() != "@PROOF@") return;
            while (!closed) {
                string line = input.ReadLine();
                if (line == "DONE") { LogToConsole("Restorer: complete."); break; }
                if (closed || line == null || line.Length > 256 || !line.StartsWith("/execute if dimension minecraft:")) break;
                waiting = true;
                SendText(line);
                if (!signal.WaitOne(9000) || closed) break;
                output.WriteLine(reply);
            }
        } catch { LogToConsole("Restorer: link closed. Check Restorer for progress."); }
        finally { Stop(); UnloadBot(); }
    }
}
"""


def receive(sock, progress, timeout, limit=512):
    end = time.monotonic() + timeout
    buf = bytearray()
    sock.settimeout(0.25)
    while time.monotonic() < end:
        try:
            data = sock.recv(512)
        except socket.timeout:
            progress()
            continue
        if not data:
            raise ValueError("MCC 已断开，请检查服务器反馈与角色权限")
        buf.extend(data)
        if len(buf) > limit:
            break
        if buf.endswith(b"\n"):
            return buf[:-1].decode("ascii", "replace")
    raise ValueError("MCC 未返回有效回执，已停止")


def build(site, target, version, dim, plan):
    manual = target["mcc"] == "manual"
    if not manual:
        from . import mcc_ea
        return mcc_ea.build(site,target,version,dim,plan)
    key, proof = secrets.token_hex(32), secrets.token_hex(32)

    def alive():
        if site.stop.is_set():
            raise RuntimeError("已取消")

    with tempfile.TemporaryDirectory() as tmp, socket.socket() as listener:
        listener.bind(("127.0.0.1", 0))
        listener.listen(1)
        listener.settimeout(0.25)
        script = (
            SCRIPT.replace("@KEY@", key)
            .replace("@PROOF@", proof)
            .replace("@PORT@", str(listener.getsockname()[1]))
        )
        try:
            with site.lock:
                site.status["script"] = script
            deadline = time.monotonic() + 600
            while True:
                alive()
                if time.monotonic() > deadline:
                    raise ValueError("配对超时，请重新核对预览")
                site.progress(0,1,"请在同机 MCC 519 进服后加载脚本 · 10 分钟内有效")
                try:
                    conn, _ = listener.accept()
                except socket.timeout:
                    continue
                with conn:
                    hello = receive(conn, alive, 4).split("\t")
                    if not hmac.compare_digest(hello[0].encode(), key.encode()):
                        continue
                    if len(hello) != 5 or [
                        hello[1].lower(),
                        hello[2],
                        hello[3].lower(),
                        hello[4],
                    ] != [
                        target["host"].lower(),
                        str(target["game"]),
                        target["name"].lower(),
                        str(VERSIONS[version][1]),
                    ]:
                        raise ValueError(
                            "MCC 服务器、端口、角色或协议与预览不符，未发送建造指令"
                        )
                    listener.close()
                    with site.lock:
                        site.status.pop("script", None)
                        site.status.pop("device", None)
                    conn.sendall((proof + "\n").encode())

                    def apply(cmd, ok, unchanged=()):
                        alive()
                        conn.sendall((prefix(dim) + cmd + "\n").encode())
                        packet = base64.b64decode(
                            receive(conn, alive, 10, 45000), validate=True
                        )
                        result, _ = component(Buffer(packet))
                        if result not in (ok, *unchanged):
                            raise ValueError(
                                "MCC 指令未获确认，请检查权限、维度、区块与指令反馈"
                            )
                        time.sleep(0.16)
                        return result == ok

                    chunks = sorted(layout(plan)[0])
                    for i, (x, z) in enumerate(chunks):
                        site.progress(i, len(chunks), "MCC 核对维度与区块")
                        apply(
                            f"execute if loaded {x*16} 64 {z*16}",
                            "commands.execute.conditional.pass",
                        )
                    changed = 0
                    for i, cmd in enumerate(plan.commands):
                        site.progress(i, len(plan.commands), "MCC 玩家指令建造")
                        kind = cmd.split()[0]
                        expected = {
                            "fill": "fill.success",
                            "setblock": "setblock.success",
                            "summon": "summon.success",
                            "data": "data.block.modified",
                        }
                        if kind == "data" and cmd.split()[2] == "storage":
                            expected["data"] = "data.storage.modified"
                        nochange = {
                            "fill": ["commands.fill.failed"],
                            "setblock": ["commands.setblock.failed"],
                            "data": ["commands.data.merge.failed"],
                        }
                        changed += apply(
                            cmd, "commands." + expected[kind], nochange.get(kind, ())
                        )
                    conn.sendall(b"DONE\n")
                    return f"MCC · 已确认 {changed} 条，未改变 {len(plan.commands)-changed} 条"
        finally:
            with site.lock:
                site.status.pop("script", None)
                site.status.pop("device", None)
