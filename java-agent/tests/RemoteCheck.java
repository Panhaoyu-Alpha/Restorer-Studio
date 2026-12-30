import java.lang.reflect.*;
import java.net.*;

/** Run with the vanilla server implementation and libraries on the class path.
 * Exercises the real RCON packet handler; no world or dedicated server is started.
 */
public final class RemoteCheck {
    public static void main(String[] args) throws Exception {
        Class<?> api=Class.forName("net.minecraft.server.ServerInterface");
        Object stub=java.lang.reflect.Proxy.newProxyInstance(api.getClassLoader(), new Class<?>[] {api},
            (o,method,fields)-> {
                if(method.getName().equals("runCommand"))return "OK "+fields[0];
                throw new UnsupportedOperationException(method.getName());
            });
        Class<?> handler=Class.forName("net.minecraft.server.rcon.thread.RconClient");
        Constructor<?> ctor=handler.getDeclaredConstructor(api,String.class,Socket.class);
        ctor.setAccessible(true);
        try(ServerSocket listener=new ServerSocket(0,1,InetAddress.getByName("127.0.0.1"))){
            System.out.println("PORT "+listener.getLocalPort());
            listener.setSoTimeout(15000);
            try(Socket s=listener.accept()){
                Object client=ctor.newInstance(stub,"packet-test",s);
                Method start=handler.getMethod("start");
                start.setAccessible(true);
                start.invoke(client);
                for(int i=0;i<200&&!s.isClosed();i++)Thread.sleep(50);
            }
        }
    }
}
