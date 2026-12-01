"""Cifratura e verifica autenticata (AEAD AES-256-GCM) per backup Local-First.

Formato nativo ``DLX1``:
  - Header (28 byte): magic ``b"DLX1"`` (4B) + salt (16B) + chunk_size BE (4B) + iterations BE (4B)
  - Sequenza di chunk: ``nonce (12B) | ct_len BE (4B) | ciphertext_with_16B_GCM_tag``
  - AAD per chunk: ``struct.pack(">4sQI", b"DLX1", chunk_index, is_final)``
    Garantisce integrità, autenticazione, ordine dei chunk e rilevamento troncamenti.

Compatibilità in lettura:
  - Decifra anche archivi OpenSSL ``Salted__`` (AES-256-CBC + PBKDF2-SHA256 10k iter),
    così i backup storici esistenti restano leggibili multipiattaforma senza dipendere
    dal binario ``openssl``.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import struct
import sys
from pathlib import Path
from typing import BinaryIO

from cryptography.hazmat.primitives import hashes, padding as sym_padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

DLX1_MAGIC = b"DLX1"
DLX1_HEADER_STRUCT = struct.Struct(">4s16sII")
DLX1_CHUNK_PREFIX = struct.Struct(">12sI")
DLX1_AAD_STRUCT = struct.Struct(">4sQI")
DEFAULT_CHUNK_SIZE = 1024 * 1024
DEFAULT_ITERATIONS = 600_000

OPENSSL_SALTED_MAGIC = b"Salted__"
OPENSSL_PBKDF2_ITERATIONS = 10_000


def load_key_material(key_file: Path) -> bytes:
    """Carica il segreto dal file chiave rimuovendo eventuali newline finali."""
    raw = key_file.read_bytes().strip()
    if not raw:
        raise ValueError(f"File chiave vuoto: {key_file}")
    return raw


def _derive_key(secret: bytes, salt: bytes, *, length: int, iterations: int) -> bytes:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=length,
        salt=salt,
        iterations=iterations,
    )
    return kdf.derive(secret)


def encrypt_stream_aead(
    src: BinaryIO,
    dst: BinaryIO,
    secret: bytes,
    *,
    chunk_size: int = DEFAULT_CHUNK_SIZE,
    iterations: int = DEFAULT_ITERATIONS,
) -> str:
    """Cifra uno stream in formato autenticato DLX1 e restituisce lo SHA-256 del plaintext."""
    if chunk_size <= 0:
        raise ValueError("chunk_size deve essere positivo")
    salt = os.urandom(16)
    key = _derive_key(secret, salt, length=32, iterations=iterations)
    aesgcm = AESGCM(key)
    dst.write(DLX1_HEADER_STRUCT.pack(DLX1_MAGIC, salt, chunk_size, iterations))

    plain_hash = hashlib.sha256()
    chunk_idx = 0
    current = src.read(chunk_size)
    while True:
        nxt = src.read(chunk_size)
        is_final = 1 if not nxt else 0
        plain_hash.update(current)
        nonce = os.urandom(12)
        aad = DLX1_AAD_STRUCT.pack(DLX1_MAGIC, chunk_idx, is_final)
        ct = aesgcm.encrypt(nonce, current, aad)
        dst.write(DLX1_CHUNK_PREFIX.pack(nonce, len(ct)))
        dst.write(ct)
        chunk_idx += 1
        if is_final:
            break
        current = nxt
    return plain_hash.hexdigest()


def _decrypt_dlx1(src: BinaryIO, dst: BinaryIO | None, secret: bytes, header: bytes) -> str:
    magic, salt, chunk_size, iterations = DLX1_HEADER_STRUCT.unpack(header)
    if magic != DLX1_MAGIC or chunk_size == 0 or iterations == 0:
        raise ValueError("Header DLX1 non valido o corrotto")

    key = _derive_key(secret, salt, length=32, iterations=iterations)
    aesgcm = AESGCM(key)
    plain_hash = hashlib.sha256()

    chunk_idx = 0
    saw_final = False
    while True:
        prefix = src.read(DLX1_CHUNK_PREFIX.size)
        if not prefix:
            break
        if len(prefix) != DLX1_CHUNK_PREFIX.size:
            raise ValueError("Archivio DLX1 troncato nel prefisso chunk")
        nonce, ct_len = DLX1_CHUNK_PREFIX.unpack(prefix)
        ct = src.read(ct_len)
        if len(ct) != ct_len:
            raise ValueError("Archivio DLX1 troncato nel payload cifrato")

        # Prova prima chunk intermedio (is_final=0), poi chunk finale (is_final=1)
        plaintext: bytes | None = None
        is_final = 0
        try:
            aad_mid = DLX1_AAD_STRUCT.pack(DLX1_MAGIC, chunk_idx, 0)
            plaintext = aesgcm.decrypt(nonce, ct, aad_mid)
        except Exception:
            aad_end = DLX1_AAD_STRUCT.pack(DLX1_MAGIC, chunk_idx, 1)
            plaintext = aesgcm.decrypt(nonce, ct, aad_end)
            is_final = 1

        plain_hash.update(plaintext)
        if dst is not None:
            dst.write(plaintext)
        chunk_idx += 1
        if is_final:
            saw_final = True
            trailing = src.read(1)
            if trailing:
                raise ValueError("Dati residui inattesi dopo il chunk finale DLX1")
            break

    if not saw_final:
        raise ValueError("Archivio DLX1 privo di chunk finale (possibile troncamento)")
    return plain_hash.hexdigest()


def _decrypt_openssl_salted(src: BinaryIO, dst: BinaryIO | None, secret: bytes, peek: bytes) -> str:
    if len(peek) < 16:
        peek = peek + src.read(16 - len(peek))
    if len(peek) < 16 or peek[:8] != OPENSSL_SALTED_MAGIC:
        raise ValueError("Header OpenSSL Salted__ non valido")

    salt = peek[8:16]
    remainder = peek[16:]
    key_iv = _derive_key(secret, salt, length=48, iterations=OPENSSL_PBKDF2_ITERATIONS)
    key, iv = key_iv[:32], key_iv[32:48]
    cipher = Cipher(algorithms.AES(key), modes.CBC(iv))
    decryptor = cipher.decryptor()
    unpadder = sym_padding.PKCS7(128).unpadder()
    plain_hash = hashlib.sha256()

    chunk = remainder
    while True:
        if chunk:
            dec = decryptor.update(chunk)
            if dec:
                plain_chunk = unpadder.update(dec)
                if plain_chunk:
                    plain_hash.update(plain_chunk)
                    if dst is not None:
                        dst.write(plain_chunk)
        chunk = src.read(DEFAULT_CHUNK_SIZE)
        if not chunk:
            break

    tail = decryptor.finalize()
    plain_tail = unpadder.update(tail) + unpadder.finalize()
    if plain_tail:
        plain_hash.update(plain_tail)
        if dst is not None:
            dst.write(plain_tail)
    return plain_hash.hexdigest()


def decrypt_stream(src: BinaryIO, dst: BinaryIO | None, secret: bytes) -> str:
    """Decifra (o verifica se dst is None) archivi DLX1 AEAD o OpenSSL Salted__."""
    peek = src.read(DLX1_HEADER_STRUCT.size)
    if peek.startswith(DLX1_MAGIC) and len(peek) == DLX1_HEADER_STRUCT.size:
        return _decrypt_dlx1(src, dst, secret, peek)
    if peek.startswith(OPENSSL_SALTED_MAGIC):
        return _decrypt_openssl_salted(src, dst, secret, peek)
    raise ValueError("Formato archivio cifrato non riconosciuto (atteso DLX1 o Salted__)")


def encrypt_file(input_path: Path, output_path: Path, key_file: Path) -> str:
    secret = load_key_material(key_file)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with input_path.open("rb") as src, output_path.open("wb") as dst:
        sha_plain = encrypt_stream_aead(src, dst, secret)
    os.chmod(output_path, 0o600)
    return sha_plain


def decrypt_file(input_path: Path, output_path: Path | None, key_file: Path) -> str:
    secret = load_key_material(key_file)
    with input_path.open("rb") as src:
        if output_path is None:
            return decrypt_stream(src, None, secret)
        if str(output_path) == "-":
            return decrypt_stream(src, sys.stdout.buffer, secret)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        with output_path.open("wb") as dst:
            sha_plain = decrypt_stream(src, dst, secret)
        os.chmod(output_path, 0o600)
        return sha_plain


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Strumento AEAD AES-256-GCM per backup DossierLex")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p_enc = sub.add_parser("encrypt", help="Cifra un file con AES-256-GCM (DLX1)")
    p_enc.add_argument("--in", dest="inp", required=True, type=Path)
    p_enc.add_argument("--out", dest="out", required=True, type=Path)
    p_enc.add_argument("--key-file", required=True, type=Path)

    p_dec = sub.add_parser("decrypt", help="Decifra un archivio DLX1 o Salted__")
    p_dec.add_argument("--in", dest="inp", required=True, type=Path)
    p_dec.add_argument("--out", dest="out", required=True, help="Percorso output oppure '-' per stdout")
    p_dec.add_argument("--key-file", required=True, type=Path)

    p_ver = sub.add_parser("verify", help="Verifica integrità/autenticità senza scrivere su disco")
    p_ver.add_argument("--in", dest="inp", required=True, type=Path)
    p_ver.add_argument("--key-file", required=True, type=Path)

    args = parser.parse_args(argv)
    if args.cmd == "encrypt":
        sha_plain = encrypt_file(args.inp, args.out, args.key_file)
        print(f"AEAD_ENCRYPT_OK format=DLX1 plaintext_sha256={sha_plain}")
    elif args.cmd == "decrypt":
        out_path = Path("-") if args.out == "-" else Path(args.out)
        sha_plain = decrypt_file(args.inp, out_path, args.key_file)
        if str(args.out) != "-":
            print(f"DECRYPT_OK plaintext_sha256={sha_plain}")
    elif args.cmd == "verify":
        sha_plain = decrypt_file(args.inp, None, args.key_file)
        print(f"VERIFY_OK plaintext_sha256={sha_plain}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
