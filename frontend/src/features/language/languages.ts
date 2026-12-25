export interface LanguageOption {
  tag: string;
  label: string;
}

export const COMMON_LANGUAGES: LanguageOption[] = [
  { tag: 'en-US', label: 'English (US)' },
  { tag: 'ml-IN', label: 'Malayalam' },
  { tag: 'hi-IN', label: 'Hindi' },
  { tag: 'bn-IN', label: 'Bengali' },
  { tag: 'ta-IN', label: 'Tamil' },
  { tag: 'te-IN', label: 'Telugu' },
  { tag: 'kn-IN', label: 'Kannada' },
  { tag: 'gu-IN', label: 'Gujarati' },
  { tag: 'mr-IN', label: 'Marathi' },
  { tag: 'pa-IN', label: 'Punjabi' },
  { tag: 'ur-PK', label: 'Urdu' },
  { tag: 'ar-SA', label: 'Arabic' },
  { tag: 'he-IL', label: 'Hebrew' },
  { tag: 'es-ES', label: 'Spanish' },
  { tag: 'fr-FR', label: 'French' },
  { tag: 'de-DE', label: 'German' },
  { tag: 'it-IT', label: 'Italian' },
  { tag: 'pt-BR', label: 'Portuguese (BR)' },
  { tag: 'nl-NL', label: 'Dutch' },
  { tag: 'pl-PL', label: 'Polish' },
  { tag: 'ru-RU', label: 'Russian' },
  { tag: 'tr-TR', label: 'Turkish' },
  { tag: 'zh-CN', label: 'Chinese (Simplified)' },
  { tag: 'ja-JP', label: 'Japanese' },
  { tag: 'ko-KR', label: 'Korean' },
  { tag: 'vi-VN', label: 'Vietnamese' },
  { tag: 'th-TH', label: 'Thai' },
  { tag: 'id-ID', label: 'Indonesian' },
  { tag: 'sw-KE', label: 'Swahili' },
];

const BCP47_RE = /^[a-zA-Z]{2,3}(-[a-zA-Z0-9]{2,8})*$/;

export function isValidLanguageTag(tag: string): boolean {
  return BCP47_RE.test(tag.trim());
}

export function languageLabel(tag: string): string {
  if (!tag || tag === 'auto') return 'Auto';
  const match = COMMON_LANGUAGES.find((l) => l.tag.toLowerCase() === tag.toLowerCase());
  return match ? `${match.label} (${tag})` : tag;
}
