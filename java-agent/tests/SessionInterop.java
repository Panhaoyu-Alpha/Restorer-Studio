import net.minecraft.util.crypto.*;
import java.io.*;
import java.security.*;
import java.security.spec.*;
import java.util.Base64;
import javax.crypto.Cipher;
public class SessionInterop {
 static String pack(byte[] data){return Base64.getEncoder().encodeToString(data);}
 public static void main(String[] args)throws Exception{
  int protocol=Integer.parseInt(args[0]);
  var generator=new SecureRandom();
  var local=SessionKeyExchange.createKeyPair(generator);
  var common=new SessionCommonInfo(protocol,73615L,true);
  var server=new SessionKeyExchange(common,SessionKeyExchange.DEFAULT_SERVER_SIDE,"restorer",local);
  System.out.println(pack(server.publicKey().getEncoded()));
  var input=new BufferedReader(new InputStreamReader(System.in));
  var peer=KeyFactory.getInstance("XDH").generatePublic(new X509EncodedKeySpec(Base64.getDecoder().decode(input.readLine())));
  var keys=server.createSessionKeys(new PublicPeerInfo(peer,"Builder"));
  System.out.println(keys.computeKeysAuthenticationDigest());
  byte[] proof=keys.computeIntegrityDigest();
  System.out.println(pack(proof));
  var iv=new StreamCryptoUtils.IVGenerator(proof).generatePair();
  var cipher=StreamCryptoUtils.getCipher(Cipher.ENCRYPT_MODE,keys.streamAToB(),iv.serverToClient());
  System.out.println(pack(cipher.doFinal("inbound".getBytes())));
  cipher=StreamCryptoUtils.getCipher(Cipher.ENCRYPT_MODE,keys.streamBToA(),iv.clientToServer());
  System.out.println(pack(cipher.doFinal("outbound".getBytes())));
 }
}
