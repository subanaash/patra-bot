export const BLOCKED = [".exe", ".dll", ".msi", ".so", ".dylib", ".apk", ".dmg", ".iso", ".scr", ".jar", ".class", ".pyc"];

export const IMAGE_EXT = [
  ".jpg", ".jpeg", ".jfif", ".png", ".webp", ".gif", ".bmp", ".tif", ".tiff", ".heic", ".heif",
];

// Types the backend reads best. Only a hint for the file picker; nothing is rejected for being missing here.
export const ALLOWED = [
  ".pdf", ".doc", ".docx", ".rtf", ".odt", ".txt", ".md",
  ".ppt", ".pptx", ".odp",
  ".xls", ".xlsx", ".xlsm", ".ods", ".csv", ".tsv",
  ".html", ".htm", ".json", ".xml", ".yaml", ".yml", ".log", ".epub", ".eml",
  ...IMAGE_EXT,
];

export const MAX_SIZE = 20 * 1024 * 1024; // 20 MB, same as the backend
export const MAX_FILES = 10;

// ".pdf" for "report.PDF"; "" when the name has no extension
export const extOf = (name) => {
  const i = name.lastIndexOf(".");
  return i > 0 ? name.slice(i).toLowerCase() : "";
};
export const isImage = (file) => IMAGE_EXT.includes(extOf(file.name));

export function validate(file) {
  if (BLOCKED.includes(extOf(file.name))) return "programs and system files cannot be uploaded";
  if (file.size > MAX_SIZE) return "larger than 20 MB";
  if (file.size === 0) return "file is empty";
  return null;
}

export async function makeThumbnail(file, max = 160) {
  if (!isImage(file)) return null;
  try {
    const bmp = await createImageBitmap(file);
    const scale = Math.min(1, max / Math.max(bmp.width, bmp.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bmp.width * scale);
    canvas.height = Math.round(bmp.height * scale);
    canvas.getContext("2d").drawImage(bmp, 0, 0, canvas.width, canvas.height);
    return canvas.toDataURL("image/jpeg", 0.7);
  } catch {
    return null; // formats the browser cannot draw (TIFF, HEIC...) just show as a file chip
  }
}