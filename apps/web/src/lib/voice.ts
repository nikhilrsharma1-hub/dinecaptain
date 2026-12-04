/** Voice ordering for waiters: "two paneer tikka and one butter naan" becomes order lines.
 *
 * Speech is turned into text by the browser's own speech recognition (Chrome on Android uses Google's service);
 * DineCaptain only receives the text. Matching dishes to the menu happens here, on the phone.
 */

const NUMBERS: Record<string, number> = {
  a: 1, an: 1, one: 1, two: 2, to: 2, too: 2, three: 3, four: 4, for: 4, five: 5, six: 6, seven: 7, eight: 8, nine: 9, ten: 10,
  ek: 1, do: 2, teen: 3, char: 4, chaar: 4, paanch: 5, panch: 5, chhe: 6, che: 6, saat: 7, aath: 8, nau: 9, das: 10,
  single: 1, double: 2,
};
const FILLER = new Set(["please", "plate", "plates", "of", "and", "aur", "with", "x", "times", "piece", "pieces", "order", "add", "the", "ki", "ka", "wala", "wali"]);

const norm = (s: string) => s.toLowerCase().normalize("NFKD").replace(/[^a-z0-9\s]/g, " ").replace(/\s+/g, " ").trim();

function bigrams(s: string): string[] {
  const t = ` ${s} `;
  const out: string[] = [];
  for (let i = 0; i < t.length - 1; i++) out.push(t.slice(i, i + 2));
  return out;
}

/** Dice similarity on letter pairs: tolerant of small mis-hearings ("panir tika" ~ "paneer tikka"). */
export function similarity(a: string, b: string): number {
  const x = bigrams(norm(a)), y = bigrams(norm(b));
  if (!x.length || !y.length) return 0;
  const counts = new Map<string, number>();
  for (const g of x) counts.set(g, (counts.get(g) ?? 0) + 1);
  let hit = 0;
  for (const g of y) { const n = counts.get(g) ?? 0; if (n > 0) { hit++; counts.set(g, n - 1); } }
  return (2 * hit) / (x.length + y.length);
}

export interface Heard<T> { item: T; qty: number; said: string }

/** Splits what was said into "quantity + dish" pieces and finds each dish on the menu. */
export function parseOrder<T extends { name: string }>(text: string, menu: T[], threshold = 0.55): { lines: Heard<T>[]; missed: string[] } {
  const words = norm(text).split(" ").filter(Boolean);
  // Start a new piece at every number word or digit, and at "and"/"aur"/commas (already removed as spaces).
  const pieces: { qty: number; words: string[] }[] = [];
  let cur: { qty: number; words: string[] } | null = null;
  for (const w of words) {
    const n = /^\d+$/.test(w) ? Number(w) : NUMBERS[w];
    if (n !== undefined && !(w === "a" && cur && cur.words.length === 0)) {
      if (cur && cur.words.length) pieces.push(cur);
      cur = { qty: Math.max(1, Math.min(20, n)), words: [] };
    } else if (w === "and" || w === "aur") {
      if (cur && cur.words.length) { pieces.push(cur); cur = null; }
    } else if (!FILLER.has(w)) {
      (cur ??= { qty: 1, words: [] }).words.push(w);
    }
  }
  if (cur && cur.words.length) pieces.push(cur);

  const lines: Heard<T>[] = [];
  const missed: string[] = [];
  for (const p of pieces) {
    const said = p.words.join(" ");
    let best: T | null = null, score = 0;
    for (const item of menu) {
      const s = Math.max(similarity(said, item.name), norm(item.name).includes(said) && said.length >= 4 ? 0.8 : 0);
      if (s > score) { score = s; best = item; }
    }
    if (best && score >= threshold) {
      const same = lines.find((l) => l.item === best);
      if (same) same.qty = Math.min(20, same.qty + p.qty); else lines.push({ item: best, qty: p.qty, said });
    } else missed.push(said);
  }
  return { lines, missed };
}

type Recognition = { lang: string; interimResults: boolean; maxAlternatives: number; start: () => void; stop: () => void;
  onresult: ((e: { results: { 0: { transcript: string } }[] }) => void) | null; onerror: ((e: { error: string }) => void) | null; onend: (() => void) | null };

export function speechSupported(): boolean {
  return typeof window !== "undefined" && ("SpeechRecognition" in window || "webkitSpeechRecognition" in window);
}

/** Listens once and returns what was said (Indian English, which also catches common Hindi dish names). */
export function listenOnce(): { result: Promise<string>; stop: () => void } {
  const W = window as unknown as { SpeechRecognition?: new () => Recognition; webkitSpeechRecognition?: new () => Recognition };
  const Ctor = W.SpeechRecognition ?? W.webkitSpeechRecognition;
  if (!Ctor) return { result: Promise.reject(new Error("unsupported")), stop: () => {} };
  const r = new Ctor();
  r.lang = "en-IN"; r.interimResults = false; r.maxAlternatives = 1;
  const result = new Promise<string>((resolve, reject) => {
    let said = "";
    r.onresult = (e) => { said = Array.from(e.results).map((x) => x[0].transcript).join(" "); };
    r.onerror = (e) => reject(new Error(e.error));
    r.onend = () => resolve(said);
  });
  r.start();
  return { result, stop: () => r.stop() };
}
