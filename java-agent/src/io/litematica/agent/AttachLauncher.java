package io.litematica.agent;

import com.sun.tools.attach.VirtualMachine;

import java.io.File;

/** External entry point run by a JDK java.exe that has the jdk.attach module. */
public final class AttachLauncher {
    private AttachLauncher() {
    }

    public static void main(String[] args) {
        if (args.length != 2) {
            System.err.println("用法: java -jar restorer-agent.jar <pid> <config-file>");
            System.exit(2);
            return;
        }
        VirtualMachine vm = null;
        try {
            File self = new File(AttachLauncher.class.getProtectionDomain()
                    .getCodeSource().getLocation().toURI());
            String agentJar = self.getCanonicalPath();
            vm = VirtualMachine.attach(args[0]);
            vm.loadAgent(agentJar, args[1]);
            System.out.println("AGENT_ATTACHED");
        } catch (Throwable t) {
            System.err.println("ATTACH_FAILED: " + t.getClass().getName() + ": " + t.getMessage());
            t.printStackTrace(System.err);
            System.exit(1);
        } finally {
            if (vm != null) {
                try {
                    vm.detach();
                } catch (Exception ignored) {
                }
            }
        }
    }
}
