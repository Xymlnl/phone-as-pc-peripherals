# -*- coding: utf-8 -*-
"""给本机生成 HTTPS 要用的证书。

做法跟「局域网自签」的常规套路一样：
  1. 先建一个**本地根证书**（CA），10 年有效，装到手机上并信任它；
  2. 再用这个 CA 给这台电脑签一张**服务器证书**，里面把本机所有 IPv4 地址
     和主机名都写进 SAN。iPhone 用 https://电脑IP:8443 打开时才不会报证书错误。

好处：IP 变了不用重新在手机上装证书，只要重新签一次服务器证书（程序会自动做）。
"""
from __future__ import annotations

import datetime
import ipaddress
import os
import socket
import sys

CA_DAYS = 3650
SERVER_DAYS = 825          # 苹果对服务器证书有效期的上限

CA_CN = "PhoneMonitor Local CA"
SERVER_CN = "PhoneMonitor Host"


def log(*args):
    print("[证书]", *args, flush=True)


def _utc(dt: datetime.datetime):
    """新版 cryptography 要 aware，老版要 naive —— 两种都喂得进去。"""
    return dt


def local_ips():
    """本机所有可能的 IPv4 地址（含 127.0.0.1）。"""
    ips = {"127.0.0.1"}
    sock = None
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        for probe in ("8.8.8.8", "1.1.1.1", "223.5.5.5"):
            try:
                sock.connect((probe, 80))
                ips.add(sock.getsockname()[0])
                break
            except OSError:
                continue
    except OSError:
        pass
    finally:
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass
    try:
        host = socket.gethostname()
        for info in socket.getaddrinfo(host, None, socket.AF_INET):
            addr = info[4][0]
            if addr and not addr.startswith("169.254."):
                ips.add(addr)
    except OSError:
        pass
    ips |= _ipconfig_ips()
    return sorted(ips)


def _ipconfig_ips():
    """枚举网卡上的全部 IPv4（VPN 虚拟网卡也算）。

    只靠 UDP 探测只能拿到「默认路由那一块」，手机走 Wi-Fi 时用的网卡
    可能是另一张，所以这里再用 ipconfig 兜底。"""
    import re
    import subprocess
    found = set()
    try:
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000   # CREATE_NO_WINDOW
        out = subprocess.run(["ipconfig"], capture_output=True, timeout=8,
                             **kwargs).stdout
    except Exception:
        return found
    text = out.decode("utf-8", "ignore")
    if "IPv4" not in text:
        text = out.decode("gbk", "ignore")
    pat = re.compile(r"\b(\d{1,3}\.\d{1,3}\.\d{1,3}\.\d{1,3})\b")
    for line in text.splitlines():
        # 英文版是 "IPv4 Address"，中文版是 "IPv4 地址"，都含 IPv4
        if "IPv4" not in line:
            continue
        m = pat.findall(line)
        if not m:
            continue
        addr = m[-1]
        if addr.startswith("169.254.") or addr.startswith("255."):
            continue
        found.add(addr)
    return found


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, path)
    try:
        os.chmod(path, 0o600)
    except OSError:
        pass


def _make_name(cn):
    from cryptography import x509
    from cryptography.x509.oid import NameOID
    return x509.Name([
        x509.NameAttribute(NameOID.COMMON_NAME, cn),
        x509.NameAttribute(NameOID.ORGANIZATION_NAME, "PhoneMonitor"),
    ])


def _sign(builder, key, issuer_key, days):
    """只负责日期/序列号/签名；subject、issuer、public_key 由调用方设。"""
    naive_now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    aware_now = datetime.datetime.now(datetime.timezone.utc)
    last_error = None
    for start, end in ((naive_now, naive_now + datetime.timedelta(days=days)),
                       (aware_now, aware_now + datetime.timedelta(days=days))):
        try:
            return (builder.not_valid_before(start)
                    .not_valid_after(end)
                    .serial_number(_random_serial())
                    .sign(issuer_key, _hash()))
        except (TypeError, ValueError) as exc:
            last_error = exc
    raise last_error


def _random_serial():
    from cryptography import x509
    return x509.random_serial_number()


def _hash():
    from cryptography.hazmat.primitives import hashes
    return hashes.SHA256()


def _load_cert(path):
    from cryptography import x509
    with open(path, "rb") as fh:
        return x509.load_pem_x509_certificate(fh.read())


def _load_key(path):
    from cryptography.hazmat.primitives import serialization
    with open(path, "rb") as fh:
        return serialization.load_pem_private_key(fh.read(), password=None)


def _cert_sans(path):
    """读现有服务器证书里的 SAN（IP + DNS），用来判断要不要重签。"""
    try:
        cert = _load_cert(path)
        from cryptography import x509
        san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
        ips = {str(v) for v in san.get_values_for_type(x509.IPAddress)}
        dns = {v for v in san.get_values_for_type(x509.DNSName)}
        return ips, dns
    except Exception:
        return set(), set()


def ensure(cert_dir):
    """确保 cert_dir 里有可用的 CA 和服务器证书，返回路径三元组。

    返回 (ca_crt, server_crt, server_key, 是否新生成/更新)
    """
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import rsa
    from cryptography.x509.oid import ExtendedKeyUsageOID

    os.makedirs(cert_dir, exist_ok=True)
    ca_crt = os.path.join(cert_dir, "ca.crt")
    ca_key = os.path.join(cert_dir, "ca.key")
    srv_crt = os.path.join(cert_dir, "server.crt")
    srv_key = os.path.join(cert_dir, "server.key")

    changed = False

    # ---- 1. 根证书 ----
    if not (os.path.isfile(ca_crt) and os.path.isfile(ca_key)):
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        builder = (x509.CertificateBuilder()
                   .subject_name(_make_name(CA_CN))
                   .issuer_name(_make_name(CA_CN))
                   .public_key(key.public_key())
                   .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
                   .add_extension(x509.KeyUsage(
                       digital_signature=True, content_commitment=False, key_encipherment=False,
                       data_encipherment=False, key_agreement=False, key_cert_sign=True,
                       crl_sign=True, encipher_only=False, decipher_only=False), critical=True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                                  critical=False))
        cert = _sign(builder, key, key, CA_DAYS)
        _write(ca_key, key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()))
        _write(ca_crt, cert.public_bytes(serialization.Encoding.PEM))
        log("已生成根证书 ca.crt（10 年有效）")
        changed = True

    # ---- 2. 服务器证书：IP 变了就重签 ----
    want_ips = {ip for ip in local_ips()}
    host_name = socket.gethostname()
    # 中文主机名不是合法 DNS 标签，直接跳过（认 IP 就够）
    try:
        host_name.encode("ascii")
        host_ascii = True
    except UnicodeEncodeError:
        host_ascii = False
    want_dns = {"localhost"}
    if host_ascii:
        want_dns.add(host_name.lower())
    have_ips, have_dns = _cert_sans(srv_crt) if os.path.isfile(srv_crt) else (set(), set())
    need = (not (os.path.isfile(srv_crt) and os.path.isfile(srv_key))
            or not want_ips.issubset(have_ips)
            or not want_dns.issubset(have_dns))

    if need:
        ca_certificate = _load_cert(ca_crt)
        ca_private = _load_key(ca_key)
        key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        san = [x509.DNSName("localhost")]
        if host_ascii and host_name:
            san.append(x509.DNSName(host_name))
        for ip in sorted(want_ips):
            san.append(x509.IPAddress(ipaddress.ip_address(ip)))
        builder = (x509.CertificateBuilder()
                   .subject_name(_make_name(SERVER_CN))
                   .issuer_name(ca_certificate.subject)
                   .public_key(key.public_key())
                   .add_extension(x509.SubjectAlternativeName(san), critical=False)
                   .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
                   .add_extension(x509.ExtendedKeyUsage(
                       [ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
                   .add_extension(x509.KeyUsage(
                       digital_signature=True, content_commitment=False, key_encipherment=True,
                       data_encipherment=False, key_agreement=False, key_cert_sign=False,
                       crl_sign=False, encipher_only=False, decipher_only=False), critical=True)
                   .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()),
                                  critical=False)
                   .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(
                       ca_private.public_key()), critical=False))
        cert = _sign(builder, key, ca_private, SERVER_DAYS)
        _write(srv_key, key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.PKCS8,
            encryption_algorithm=serialization.NoEncryption()))
        _write(srv_crt, cert.public_bytes(serialization.Encoding.PEM))
        log("已签发服务器证书 server.crt，覆盖地址:", ", ".join(sorted(want_ips)))
        changed = True
        # 服务器证书后面拼一份 CA，方便客户端校链
        with open(srv_crt, "ab") as fh:
            fh.write(ca_certificate.public_bytes(serialization.Encoding.PEM))

    return ca_crt, srv_crt, srv_key, changed


def describe(cert_dir):
    """给日志/接口用：证书里的 IP 列表和到期时间。"""
    srv = os.path.join(cert_dir, "server.crt")
    info = {"ips": [], "dns": [], "expires": None}
    if not os.path.isfile(srv):
        return info
    ips, dns = _cert_sans(srv)
    info["ips"] = sorted(ips)
    info["dns"] = sorted(dns)
    try:
        cert = _load_cert(srv)
        exp = getattr(cert, "not_valid_after_utc", None)
        if exp is None:
            exp = cert.not_valid_after
        info["expires"] = exp.strftime("%Y-%m-%d")
    except Exception:
        pass
    return info


if __name__ == "__main__":
    folder = sys.argv[1] if len(sys.argv) > 1 else os.path.join(os.path.dirname(
        os.path.abspath(__file__)), ".certs")
    ca, crt, key, changed = ensure(folder)
    print("ca   :", ca)
    print("cert :", crt)
    print("key  :", key)
    print("信息 :", describe(folder))