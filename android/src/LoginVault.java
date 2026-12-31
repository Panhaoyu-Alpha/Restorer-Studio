package io.litematica.restorer;

import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.security.KeyStore;
import java.security.GeneralSecurityException;
import java.util.Arrays;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** Called only by the embedded Python runtime. Never registered as a WebView bridge. */
public final class LoginVault {
    private static final String ALIAS = "studio.viaproxy.v1";
    private static final String STORE = "AndroidKeyStore";
    private static final int NONCE = 12;

    private static synchronized SecretKey key(boolean create) throws Exception {
        KeyStore keys = KeyStore.getInstance(STORE);
        keys.load(null);
        SecretKey key = (SecretKey) keys.getKey(ALIAS, null);
        if (key != null) return key;
        if (!create) throw new GeneralSecurityException("Missing login key");
        KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, STORE);
        generator.init(new KeyGenParameterSpec.Builder(ALIAS,
                KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                .setKeySize(256)
                .setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE)
                .build());
        return generator.generateKey();
    }

    static byte[] transformBytes(byte[] input, boolean seal, SecretKey key) throws Exception {
        Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
        if (seal) {
            cipher.init(Cipher.ENCRYPT_MODE, key);
            byte[] nonce = cipher.getIV();
            if (nonce.length != NONCE) throw new GeneralSecurityException("Unexpected nonce size");
            byte[] body = cipher.doFinal(input);
            byte[] out = Arrays.copyOf(nonce, NONCE + body.length);
            System.arraycopy(body, 0, out, NONCE, body.length);
            return out;
        }
        if (input.length < NONCE + 16) throw new GeneralSecurityException("Incomplete login");
        cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, input, 0, NONCE));
        return cipher.doFinal(input, NONCE, input.length - NONCE);
    }

    public static String transform(String data, boolean seal) throws Exception {
        byte[] input = Base64.decode(data, Base64.NO_WRAP);
        byte[] result = null;
        try {
            result = transformBytes(input, seal, key(seal));
            return Base64.encodeToString(result, Base64.NO_WRAP);
        } finally {
            Arrays.fill(input, (byte) 0);
            if (result != null) Arrays.fill(result, (byte) 0);
        }
    }
}
