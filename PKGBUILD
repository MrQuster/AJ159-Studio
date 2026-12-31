pkgname=aj159-studio
pkgver=0.3.0
pkgrel=1
pkgdesc='Native Linux AJ159 Apex mouse settings and dock tools (no firmware flashing)'
arch=('x86_64')
url='https://github.com/MrQuster/AJ159-Studio'
license=('MIT')
depends=('glibc' 'gcc-libs' 'gtk3' 'python' 'python-gobject' 'python-pillow' 'systemd-libs' 'polkit' 'pacman')
makedepends=('cargo')
options=('!debug')
source=()
build() {
  cd "$startdir/backend"
  cargo build --release --locked --offline
}
check() {
  cd "$startdir"
  cargo test --manifest-path backend/Cargo.toml --locked --offline
  for dir in dock updater ui; do
    python -B -m unittest discover -s "$dir" -p 'test_*.py'
  done
}
package() {
  cd "$startdir"
  python -I packaging/install-tree.py --src "$startdir" --dest "$pkgdir" --binary backend/target/release/aj159ctl
}
