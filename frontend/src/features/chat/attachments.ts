import type { PendingAttachment } from '../../types/voxpilot';

export const MAX_IMAGES_PER_MESSAGE = 4;
export const MAX_IMAGE_BYTES = 4 * 1024 * 1024;
export const MAX_TOTAL_IMAGE_BYTES = 8 * 1024 * 1024;
export const ALLOWED_IMAGE_TYPES = ['image/png', 'image/jpeg', 'image/webp', 'image/gif'];
export const MAX_IMAGE_SIDE = 1568;
export const RESIZE_THRESHOLD_BYTES = 1.5 * 1024 * 1024;

export function attachmentDataUrl(mediaType: string, dataBase64: string): string {
  return `data:${mediaType};base64,${dataBase64}`;
}

export function estimateDecodedBytes(base64: string): number {
  const compact = base64.replace(/\s/g, '');
  const padding = compact.endsWith('==') ? 2 : compact.endsWith('=') ? 1 : 0;
  return Math.max(0, Math.floor((compact.length * 3) / 4) - padding);
}

export function validateImageType(mediaType: string): boolean {
  return ALLOWED_IMAGE_TYPES.includes(mediaType.toLowerCase());
}

export function validateAttachmentLimits(
  nextBytes: number,
  existingCount: number,
  existingTotalBytes: number,
): string | null {
  if (existingCount + 1 > MAX_IMAGES_PER_MESSAGE) {
    return `Too many images: max ${MAX_IMAGES_PER_MESSAGE} per message`;
  }
  if (nextBytes > MAX_IMAGE_BYTES) {
    return 'Image exceeds the 4 MB limit (after optional downscaling)';
  }
  if (existingTotalBytes + nextBytes > MAX_TOTAL_IMAGE_BYTES) {
    return 'Attached images would exceed the 8 MB total limit';
  }
  return null;
}

function blobToBase64(blob: Blob): Promise<string> {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onerror = () => reject(new Error('Could not read image file'));
    reader.onload = () => {
      const result = String(reader.result ?? '');
      const comma = result.indexOf(',');
      resolve(comma >= 0 ? result.slice(comma + 1) : result);
    };
    reader.readAsDataURL(blob);
  });
}

async function maybeDownscale(
  file: File,
): Promise<{ blob: Blob; mediaType: string }> {
  if (file.type === 'image/gif' || typeof createImageBitmap !== 'function') {
    return { blob: file, mediaType: file.type };
  }
  try {
    const bitmap = await createImageBitmap(file);
    const maxSide = Math.max(bitmap.width, bitmap.height);
    const needsResize = file.size > RESIZE_THRESHOLD_BYTES || maxSide > MAX_IMAGE_SIDE;
    if (!needsResize) {
      bitmap.close();
      return { blob: file, mediaType: file.type };
    }
    const scale = Math.min(1, MAX_IMAGE_SIDE / maxSide);
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const canvas = document.createElement('canvas');
    canvas.width = width;
    canvas.height = height;
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      bitmap.close();
      return { blob: file, mediaType: file.type };
    }
    ctx.drawImage(bitmap, 0, 0, width, height);
    bitmap.close();
    const resized = await new Promise<Blob | null>((resolve) => {
      canvas.toBlob((blob) => resolve(blob), 'image/jpeg', 0.85);
    });
    if (resized && resized.size > 0 && resized.size < file.size) {
      return { blob: resized, mediaType: 'image/jpeg' };
    }
  } catch {
    // Fall back to the original file; server-side validation still applies.
  }
  return { blob: file, mediaType: file.type };
}

export async function fileToPendingAttachment(
  file: File,
  index = 0,
): Promise<{ attachment?: PendingAttachment; error?: string }> {
  const statedType = (file.type || '').toLowerCase();
  if (!validateImageType(statedType)) {
    return {
      error: `Unsupported image type for "${file.name || 'file'}". Use PNG, JPEG, WebP, or GIF.`,
    };
  }
  const prepared = await maybeDownscale(file);
  if (!validateImageType(prepared.mediaType)) {
    return { error: `Unsupported image type for "${file.name || 'file'}"` };
  }
  if (prepared.blob.size === 0) {
    return { error: `Image "${file.name || 'file'}" is empty` };
  }
  if (prepared.blob.size > MAX_IMAGE_BYTES) {
    return { error: `Image "${file.name || 'file'}" exceeds the 4 MB limit` };
  }
  let base64: string;
  try {
    base64 = await blobToBase64(prepared.blob);
  } catch {
    return { error: `Could not read image "${file.name || 'file'}"` };
  }
  const sizeBytes = estimateDecodedBytes(base64);
  if (sizeBytes > MAX_IMAGE_BYTES) {
    return { error: `Image "${file.name || 'file'}" exceeds the 4 MB limit` };
  }
  return {
    attachment: {
      localId: `att-local-${Date.now()}-${index}-${Math.random().toString(36).slice(2, 6)}`,
      name: file.name || `image-${index + 1}`,
      media_type: prepared.mediaType,
      data_base64: base64,
      size_bytes: sizeBytes,
    },
  };
}

export async function prepareAttachments(
  files: File[],
  existing: PendingAttachment[],
): Promise<{ attachments: PendingAttachment[]; errors: string[] }> {
  const attachments: PendingAttachment[] = [];
  const errors: string[] = [];
  let count = existing.length;
  let totalBytes = existing.reduce((sum, item) => sum + item.size_bytes, 0);

  for (const [index, file] of files.entries()) {
    const result = await fileToPendingAttachment(file, existing.length + index);
    if (result.error || !result.attachment) {
      errors.push(result.error ?? 'Could not attach image');
      continue;
    }
    const limitError = validateAttachmentLimits(result.attachment.size_bytes, count, totalBytes);
    if (limitError) {
      errors.push(limitError);
      continue;
    }
    attachments.push(result.attachment);
    count += 1;
    totalBytes += result.attachment.size_bytes;
  }
  return { attachments, errors };
}
