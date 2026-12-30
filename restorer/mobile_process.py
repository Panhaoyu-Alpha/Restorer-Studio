"""Chaquopy adapter for the Android ProcessBuilder bridge."""
import subprocess

class AndroidProcess:
    def __init__(self,args,*,cwd,**_):
        from java import jclass
        bridge=jclass("io.litematica.restorer.Embedded")
        try:
            self.proc=bridge.spawn(args,cwd)
        except Exception as e:
            raise ValueError("内置 Java 启动失败，请在 Termux 终端检测运行时") from e
        self.stdin=self.stdout=self
        self.closed=False

    def readline(self):
        try:
            data=self.proc.read()
            return b'' if data is None else (str(data)+'\n').encode()
        except Exception as e:
            raise OSError("Java 进程已停止") from e

    def write(self,data):
        try:self.proc.write(data.decode())
        except Exception as e:raise OSError("Java 输入失败") from e

    def flush(self):pass
    def poll(self):return None if self.proc.alive() else 0
    def terminate(self):self.proc.stop()
    def kill(self):self.proc.kill()
    def wait(self,timeout=5):
        if not self.proc.waitFor(timeout):raise subprocess.TimeoutExpired("java",timeout)
    def close(self):
        if not self.closed:
            self.closed=True
            try:self.proc.close()
            except Exception:pass
