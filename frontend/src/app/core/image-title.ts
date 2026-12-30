const ISO_DATE = /\d{4}-\d{2}-\d{2}/g;
const MIN_CAPTION_PREFIX = 8;

/**
 * Display title for the reader.
 * 角色三與角色四 titles already keep a short scene name apart from the caption.
 * 角色一與角色二 titles repeat a truncated caption prefix; strip that overlap.
 * The upload date is shown separately, so it is removed from the heading.
 */
export function shortImageTitle(title: string, caption = ''): string {
  const source = title.trim();
  if (!source) {
    return '';
  }

  let shortened = stripCaptionOverlap(source, caption);
  shortened = tidyTitle(shortened);
  return shortened || tidyTitle(source) || source;
}

export function formatImageUploadDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    return value.slice(0, 10);
  }
  return new Intl.DateTimeFormat('zh-TW', {
    timeZone: 'Asia/Taipei',
    year: 'numeric',
    month: 'numeric',
    day: 'numeric',
  }).format(date);
}

function tidyTitle(title: string): string {
  return title
    .replace(ISO_DATE, ' ')
    .replace(/\s+/g, ' ')
    .replace(/\s+([（(])/g, '$1')
    .trim();
}

function stripCaptionOverlap(title: string, caption: string): string {
  const body = caption.trim();
  if (!body) {
    return title;
  }
  if (title.includes(body)) {
    return title.replace(body, ' ').replace(/\s+/g, ' ').trim();
  }

  const max = Math.min(title.length, body.length);
  for (let length = max; length >= MIN_CAPTION_PREFIX; length -= 1) {
    const prefix = body.slice(0, length);
    if (title.endsWith(prefix)) {
      return title.slice(0, title.length - prefix.length).trim();
    }
  }
  return title;
}
