"""Standard Java Edition session negotiation. JCA on Android, cryptography on PC."""

import base64, hashlib, hmac, secrets, struct

# The Chaquopy host explicitly enables JCA in android/python/mobile.py.
# Standalone Python on Android (e.g. Termux) has no javax.crypto bridge.
ANDROID = False


def aes(key, iv, inbound):
    if ANDROID:
        from javax.crypto import Cipher
        from javax.crypto.spec import SecretKeySpec, IvParameterSpec

        cipher = Cipher.getInstance("AES/CFB8/NoPadding")
        cipher.init(2 if inbound else 1, SecretKeySpec(key, "AES"), IvParameterSpec(iv))
        return lambda data: bytes(cipher.update(bytes(data)))
    from cryptography.hazmat.primitives.ciphers import Cipher, algorithms

    try:
        from cryptography.hazmat.decrepit.ciphers.modes import CFB8
    except ImportError:
        from cryptography.hazmat.primitives.ciphers.modes import CFB8
    c = Cipher(algorithms.AES(key), CFB8(iv))
    return (c.decryptor() if inbound else c.encryptor()).update


def legacy(server, public, challenge):
    secret = secrets.token_bytes(16)
    if ANDROID:
        from java.security import KeyFactory
        from java.security.spec import X509EncodedKeySpec
        from javax.crypto import Cipher

        key = KeyFactory.getInstance("RSA").generatePublic(X509EncodedKeySpec(public))
        cipher = Cipher.getInstance("RSA/ECB/PKCS1Padding")
        cipher.init(1, key)

        def encrypt(data):
            return bytes(cipher.doFinal(data))

    else:
        from cryptography.hazmat.primitives import serialization
        from cryptography.hazmat.primitives.asymmetric import rsa, padding

        key = serialization.load_der_public_key(public)
        if not isinstance(key, rsa.RSAPublicKey):
            raise ValueError("服务器 RSA 公钥无效")

        def encrypt(data):
            return key.encrypt(data, padding.PKCS1v15())

    digest = hashlib.sha1(server.encode("latin1") + secret + public).digest()
    return (
        format(int.from_bytes(digest, "big", signed=True), "x"),
        encrypt(secret),
        encrypt(challenge),
        aes(secret, secret, True),
        aes(secret, secret, False),
    )


def xdh(peer):
    if ANDROID:
        from java.security import KeyFactory, KeyPairGenerator
        from java.security.spec import X509EncodedKeySpec
        from javax.crypto import KeyAgreement

        try:
            key = KeyPairGenerator.getInstance("XDH").generateKeyPair()
            remote = KeyFactory.getInstance("XDH").generatePublic(
                X509EncodedKeySpec(peer)
            )
            agree = KeyAgreement.getInstance("XDH")
            agree.init(key.getPrivate())
            agree.doPhase(remote, True)
            return bytes(key.getPublic().getEncoded()), bytes(agree.generateSecret())
        except Exception:
            raise ValueError(
                "当前 Android 加密提供程序不支持 XDH，请使用较新系统或桌面端"
            ) from None
    from cryptography.hazmat.primitives.asymmetric.x25519 import (
        X25519PrivateKey,
        X25519PublicKey,
    )
    from cryptography.hazmat.primitives.serialization import (
        load_der_public_key,
        Encoding,
        PublicFormat,
    )

    remote = load_der_public_key(peer)
    if not isinstance(remote, X25519PublicKey):
        raise ValueError("服务器 X25519 公钥无效")
    key = X25519PrivateKey.generate()
    return key.public_key().public_bytes(
        Encoding.DER, PublicFormat.SubjectPublicKeyInfo
    ), key.exchange(remote)


def java_ivs(signature):
    # java.util.Arrays.hashCode(byte[]) and Random.nextBytes as required by 778+.
    seed = 1
    for b in signature:
        seed = (seed * 31 + (b if b < 128 else b - 256)) & 0xFFFFFFFF
    if seed >= 2**31:
        seed -= 2**32
    seed = (seed ^ 0x5DEECE66D) & ((1 << 48) - 1)
    out = b""
    for _ in range(8):
        seed = (seed * 0x5DEECE66D + 11) & ((1 << 48) - 1)
        out += struct.pack("<I", seed >> 16)
    return out[:16], out[16:]


def modern(server, peer, salt, name, protocol, authenticated=True):
    public, shared = xdh(peer)
    extra = struct.pack(
        ">3q", 3195254534265565831, 8302438179253405948, 6794457759077931664
    )
    # RFC 5869 HKDF-SHA256, four independent single-block expansions.
    prk = hmac.digest(salt + extra, shared, "sha256")

    def derive(label, stream=False):
        info = f"{label};a={server};b={name}"
        if stream:
            info += f";protocol={protocol}"
        result = hmac.digest(prk, info.encode() + b"\x01", "sha256")
        return result[:16] if stream else result

    auth = hmac.digest(derive("authenticate"), peer + b"+" + public, "sha256")
    digest = base64.b32hexencode(auth[:25]).decode()
    transcript = b"+".join(
        (
            struct.pack(">i", protocol),
            salt,
            b"\1" if authenticated else b"\2",
            server.encode(),
            peer,
            name.encode(),
            public,
        )
    )
    proof = hmac.digest(derive("verify"), transcript, "sha256")
    iv1, iv2 = java_ivs(proof)
    return (
        digest,
        public,
        proof,
        aes(derive("a_to_b", True), iv1, True),
        aes(derive("b_to_a", True), iv2, False),
    )
