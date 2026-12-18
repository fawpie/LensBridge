<p align="center">
  <img src="assets/lensbridge.png" alt="LensBridge Logo" width="112" />
</p>

<h1 align="center">LensBridge</h1>

<p align="center">
  <strong>Android telefonunuzu düşük gecikmeli, stüdyo kalitesinde bir Windows 11 web kamerasına dönüştürün.</strong><br/>
  Turn your Android phone into a low-latency, studio-grade Windows 11 virtual webcam.
</p>

<p align="center">
  <img alt="Platform" src="https://img.shields.io/badge/Platform-Windows%2011%20%7C%20Android%208%2B-18181b?style=flat-square" />
  <img alt="Virtual Camera" src="https://img.shields.io/badge/Virtual%20Camera-Native%20MF%20%2B%20DirectShow-18181b?style=flat-square" />
  <img alt="License" src="https://img.shields.io/badge/License-MIT-18181b?style=flat-square" />
</p>

---

## Özellikler / Features

- **Yerel Windows 11 Sanal Kamera (`LensBridge Virtual Camera`)** — Windows 11 `MFCreateVirtualCamera` COM sürücüsü ile **Windows Kamera, WhatsApp, Microsoft Teams, Zoom, Discord, Google Meet, Chrome, Edge, OBS Studio, CapCut ve VLC** dahil hem Media Foundation hem DirectShow uygulamalarının tamamında doğrudan çalışır. Ek 3. parti sürücü veya OBS Studio gerektirmez.
- **Tam Donanım Kontrolü** — Telefonunuzdaki tüm açık lensleri (Arka Ana, Ön Kamera, destekleyen cihazlarda Ultra Geniş / Telefoto), gerçek desteklenen çözünürlükleri (**4K UHD'ye kadar**) ve **FPS** seçeneklerini dinamik olarak listeler ve anında değiştirir.
- **Sıfır Kopyalı H.264 Akış** — Android `Camera2` → donanım `MediaCodec` (`InputSurface`) → USB (ADB) veya Wi-Fi TCP → PC FFmpeg (`PyAV`) çözme hattı ile düşük gecikme ve yüksek bit hızı (2–30 Mbps).
- **Gerçek Zamanlı Görüntü İşleme (Renk & Ton)** — **Parlaklık, Kontrast, Doygunluk, Gama/Pozlama, Keskinlik ve Renk Sıcaklığı** ayarları; döndürme (`0°/90°/180°/270°`), ayna modu, donanım zoom, flaş (el feneri) ve tıklayarak otomatik odaklama (AF).
- **Sistem Tepsisi & Arka Plan Modu** — Pencereyi kapatınca/küçültünce sistem tepsisine alınarak arka planda düşük CPU kullanımıyla yayına devam eder. Windows başlangıcında otomatik başlatma ve bağlantı kopunca otomatik yeniden bağlanma destekler.
- **Tek Kurulum, Sıfır Bağımlılık** — Windows kurulum `.exe` dosyası Python/Qt/FFmpeg çalışma zamanını, **dahili `adb.exe`** aracını, **yerel Windows 11 Sanal Kamera sürücüsünü** ve **Android APK** dosyasını hazır olarak içerir.

---

## Kurulum / Installation

[Releases](https://github.com/fawpie/LensBridge/releases) sayfasından son sürümü indirin:

1. **Windows PC**: `LensBridge-Setup-v1.0.0.exe` dosyasını çalıştırın (kurulum sihirbazı `LensBridge Virtual Camera` sürücüsünü otomatik kaydeder).
2. **Android Telefon**:
   - İster `LensBridge-v1.0.0.apk` dosyasını telefonunuza indirip kurun,
   - İster telefonunuzu USB Hata Ayıklama açık şekilde PC'ye bağlayıp **LensBridge Studio** içindeki **`APK Kur`** butonuna tıklayın.
3. **Bağlanın**: `LensBridge` içinde **Bağlan** butonuna basın. Diğer uygulamalarda (Discord, Zoom, WhatsApp, Teams, OBS, Chrome, Windows Kamera) kamera olarak **`LensBridge Virtual Camera`** seçin.

---

## Mimari / Architecture

```text
Android (Kotlin + Jetpack Compose + Camera2 + MediaCodec H.264)
   │  TCP Framed Binary Protocol (USB via bundled ADB forward or Wi-Fi LAN, port 19847)
   ▼
Windows Desktop (Python + PySide6 + PyAV H.264 + OpenCV LUT FX)
   │  File-backed Triple-Buffered NV12 Ring (C:\ProgramData\LensBridge\frame.shm)
   ▼
Native C++ COM Virtual Camera (LensBridgeMFSource.dll via Windows 11 MFCreateVirtualCamera)
   │  Windows Camera FrameServer (Media Foundation + DirectShow bridge, auto NV12 scaling)
   ▼
Zoom · Discord · WhatsApp · Teams · OBS Studio · Chrome · Edge · Windows Camera · CapCut
```

---

## Kaynaktan Derleme / Building from Source

### 1. Native Windows 11 Sanal Kamera Sürücüsü (`LensBridgeMFSource.dll`)
```powershell
powershell -ExecutionPolicy Bypass -File pc\vcam_mf\build_and_register.ps1
```

### 2. Android APK
```powershell
cd android
.\gradlew.bat assembleRelease
```

### 3. Windows Kurulum Paketi (`LensBridge-Setup-v1.0.0.exe`)
```powershell
powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1
```

---

## Lisans / License

[MIT License](LICENSE)
