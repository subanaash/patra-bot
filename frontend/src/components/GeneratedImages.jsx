import { useEffect, useState } from "react";
import { Download, ImageOff, Loader2 } from "lucide-react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";

// id -> blob URL. Kept for the whole session so scrolling or reopening a chat never downloads an image twice.
const cache = new Map();

const load = (image) => (image.uploaded ? api.uploadedImageBlob(image.id) : api.imageBlob(image.id));

/** `fill` = take the width of the grid cell (gallery); otherwise a comfortable chat size.
 *  `image.uploaded` = a picture a user attached (not one the assistant created). */
export function GeneratedImage({ image, fill = false }) {
  const width = fill ? "w-full" : "w-full max-w-md";
  const { t } = useT();
  const [src, setSrc] = useState(cache.get(image.id) || null);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (cache.has(image.id)) {
      setSrc(cache.get(image.id));
      return;
    }
    let alive = true;
    load(image)
      .then((blob) => {
        const url = URL.createObjectURL(blob);
        cache.set(image.id, url);
        if (alive) setSrc(url);
      })
      .catch(() => alive && setFailed(true));
    return () => { alive = false; };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [image.id]);

  if (failed) {
    return (
      <div className={`flex h-40 ${width} items-center justify-center gap-2 rounded-2xl border border-line bg-surface text-[13px] text-muted`}>
        <ImageOff size={16} /> {t("chat.image.failed")}
      </div>
    );
  }

  if (!src) {
    return (
      <div className={`flex aspect-square ${width} items-center justify-center rounded-2xl border border-line bg-surface2`} role="status">
        <Loader2 size={20} className="animate-spin text-muted" />
      </div>
    );
  }

  return (
    <figure className={`group relative ${width} overflow-hidden rounded-2xl border border-line bg-surface`}>
      <img src={src} alt={image.prompt || image.filename || "Image"} className="block h-auto w-full" loading="lazy" />
      <a
        href={src}
        download={image.filename || `patra-image-${image.id.slice(0, 8)}.png`}
        className="absolute right-2 top-2 inline-flex items-center gap-1.5 rounded-lg bg-surface/90 px-2.5 py-1.5 text-[12.5px] text-ink shadow-[var(--shadow)] backdrop-blur transition hover:bg-surface"
      >
        <Download size={14} /> {t("chat.image.download")}
      </a>
    </figure>
  );
}

/** Images the assistant created for one answer. */
export default function GeneratedImages({ images }) {
  return (
    <div className="mt-3 flex flex-wrap gap-3">
      {images.map((image) => <GeneratedImage key={image.id} image={image} />)}
    </div>
  );
}