/**
 * Shrinks a photo on the phone before it is uploaded.
 *
 * A phone photo is 3 to 12 MB: on a slow mobile connection that is minutes of
 * uploading, and every reader downloads it again. Drawn again at no more than
 * MAX_SIDE pixels on its long edge it is a few hundred KB. Drawing it again
 * also leaves its EXIF block behind, with the position where it was taken (the
 * server removes that too, for uploads that do not come from this app).
 *
 * Animated GIFs are sent as they are (a canvas keeps only the first frame).
 * When the browser cannot decode the file here, the original is sent and the
 * server decides.
 */
export const MAX_SIDE = 1600;
const QUALITY = 0.82;

export async function shrinkPhoto(file: File, maxSide = MAX_SIDE): Promise<File> {
  if (file.type === 'image/gif' || typeof createImageBitmap !== 'function' || typeof document === 'undefined') return file;
  let bitmap: ImageBitmap;
  try {
    bitmap = await createImageBitmap(file, { imageOrientation: 'from-image' });
  } catch {
    return file;
  }
  try {
    const scale = Math.min(1, maxSide / Math.max(bitmap.width, bitmap.height));
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const context = canvas.getContext('2d');
    if (!context) return file;
    context.fillStyle = '#ffffff';            // transparent parts of a PNG become white, not black
    context.fillRect(0, 0, width, height);
    context.drawImage(bitmap, 0, 0, width, height);
    const blob = await new Promise<Blob | null>(resolve => canvas.toBlob(resolve, 'image/jpeg', QUALITY));
    if (!blob) return file;
    return new File([blob], file.name.replace(/\.[^./]+$/, '') + '.jpg', { type: 'image/jpeg', lastModified: Date.now() });
  } finally {
    bitmap.close();
  }
}
