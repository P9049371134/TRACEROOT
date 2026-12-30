# Mobile Scanning & Factory LAN Readiness

## iPhone / Mobile Browser Camera Requirement

Modern mobile browsers (including **Safari on iPhone 15 Plus / iOS**) block `navigator.mediaDevices.getUserMedia()` on plain HTTP LAN addresses (`http://192.168.x.x:8080`). Camera scanning works only over:

1. `http://localhost` / `http://127.0.0.1` (on the host machine), or
2. **HTTPS** with a certificate trusted by the device on your factory LAN.

TRACEROOT keeps `localhost` HTTP binding as the safe development default and does **not** automatically alter macOS firewall settings, install root certificates, or open public tunnels.

## Recommended Shop-Floor Options

1. **USB Handheld 2D Scanner** (fastest, works over HTTP or HTTPS — focus the USB scanner box on `/identify/scan`).
2. **Image Upload** (take a label photo on your phone and upload it on `/identify/scan`; decoded locally on the backend via `zxing-cpp`).
3. **Manual Entry** (type `IDN-000001` or legacy `TRACEROOT://MATERIAL/...`).
4. **HTTPS LAN Reverse Proxy (Production):** Terminate TLS with Caddy / Nginx using your factory's internal CA or owned domain, keeping PostgreSQL (`5432`) strictly private on the internal Docker network.
