"""Build the tiny WebView wrapper APK without Android Studio.

Uses the standalone build-tools (aapt2 / d8 / zipalign / apksigner) plus a local
JDK (set JAVA_HOME), so Android Studio is not required.
"""
from __future__ import annotations

import glob
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
APP = os.path.join(HERE, "app")
OUT = os.path.join(HERE, "out")
# aapt2 is a C++ tool with ANSI paths only, so the actual work happens in an
# ASCII-only directory and the result is copied back here.
WORK = os.environ.get("APK_WORK_DIR", os.path.join(tempfile.gettempdir(), "apk-build"))
def _find_jdk():
    """找一个能用的 JDK：环境变量优先，然后是常见安装位置。"""
    cands = []
    if os.environ.get("JAVA_HOME"):
        cands.append(os.environ["JAVA_HOME"])
    for base, subs in (
            (r"C:\Program Files\Java", None),
            (r"C:\Program Files\Eclipse Adoptium", None),
            (r"C:\Program Files\Microsoft", None),
            (r"C:\Program Files\JetBrains", "jbr"),
            (r"C:\Program Files\Android\Android Studio", "jbr"),
    ):
        if not os.path.isdir(base):
            continue
        try:
            for name in sorted(os.listdir(base), reverse=True):
                full = os.path.join(base, name)
                if not os.path.isdir(full):
                    continue
                if subs:
                    full = os.path.join(full, subs)
                cands.append(full)
        except OSError:
            pass
    for c in cands:
        if c and os.path.isfile(os.path.join(c, "bin", "javac.exe")):
            return c
    return r"C:\Program Files\Java\jdk-17"


JBR = _find_jdk()

ENV = os.environ.copy()
ENV["JAVA_HOME"] = JBR
ENV["PATH"] = os.path.join(JBR, "bin") + os.pathsep + ENV.get("PATH", "")


def run(cmd, cwd=None):
    print(">", " ".join(str(c) for c in cmd), flush=True)
    subprocess.run([str(c) for c in cmd], check=True, env=ENV, cwd=cwd)


def find(pattern):
    hits = sorted(glob.glob(pattern))
    if not hits:
        raise SystemExit("not found: " + pattern)
    return hits[-1]


def unzip_once(zip_path, target):
    marker = os.path.join(target, ".ok")
    if os.path.exists(marker):
        return
    if not os.path.exists(zip_path):
        # 没有 zip 也没关系：用户可以直接放解压好的 build-tools/ 和 platform/ 目录
        if os.path.isdir(target):
            print("使用已存在的目录:", target)
            return
        print("!! 缺少 %s —— 请把 Android build-tools 解压到 %s，" % (zip_path, target))
        print("   或者下载 build-tools 的 zip 放到该路径（详见 docs/INSTALL.md）")
        return
    print("unzip", zip_path, "->", target)
    os.makedirs(target, exist_ok=True)
    with zipfile.ZipFile(zip_path) as zf:
        zf.extractall(target)
    open(marker, "w").close()


def main():
    # 1. unpack the downloaded SDK pieces (only once)
    unzip_once(os.path.join(HERE, "build-tools.zip"), os.path.join(HERE, "build-tools"))
    unzip_once(os.path.join(HERE, "platform.zip"), os.path.join(HERE, "platform"))

    aapt2 = find(os.path.join(HERE, "build-tools", "**", "aapt2.exe"))
    d8 = find(os.path.join(HERE, "build-tools", "**", "d8.bat"))
    zipalign = find(os.path.join(HERE, "build-tools", "**", "zipalign.exe"))
    apksigner = find(os.path.join(HERE, "build-tools", "**", "apksigner.bat"))
    android_jar = find(os.path.join(HERE, "platform", "**", "android.jar"))
    for name, tool in (("aapt2", aapt2), ("d8", d8), ("zipalign", zipalign),
                       ("apksigner", apksigner), ("android.jar", android_jar)):
        if not tool:
            raise SystemExit("缺少 %s：请按 docs/INSTALL.md 准备 Android SDK build-tools 与 platforms" % name)
    print("aapt2:", aapt2)
    print("android.jar:", android_jar)

    # 2. mirror the sources into an ASCII-only working directory
    if os.path.isdir(WORK):
        shutil.rmtree(WORK)
    shutil.copytree(APP, os.path.join(WORK, "app"))
    out = os.path.join(WORK, "out")
    work_app = os.path.join(WORK, "app")
    res = os.path.join(work_app, "res")
    gen = os.path.join(out, "gen")
    classes = os.path.join(out, "classes")
    dexdir = os.path.join(out, "dex")
    for d in (gen, classes, dexdir):
        os.makedirs(d, exist_ok=True)

    res_zip = os.path.join(out, "res.zip")
    base_apk = os.path.join(out, "base.apk")
    manifest = os.path.join(work_app, "AndroidManifest.xml")

    # 3. resources
    run([aapt2, "compile", "--dir", res, "-o", res_zip])
    assets = os.path.join(work_app, "assets")
    link_cmd = [aapt2, "link", "-o", base_apk, "-I", android_jar, "--manifest", manifest,
                "--java", gen, "--min-sdk-version", "24", "--target-sdk-version", "26",
                "--auto-add-overlay"]
    if os.path.isdir(assets):
        link_cmd += ["-A", assets]
    link_cmd.append(res_zip)
    run(link_cmd)

    # 4. java
    java_files = glob.glob(os.path.join(work_app, "src", "**", "*.java"), recursive=True)
    java_files += glob.glob(os.path.join(gen, "**", "*.java"), recursive=True)
    javac = os.path.join(JBR, "bin", "javac.exe")
    run([javac, "-encoding", "UTF-8", "-source", "8", "-target", "8",
         "-classpath", android_jar, "-d", classes] + java_files)

    # 5. dex
    class_files = glob.glob(os.path.join(classes, "**", "*.class"), recursive=True)
    run([d8, "--lib", android_jar, "--min-api", "24", "--output", dexdir] + class_files)

    # 6. stuff classes.dex into the apk
    unsigned = os.path.join(out, "unsigned.apk")
    shutil.copyfile(base_apk, unsigned)
    with zipfile.ZipFile(unsigned, "a", zipfile.ZIP_DEFLATED) as zf:
        zf.write(os.path.join(dexdir, "classes.dex"), "classes.dex")

    aligned = os.path.join(out, "aligned.apk")
    run([zipalign, "-f", "4", unsigned, aligned])

    # 7. sign (self-signed key, generated once and kept next to the sources)
    keystore = os.path.join(HERE, "dsh-debug.keystore")
    if not os.path.exists(keystore):
        keytool = os.path.join(JBR, "bin", "keytool.exe")
        run([keytool, "-genkeypair", "-keystore", keystore, "-alias", "dsh",
             "-keyalg", "RSA", "-keysize", "2048", "-validity", "10000",
             "-storepass", "dsh123456", "-keypass", "dsh123456",
             "-dname", "CN=DSH Phone Monitor, OU=home, O=home, C=CN"])
    work_ks = os.path.join(WORK, "dsh.keystore")
    shutil.copyfile(keystore, work_ks)
    signed = os.path.join(out, "PhoneMonitor.apk")
    run([apksigner, "sign", "--ks", work_ks, "--ks-pass", "pass:dsh123456",
         "--key-pass", "pass:dsh123456", "--out", signed, aligned])
    run([apksigner, "verify", "--verbose", signed])

    # 8. keep a copy next to the sources
    os.makedirs(OUT, exist_ok=True)
    shutil.copyfile(signed, os.path.join(HERE, "PhoneMonitor.apk"))
    print("\nAPK:", os.path.join(HERE, "PhoneMonitor.apk"), os.path.getsize(signed), "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())