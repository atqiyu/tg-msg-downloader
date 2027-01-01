#!/usr/bin/env bash
# Rebuild the prebuilt arm64 helper binaries in app/src/main/jniLibs/arm64-v8a.
# Requires: bash, git, make, curl, python3, Android NDK r29+ (NDK r28+ also works
# with 16 KB page alignment), and Linux/macOS (the talloc waf cross build uses
# /bin/sh and is not supported from plain Windows Git Bash without extra setup).
set -euo pipefail

HERE="$(cd "$(dirname "$0")" && pwd)"
ANDROID_DIR="$(cd "$HERE/.." && pwd)"
JNI_DIR="$ANDROID_DIR/app/src/main/jniLibs/arm64-v8a"
WORK_DIR="$ANDROID_DIR/build/native-proot"
API=29
ARCH=aarch64

: "${ANDROID_NDK_HOME:?Set ANDROID_NDK_HOME to an installed Android NDK (r29 tested)}"
HOST_TAG="linux-x86_64"
if [ "$(uname -s)" = "Darwin" ]; then HOST_TAG="darwin-x86_64"; fi
TOOLCHAIN="$ANDROID_NDK_HOME/toolchains/llvm/prebuilt/$HOST_TAG/bin"
if [ ! -d "$TOOLCHAIN" ]; then
  echo "NDK toolchain not found: $TOOLCHAIN" >&2
  exit 1
fi
export PATH="$TOOLCHAIN:$PATH"
CC="${ARCH}-linux-android${API}-clang"

PROOT_COMMIT="38186ea7fbdd3b2dafdac8c60d441b4933694109"
TALLOC_VERSION="2.6.0"
TALLOC_URL="https://www.samba.org/ftp/talloc/talloc-${TALLOC_VERSION}.tar.gz"
TALLOC_SHA256="26e4cfaaf37ef924b453079fcc08ef5deb612caf6579b11fe29ebedd6f60d93d"

rm -rf "$WORK_DIR"
mkdir -p "$WORK_DIR"
cd "$WORK_DIR"

echo "==> Fetching talloc ${TALLOC_VERSION}"
curl -fsSL --retry 3 -o "talloc-${TALLOC_VERSION}.tar.gz" "$TALLOC_URL"
echo "${TALLOC_SHA256}  talloc-${TALLOC_VERSION}.tar.gz" | sha256sum -c -
mkdir talloc && tar -xzf "talloc-${TALLOC_VERSION}.tar.gz" -C talloc --strip-components=1
cd talloc
cat > cross-answers.txt <<'EOF'
Checking uname sysname type: "Linux"
Checking uname machine type: "dontcare"
Checking uname release type: "dontcare"
Checking uname version type: "dontcare"
Checking simple C program: OK
building library support: OK
Checking for large file support: OK
Checking for -D_FILE_OFFSET_BITS=64: OK
Checking for WORDS_BIGENDIAN: OK
Checking for C99 vsnprintf: OK
Checking for HAVE_SECURE_MKSTEMP: OK
rpath library support: OK
-Wl,--version-script support: FAIL
Checking correct behavior of strtoll: OK
Checking correct behavior of strptime: OK
Checking for HAVE_IFACE_GETIFADDRS: FAIL
Checking for HAVE_IFACE_IFCONF: FAIL
Checking for HAVE_IFACE_IFREQ: FAIL
Checking getconf LFS_CFLAGS: FAIL
Checking for large file support without additional flags: OK
Checking for working strptime: OK
Checking for HAVE_SHARED_MMAP: OK
Checking for HAVE_MREMAP: OK
Checking for HAVE_INCOHERENT_MMAP: OK
Checking getconf large file support flags work: OK
Checking for declaration of getpwent_r: FAIL
Checking for declaration of getgrent_r: FAIL
Checking for declaration of getpwent_r (as enum): FAIL
Checking for declaration of getgrent_r (as enum): FAIL
Checking for XSI (rather than GNU) prototype for strerror_r: FAIL
Checking for member __ss_family in struct sockaddr_storage: FAIL
Checking for member sa_len in struct sockaddr: FAIL
Checking for member sin_len in struct sockaddr_in: FAIL
Checking for member sin6_len in struct sockaddr_in6: FAIL
Checking for HAVE_IFACE_AIX: FAIL
EOF
PYTHON=python3 CC="$CC" AR=llvm-ar RANLIB=llvm-ranlib STRIP=llvm-strip \
  ./configure --disable-rpath --disable-python --cross-compile \
  --cross-answers="$PWD/cross-answers.txt"
PYTHONHASHSEED=1 WAF_MAKE=1 python3 buildtools/bin/waf build -j 4
TALLOC_OBJ="$(find bin/default -name 'talloc.c.*.o' | head -1)"
REPLACE_OBJ="$(find bin/default/lib/replace -name 'replace.c.*.o' | head -1)"
REPLACE_EMPTY_OBJ="$(find bin/default/lib/replace -name 'replace.empty.c.*.o' | head -1)"
CLOSEFROM_OBJ="$(find bin/default/lib/replace -name 'closefrom.c.*.o' | head -1)"
mkdir -p "$WORK_DIR/talloc-out/include" "$WORK_DIR/talloc-out/lib"
cp talloc.h "$WORK_DIR/talloc-out/include/"
llvm-ar rcu "$WORK_DIR/talloc-out/lib/libtalloc.a" \
  "$TALLOC_OBJ" "$REPLACE_OBJ" ${REPLACE_EMPTY_OBJ:+$REPLACE_EMPTY_OBJ} ${CLOSEFROM_OBJ:+$CLOSEFROM_OBJ}

cd "$WORK_DIR"
echo "==> Fetching termux/proot ${PROOT_COMMIT}"
git clone https://github.com/termux/proot.git proot-src
cd proot-src
git checkout "$PROOT_COMMIT"
mkdir -p "$WORK_DIR/tools"
for tool in readelf objcopy objdump strip; do
  printf '#!/bin/sh\nexec llvm-%s "$@"\n' "$tool" > "$WORK_DIR/tools/$tool"
  chmod +x "$WORK_DIR/tools/$tool"
done
export PATH="$WORK_DIR/tools:$PATH"
COMMON_CPPFLAGS="-D_FILE_OFFSET_BITS=64 -D_GNU_SOURCE -I. -I$WORK_DIR/talloc-out/include -DARG_MAX=131072 -DVERSION=\\\"5.1.107.107\\\""
COMMON_LDFLAGS="-L$WORK_DIR/talloc-out/lib -ltalloc -Wl,-z,noexecstack"
make -C src build.h CC="$CC" LD="$CC" STRIP=llvm-strip OBJCOPY=llvm-objcopy \
  OBJDUMP=llvm-objdump AR=llvm-ar CPPFLAGS="$COMMON_CPPFLAGS" LDFLAGS="$COMMON_LDFLAGS" \
  PROOT_UNBUNDLE_LOADER=/nonexistent/proot
make -C src -j1 proot CC="$CC" LD="$CC" STRIP=llvm-strip OBJCOPY=llvm-objcopy \
  OBJDUMP=llvm-objdump AR=llvm-ar CPPFLAGS="$COMMON_CPPFLAGS" LDFLAGS="$COMMON_LDFLAGS" \
  PROOT_UNBUNDLE_LOADER=/nonexistent/proot

mkdir -p "$JNI_DIR"
llvm-strip -o "$JNI_DIR/libproot_exec.so" src/proot
llvm-strip -o "$JNI_DIR/libproot_loader.so" src/loader/loader
mkdir -p "$ANDROID_DIR/licenses"
cp COPYING "$ANDROID_DIR/licenses/proot-COPYING"

echo "==> Building PDEATHSIG launcher"
"$CC" -O2 -fPIE -pie -Wl,-z,noexecstack -Wl,--build-id=none -s \
  -o "$JNI_DIR/libtgmsg_launcher.so" "$ANDROID_DIR/native/launcher.c"

echo "==> Done"
ls -lh "$JNI_DIR"
echo "proot is GPL-2.0-or-later; source: https://github.com/termux/proot @ $PROOT_COMMIT"
