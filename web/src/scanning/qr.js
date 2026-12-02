const TOKEN = /^[a-zA-Z0-9_-]{20,128}$/;

export function extractToken(scannedText) {
  if (typeof scannedText !== 'string') return null;
  const text = scannedText.trim();
  if (!text) return null;
  const cut = text.lastIndexOf('/');
  const token = cut === -1 ? text : text.slice(cut + 1);
  return TOKEN.test(token) ? token : null;
}

export function isBarcodeDetectorSupported() {
  return typeof window !== 'undefined' && typeof window.BarcodeDetector !== 'undefined';
}

export async function detectOnce(video) {
  if (!isBarcodeDetectorSupported()) return null;
  const detector = new window.BarcodeDetector({ formats: ['qr_code'] });
  const codes = await detector.detect(video);
  if (!codes || codes.length === 0) return null;
  return codes[0].rawValue || null;
}

export async function createFallbackScanner(elementId, onToken) {
  const { Html5Qrcode } = await import('html5-qrcode');
  const scanner = new Html5Qrcode(elementId);
  let running = false;
  return {
    async start() {
      await scanner.start(
        { facingMode: 'environment' },
        { fps: 10, qrbox: 250 },
        (text) => onToken(text),
        () => {},
      );
      running = true;
    },
    async stop() {
      if (!running) return;
      running = false;
      try {
        await scanner.stop();
        scanner.clear();
      } catch {
        // camera already gone; nothing to release
      }
    },
  };
}
