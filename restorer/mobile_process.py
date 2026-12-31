"""Chaquopy adapter for the Android ProcessBuilder bridge."""

import math
import subprocess


class AndroidProcess:
    def __init__(self, args, *, cwd, **_):
        from java import jclass
        bridge = jclass("io.litematica.restorer.Embedded")
        try:
            self.proc = bridge.spawn(args, str(cwd))
        except Exception as e:
            raise ValueError("内置 Java 启动失败，请在 Termux 终端检测运行时") from e
        self.stdin = self.stdout = self
        self.returncode = None
        self.closed = False

    def readline(self):
        try:
            data = self.proc.read()
            return b"" if data is None else (str(data) + "\n").encode()
        except Exception as e:
            raise OSError("Java 进程已停止") from e

    def write(self, data):
        try:
            self.proc.write(data.decode())
            return len(data)
        except Exception as e:
            raise OSError("Java 输入失败") from e

    def flush(self):
        # Embedded.write flushes each complete command itself.
        pass

    def poll(self):
        if self.returncode is None and not self.proc.alive():
            self.returncode = self.proc.exitValue()
        return self.returncode

    def terminate(self):
        self.proc.stop()

    def kill(self):
        self.proc.kill()

    def wait(self, timeout=5):
        milliseconds = -1 if timeout is None else max(0, math.ceil(timeout * 1000))
        if self.returncode is None and not self.proc.waitForMillis(milliseconds):
            raise subprocess.TimeoutExpired("java", timeout)
        return self.poll()

    def close(self):
        # stdin and stdout share one Java process, so clean up exactly once.
        if not self.closed:
            self.closed = True
            try:
                self.proc.close()
            except Exception:
                pass
