export function isProjectSlug(value: string): boolean {
  return /^[a-z0-9-]{1,80}$/.test(value);
}

export function isPublicHref(value: string): boolean {
  if (value.includes("\n") || value.includes("\r") || value.includes(" ")) {
    return false;
  }
  return value.startsWith("https://") || value.startsWith("mailto:");
}

export function isPublicImageSrc(value: string): boolean {
  if (value.includes("\n") || value.includes("\r") || value.includes(" ")) {
    return false;
  }
  return value.startsWith("https://") || value.startsWith("/");
}
