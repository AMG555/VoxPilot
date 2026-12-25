interface FetchErrorLike {
  status?: number | string;
  data?: unknown;
  error?: string;
}

export function extractApiError(err: unknown, fallback = 'Request failed'): string {
  if (!err || typeof err !== 'object') return fallback;
  const data = (err as FetchErrorLike).data;
  if (typeof data === 'string' && data.trim()) return data;
  if (data && typeof data === 'object') {
    const detail = (data as { detail?: unknown; error?: unknown }).detail;
    if (typeof detail === 'string' && detail.trim()) return detail;
    if (detail && typeof detail === 'object') {
      const message = (detail as { message?: unknown }).message;
      if (typeof message === 'string' && message.trim()) return message;
    }
    const dataError = (data as { error?: unknown }).error;
    if (typeof dataError === 'string' && dataError.trim()) return dataError;
    const topMessage = (data as { message?: unknown }).message;
    if (typeof topMessage === 'string' && topMessage.trim()) return topMessage;
  }
  const topError = (err as FetchErrorLike).error;
  if (typeof topError === 'string' && topError.trim()) return topError;
  const status = (err as FetchErrorLike).status;
  if (status) return `${fallback} (HTTP ${status})`;
  return fallback;
}
