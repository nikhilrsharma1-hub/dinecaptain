export const IMAGE_TYPES = ["image/png", "image/jpeg", "image/webp"];

/** Shrinks a picture to at most 512 px on this device, so uploads are small and any odd file is re-drawn as a clean image. */
export async function prepareImage(file: File): Promise<{ type: string; data: string }> {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 512 / Math.max(bitmap.width, bitmap.height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d")!.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  // PNG keeps a transparent background; photos become WebP, which is much smaller.
  const type = file.type === "image/png" ? "image/png" : "image/webp";
  for (const quality of [0.9, 0.75, 0.6]) {
    const blob: Blob | null = await new Promise((done) => canvas.toBlob(done, type, quality));
    if (blob && blob.size <= 250_000) {
      const bytes = new Uint8Array(await blob.arrayBuffer());
      let bin = "";
      for (let i = 0; i < bytes.length; i += 0x8000) bin += String.fromCharCode(...bytes.subarray(i, i + 0x8000));
      return { type: blob.type || type, data: btoa(bin) };
    }
  }
  throw new Error("too_large");
}

