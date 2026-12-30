import { useMutation, useQueryClient } from '@tanstack/react-query';
import { Camera, CameraOff, Keyboard, Upload } from 'lucide-react';
import { useCallback, useEffect, useRef, useState } from 'react';
import { Link } from 'react-router-dom';
import { decodeBarcodeImage, resolveScan } from '../api/identifiers';
import { StatusBadge } from '../components/StatusBadge';
import { useAuth } from '../context/AuthContext';
import type { ScanResolveResponse, ScanSource } from '../types/identifiers';

const SUPPRESS_WINDOW_MS = 3500;

export function ScanMaterialPage() {
  const { auth } = useAuth();
  const orgId = auth?.active_organization?.org_id ?? 'none';
  const qc = useQueryClient();
  const [manualValue, setManualValue] = useState('');
  const [usbValue, setUsbValue] = useState('');
  const [cameraActive, setCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [result, setResult] = useState<ScanResolveResponse | null>(null);
  const [lastImageInfo, setLastImageInfo] = useState<string | null>(null);

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const controlsRef = useRef<{ stop: () => void } | null>(null);
  const lastScanRef = useRef<{ text: string; ts: number }>({ text: '', ts: 0 });
  const mountedRef = useRef(true);
  const cameraSessionRef = useRef(0);

  const stopCamera = useCallback(() => {
    cameraSessionRef.current += 1;
    try {
      controlsRef.current?.stop();
    } catch {
      /* ignore stop errors */
    }
    controlsRef.current = null;
    const video = videoRef.current;
    if (video && video.srcObject instanceof MediaStream) {
      video.srcObject.getTracks().forEach((t) => t.stop());
      video.srcObject = null;
    }
    setCameraActive(false);
  }, []);

  useEffect(() => {
    mountedRef.current = true;
    return () => {
      mountedRef.current = false;
      stopCamera();
    };
  }, [stopCamera]);

  const resolveMut = useMutation({
    mutationFn: ({ raw, source }: { raw: string; source: ScanSource }) =>
      resolveScan(raw, source),
    onSuccess: async (data) => {
      setErrorMsg(null);
      setResult(data);
      await qc.invalidateQueries({ queryKey: ['scan-history', orgId] });
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : 'Unable to resolve identifier.');
    },
  });

  const handleDecoded = useCallback(
    (text: string, source: ScanSource) => {
      const cleaned = text.trim();
      if (!cleaned) return;
      const now = Date.now();
      if (
        lastScanRef.current.text === cleaned &&
        now - lastScanRef.current.ts < SUPPRESS_WINDOW_MS
      ) {
        return;
      }
      lastScanRef.current = { text: cleaned, ts: now };
      resolveMut.mutate({ raw: cleaned, source });
    },
    [resolveMut],
  );

  const startCamera = async () => {
    setCameraError(null);
    setErrorMsg(null);
    if (!navigator.mediaDevices?.getUserMedia) {
      setCameraError(
        'Camera access is unavailable in this browser context. ' +
          'Mobile browsers require HTTPS (or localhost) for camera permissions. ' +
          'Use USB scanner, manual entry, or image upload instead.',
      );
      return;
    }
    const sessionId = ++cameraSessionRef.current;
    try {
      const { BrowserMultiFormatReader } = await import('@zxing/browser');
      if (!mountedRef.current || sessionId !== cameraSessionRef.current) return;
      const reader = new BrowserMultiFormatReader();
      setCameraActive(true);
      const video = videoRef.current;
      if (!video) {
        stopCamera();
        return;
      }

      const controls = await reader.decodeFromConstraints(
        { video: { facingMode: { ideal: 'environment' } }, audio: false },
        video,
        (res) => {
          if (res && mountedRef.current && sessionId === cameraSessionRef.current) {
            handleDecoded(res.getText(), 'CAMERA');
          }
        },
      );
      if (!mountedRef.current || sessionId !== cameraSessionRef.current) {
        controls.stop();
        return;
      }
      controlsRef.current = controls;
    } catch (err) {
      stopCamera();
      const msg = err instanceof Error ? err.message : 'Unable to start camera stream.';
      setCameraError(
        `${msg} Ensure camera permission is granted and you are using HTTPS on mobile.`,
      );
    }
  };

  const handleImageUpload = async (file: File | null) => {
    if (!file) return;
    setErrorMsg(null);
    setLastImageInfo(`Decoding ${file.name}…`);
    try {
      // Try fast local server zxing-cpp decoder (handles both QR & Data Matrix ECC200 cleanly)
      const res = await decodeBarcodeImage(file);
      if (res.count > 0 && res.results[0]) {
        const hit = res.results[0];
        setLastImageInfo(`Decoded ${hit.format}: ${hit.text}`);
        handleDecoded(hit.text, 'IMAGE_UPLOAD');
        return;
      }
      setLastImageInfo('No QR or Data Matrix symbol detected in uploaded image.');
    } catch (err) {
      setLastImageInfo(null);
      setErrorMsg(err instanceof Error ? err.message : 'Image decoding failed.');
    }
  };

  const target = result?.resolved_target ?? null;
  const targetType = typeof target?.target_type === 'string' ? target.target_type : null;
  const targetId = typeof target?.target_id === 'string' ? target.target_id : null;
  const targetCode = typeof target?.code === 'string' ? target.code : null;

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-bold text-navy">Scan Material Identifier</h1>
        <p className="mt-0.5 text-xs text-ink-muted">
          Supports mobile rear camera, webcam, USB keyboard scanner, manual entry, and QR / Data Matrix
          image upload. Scanning never automatically mutates inventory or navigates to untrusted links.
        </p>
      </div>

      <div className="grid gap-5 lg:grid-cols-2">
        {/* Left: Camera + Upload */}
        <section className="space-y-4 rounded border border-steel-line bg-white p-4">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-bold text-navy">Camera Scanner</h2>
            {cameraActive ? (
              <button
                type="button"
                onClick={stopCamera}
                className="inline-flex items-center gap-1.5 rounded bg-red-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-red-800"
              >
                <CameraOff className="h-3.5 w-3.5" />
                Stop Camera
              </button>
            ) : (
              <button
                type="button"
                onClick={startCamera}
                className="inline-flex items-center gap-1.5 rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
              >
                <Camera className="h-3.5 w-3.5" />
                Start Camera
              </button>
            )}
          </div>

          <div className="relative flex min-h-[220px] items-center justify-center overflow-hidden rounded border border-steel-line bg-[#0f172a]">
            <video
              ref={videoRef}
              className={`h-full max-h-[300px] w-full object-cover ${cameraActive ? '' : 'hidden'}`}
              muted
              playsInline
              autoPlay
            />
            {!cameraActive && (
              <p className="px-4 text-center text-xs text-slate-300">
                Camera is stopped. Click <strong>Start Camera</strong> to scan QR or Data Matrix labels.
              </p>
            )}
          </div>

          {cameraError && (
            <div className="rounded border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900" role="alert">
              {cameraError}
            </div>
          )}

          <div className="border-t border-steel-line pt-3">
            <label className="flex cursor-pointer items-center gap-2 text-xs font-semibold text-navy">
              <Upload className="h-4 w-4" />
              <span>Upload Label Photo / PNG / JPG (QR or Data Matrix)</span>
              <input
                type="file"
                accept="image/*"
                className="sr-only"
                onChange={(e) => handleImageUpload(e.target.files?.[0] ?? null)}
              />
            </label>
            {lastImageInfo && <p className="mt-1.5 text-xs text-ink-muted">{lastImageInfo}</p>}
          </div>
        </section>

        {/* Right: USB Keyboard Scanner + Manual Entry */}
        <section className="space-y-4 rounded border border-steel-line bg-white p-4">
          <div className="space-y-2">
            <h2 className="flex items-center gap-1.5 text-sm font-bold text-navy">
              <Keyboard className="h-4 w-4" />
              USB Handheld Scanner Input
            </h2>
            <p className="text-xs text-ink-muted">
              Focus this box and squeeze the scanner trigger. Press Enter to resolve automatically.
            </p>
            <form
              onSubmit={(e) => {
                e.preventDefault();
                handleDecoded(usbValue, 'USB_SCANNER');
                setUsbValue('');
              }}
            >
              <input
                type="text"
                value={usbValue}
                onChange={(e) => setUsbValue(e.target.value)}
                placeholder="Ready for USB barcode input…"
                className="w-full rounded border border-steel-strong px-3 py-2 font-mono text-xs focus:border-accent focus:outline-none"
                aria-label="USB scanner input"
              />
            </form>
          </div>

          <div className="border-t border-steel-line pt-4">
            <h2 className="text-sm font-bold text-navy">Manual Code Entry</h2>
            <form
              className="mt-2 flex gap-2"
              onSubmit={(e) => {
                e.preventDefault();
                handleDecoded(manualValue, 'MANUAL');
              }}
            >
              <input
                type="text"
                value={manualValue}
                onChange={(e) => setManualValue(e.target.value)}
                placeholder="e.g. IDN-000001 or TRACEROOT://MATERIAL/MAT-000001"
                className="flex-1 rounded border border-steel-strong px-3 py-2 font-mono text-xs focus:border-accent focus:outline-none"
                aria-label="Manual identifier entry"
              />
              <button
                type="submit"
                disabled={resolveMut.isPending}
                className="rounded bg-accent px-4 py-2 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-50"
              >
                {resolveMut.isPending ? 'Checking…' : 'Resolve'}
              </button>
            </form>
          </div>

          {errorMsg && (
            <div className="rounded border border-red-300 bg-red-50 p-2.5 text-xs text-red-900" role="alert">
              {errorMsg}
            </div>
          )}
        </section>
      </div>

      {/* Resolution Result Panel */}
      {result && (
        <section className="rounded border border-steel-line bg-white p-4">
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-steel-line pb-3">
            <div className="flex items-center gap-2">
              <h2 className="text-sm font-bold text-navy">Scan Result</h2>
              <StatusBadge
                tone={
                  result.scan_result === 'VALID'
                    ? 'ok'
                    : result.scan_result === 'REVOKED' || result.scan_result === 'UNKNOWN'
                      ? 'err'
                      : 'warn'
                }
              >
                {result.scan_result}
              </StatusBadge>
              {result.is_anomaly_flagged && <StatusBadge tone="err">ANOMALY FLAGGED</StatusBadge>}
            </div>
            <span className="font-mono text-[11px] text-ink-muted">Event: {result.scan_event_id}</span>
          </div>

          <p className="mt-2 text-xs text-ink">{result.message}</p>

          {result.warnings.length > 0 && (
            <ul className="mt-2 space-y-1 rounded border border-amber-300 bg-amber-50 p-2.5 text-xs text-amber-900">
              {result.warnings.map((w) => (
                <li key={w}>• {w}</li>
              ))}
            </ul>
          )}

          {target && (
            <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
              <div className="rounded bg-steel/40 p-2.5">
                <div className="text-[10px] font-semibold uppercase text-ink-muted">Target</div>
                <div className="font-mono text-xs font-bold text-navy">{targetCode ?? targetType}</div>
              </div>
              {typeof target.batch_code === 'string' && (
                <div className="rounded bg-steel/40 p-2.5">
                  <div className="text-[10px] font-semibold uppercase text-ink-muted">Batch / Heat</div>
                  <div className="font-mono text-xs text-navy">
                    {target.batch_code} / {String(target.heat_number ?? '—')}
                  </div>
                </div>
              )}
              {typeof target.grade_name === 'string' && (
                <div className="rounded bg-steel/40 p-2.5">
                  <div className="text-[10px] font-semibold uppercase text-ink-muted">Grade</div>
                  <div className="text-xs font-semibold text-navy">{target.grade_name}</div>
                </div>
              )}
              {typeof target.quality_disposition === 'string' && (
                <div className="rounded bg-steel/40 p-2.5">
                  <div className="text-[10px] font-semibold uppercase text-ink-muted">Effective Quality</div>
                  <div className="text-xs font-semibold text-navy">{target.quality_disposition}</div>
                </div>
              )}
            </div>
          )}

          {targetType === 'MATERIAL_ITEM' && targetId && (
            <div className="mt-4 flex flex-wrap gap-2">
              <Link
                to={`/inventory/items/${targetId}`}
                className="rounded bg-navy px-3 py-1.5 text-xs font-semibold text-white hover:bg-navy-hover"
              >
                Open Material Record
              </Link>
              <Link
                to={`/traceability?rootType=MATERIAL_ITEM&rootId=${targetId}&direction=both`}
                className="rounded border border-steel-strong px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel"
              >
                Open Traceability Explorer
              </Link>
              <Link
                to={`/quality/inspect?itemId=${targetId}`}
                className="rounded border border-steel-strong px-3 py-1.5 text-xs font-semibold text-navy hover:bg-steel"
              >
                Record Quality Inspection
              </Link>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
