# Audio Wall

Linux X11 masaüstünde seçtiğiniz monitörlerin kenarlarında müziğin ritmine göre dalgalanan, Spotify / MPRIS albüm kapağı renklerini canlı alan açık kaynak **GLSL kenar ışığı** ve senkronize şarkı sözlü **Müzik Modu** uygulaması.

## Özellikler

- **Spotify API gerektirmez:** Doğrudan PipeWire / PulseAudio `.monitor` hattından düşük gecikmeli FFT analizi yapar.
- **Albüm kapağı renk uyumu:** `playerctl` (MPRIS) ile çalan şarkının kapağından canlı 3 ton çıkarır; siyah-beyaz kapaklarda varsayılan neon palete döner.
- **Müzik Modu (`--music`, v0.2.1):**
  - `LRCLIB` (`lrclib.net`) üzerinden senkronize (`.lrc`) şarkı sözü çekme ve yerel önbellek (`~/.cache/audio-wall/lyrics/`)
  - Aktif satırda büyüme, soldan sağa yumuşak ışık dolumu, odak dışı satırlarda bulanıklık ve otomatik kaydırma
  - Söz satırına tıklayarak şarkının o saniyesine atlama (`seek`)
  - Albüm kapağından akan renkli arka plan ve pencere çerçevesini saran ritme duyarlı kenar ışığı
  - Tek tuşla **Büyük Panel** / **Mini Pop-up** (her zaman üstte) geçişi ve oynatma kontrolleri
- **Görsel ayarlar penceresi (`Audio Wall Ayarları`):** Monitör seçimi, mod geçişi, kenar kalınlığı, renk paleti, ses hassasiyeti, otomatik başlatma ve Müzik Modu başlatma düğmesi.
- **Çoklu monitör desteği:** Tüm bağlı monitörlerde veya yalnızca seçilen monitörlerde senkron çalışır.
- **Üç masaüstü modu:** `desktop` (şeffaf duvar kağıdı), `overlay` (tıklama geçiren Ambilight), `window` (test penceresi).
- **Akıllı uyku modu:** Sessizlikte belirlenen süreden sonra kare hızını düşürür.

## Gereksinimler (Linux Mint / Ubuntu / Debian - X11)

- X11 oturumu ve açık pencere kompozisyonu
- Python 3.11+
- Sistem paketleri: `pulseaudio-utils`, `playerctl`, `python3-venv`, `python3-tk`, `python3-gi`, `gir1.2-gtk-3.0`, `gir1.2-webkit2-4.1` (veya `gir1.2-webkit2-4.0`), `libgl1`, `libglfw3`, `x11-utils`

## Kurulum

### Tek komutla kurulum (Önerilen)

```bash
chmod +x install.sh
./install.sh --autostart
```

### `.deb` paketi ile kurulum

Releases sayfasındaki `audio-wall_0.2.1_all.deb` dosyasını indirip çift tıklayabilir veya terminalde kurabilirsiniz (ilk kurulumda Python bağımlılıkları için internet bağlantısı gerekir):

```bash
sudo apt install ./audio-wall_0.2.1_all.deb
```

Kendi `.deb` paketinizi üretmek için:

```bash
./scripts/build_deb.sh
```

## Kullanım

Kurulumdan sonra **Uygulama Menüsü → Audio Wall**, **Audio Wall Ayarları** veya **Audio Wall Müzik Modu** üzerinden çalıştırabilirsiniz.

```bash
audio-wall                      # config.toml modunda başlatır
audio-wall --music              # Müzik Modu penceresini açar (büyük panel)
audio-wall --music --music-mode mini  # Müzik Modu'nu mini pop-up olarak açar
audio-wall --settings           # Görsel ayarlar penceresini açar
audio-wall --list-monitors      # Algılanan monitörleri listeler
audio-wall --mode desktop       # Şeffaf duvar kağıdı modu
audio-wall --mode overlay       # Pencereler üstü Ambilight modu
audio-wall --mode window        # Test penceresi
audio-wall --status             # Çalışma durumunu gösterir
audio-wall --config             # config.toml dosyasını açar
audio-wall --stop               # Çalışan kenar ışığı örneğini durdurur
audio-wall --version            # Sürüm bilgisini gösterir
```

## Kaldırma

```bash
./uninstall.sh         # Ayar dosyasını koruyarak kaldırır
./uninstall.sh --purge # Ayar dosyalarıyla birlikte kaldırır
```

(`.deb` ile kurduysanız: `sudo apt remove audio-wall`)

## Lisans

[MIT](LICENSE) © 2026 Nuri Baran İbiş
