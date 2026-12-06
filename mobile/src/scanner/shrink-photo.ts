import { ImageManipulator, SaveFormat } from 'expo-image-manipulator';

import type { Photo } from '@/scanner/scanner-api';

/**
 * Longest side of the photo sent for analysis. ai-service shrinks every photo to this size
 * (MAX_SIDE_PX in ai-service/app/config.py), so a larger upload only costs time on the network
 * (docs/load_test.md, finding F4).
 */
export const MAX_SIDE_PX = 1024;
/** JPEG quality of the shrunk photo; ai-service encodes at 85 too */
export const JPEG_QUALITY = 0.85;

/** Size of the photo after the shrink, or null when it is small enough already (never enlarged) */
export function shrunkSize(width: number, height: number): { width: number; height: number } | null {
  const longest = Math.max(width, height);
  if (!(longest > MAX_SIDE_PX)) return null;
  const scale = MAX_SIDE_PX / longest;
  return { width: Math.round(width * scale), height: Math.round(height * scale) };
}

/**
 * The photo shrunk to MAX_SIDE_PX on its longest side, as JPEG. A photo that is small enough,
 * or that cannot be shrunk, is sent as it is: the server checks and shrinks it anyway.
 */
export async function shrinkPhoto(photo: Photo, width: number, height: number): Promise<Photo> {
  const size = shrunkSize(width, height);
  if (!size) return photo;
  try {
    const image = await ImageManipulator.manipulate(photo.uri).resize(size).renderAsync();
    const saved = await image.saveAsync({ compress: JPEG_QUALITY, format: SaveFormat.JPEG });
    return { uri: saved.uri, mimeType: 'image/jpeg', fileName: 'meal.jpg', fileSize: null };
  } catch {
    return photo;
  }
}
