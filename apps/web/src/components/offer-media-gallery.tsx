"use client";

import { useTranslations } from "next-intl";
import { useEffect, useRef, useState } from "react";

import type { OfferDetail } from "@/lib/catalog-api";
import { mediaAltText, pickMediaDisplayUrl } from "@/lib/offer-presentation";

type OfferMediaGalleryProps = {
  detail: Pick<OfferDetail, "display_name" | "location">;
  media: OfferDetail["media"];
};

export function OfferMediaGallery({ detail, media }: OfferMediaGalleryProps) {
  const t = useTranslations("map");
  const [activeId, setActiveId] = useState<string | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const triggerRef = useRef<HTMLButtonElement | null>(null);
  const swipeStart = useRef<React.Touch | null>(null);

  const index = media.findIndex((item) => item.media_asset_id === activeId);
  const open = index >= 0;

  useEffect(() => {
    if (!open) return;
    const dialog = dialogRef.current!;
    const trigger = triggerRef.current!;
    dialog.showModal();
    closeButtonRef.current!.focus();
    return () => {
      dialog.close();
      trigger.focus({ preventScroll: true });
    };
  }, [open]);

  function close() {
    setActiveId(null);
  }

  function move(step: number) {
    const next = index + step;
    if (!media[next]) return;
    // Disabling a focused arrow can move focus to the document body.
    if (next === 0 || next === media.length - 1)
      closeButtonRef.current!.focus();
    setActiveId((current) => current && media[next].media_asset_id);
  }

  function handleKey(event: React.KeyboardEvent<HTMLDialogElement>) {
    event.stopPropagation();
    if (event.key === "Escape") {
      event.preventDefault();
      close();
    }
    // Let the browser handle seeking and tabbing inside native video controls.
    if (event.target instanceof HTMLVideoElement) return;
    if (event.key === "ArrowLeft") move(-1);
    if (event.key === "ArrowRight") move(1);
    if (event.key === "Tab") {
      // Some WebKit configurations skip buttons during native Tab navigation.
      event.preventDefault();
      const controls = Array.from(
        event.currentTarget.querySelectorAll<HTMLElement>(
          "button:not(:disabled), video[controls]",
        ),
      );
      const current = controls.findIndex((control) => control === event.target);
      const next = current + (event.shiftKey ? -1 : 1);
      controls[(next + controls.length) % controls.length].focus();
    }
  }

  if (media.length === 0) {
    return <p className="offer-detail-empty">{t("detailNoMedia")}</p>;
  }

  return (
    <>
      <ul className="offer-media-grid" aria-label={t("detailMediaLabel")}>
        {media.map((item, position) => {
          const alt = mediaAltText(detail, position, media.length);
          const available =
            item.content_url ||
            (item.media_type === "image" && item.thumbnail_url);
          return (
            <li key={item.media_asset_id}>
              {available ? (
                <button
                  className="offer-media-thumb"
                  type="button"
                  aria-haspopup="dialog"
                  aria-label={t("detailOpenMedia", { index: position + 1 })}
                  onClick={(event) => {
                    triggerRef.current = event.currentTarget;
                    setActiveId(item.media_asset_id);
                  }}
                >
                  <MediaAsset item={item} alt={alt} preview />
                  {position === 0 ? (
                    <span className="offer-media-count" aria-hidden="true">
                      <svg viewBox="0 0 24 24" width="16" height="16">
                        <rect x="3" y="4" width="18" height="16" rx="3" />
                        <circle cx="9" cy="10" r="1.5" />
                        <path d="m8 20 8-8 5 5" />
                      </svg>
                      {media.length}
                    </span>
                  ) : null}
                </button>
              ) : (
                <div
                  className="offer-media-missing"
                  role="img"
                  aria-label={alt}
                >
                  {t("detailMissingMedia")}
                </div>
              )}
            </li>
          );
        })}
      </ul>

      {open ? (
        <dialog
          ref={dialogRef}
          className="offer-media-lightbox"
          aria-label={t("detailMediaLightbox")}
          onKeyDown={handleKey}
          onCancel={(event) => {
            event.stopPropagation();
            event.preventDefault();
            close();
          }}
          onClick={(event) => {
            if (event.target === event.currentTarget) close();
          }}
          onTouchStart={(event) => {
            swipeStart.current =
              event.touches.length === 1 &&
              event.target instanceof HTMLImageElement
                ? event.touches[0]
                : null;
          }}
          onTouchEnd={(event) => {
            const start = swipeStart.current;
            if (!start) return;
            swipeStart.current = null;
            const end = event.changedTouches[0];
            const dx = end.clientX - start.clientX;
            const dy = end.clientY - start.clientY;
            if (Math.abs(dx) > Math.max(50, Math.abs(dy) * 1.5)) {
              move(dx < 0 ? 1 : -1);
            }
          }}
        >
          <button
            className="offer-media-close"
            ref={closeButtonRef}
            type="button"
            onClick={close}
            aria-label={t("detailMediaClose")}
          >
            <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24">
              <path d="m6 6 12 12M6 18 18 6" />
            </svg>
          </button>
          <span
            className="offer-media-position"
            aria-live="polite"
            aria-atomic="true"
          >
            {t("detailMediaPosition", {
              current: index + 1,
              total: media.length,
            })}
          </span>
          {media.length > 1 ? (
            <>
              <button
                type="button"
                className="offer-media-previous"
                onClick={() => move(-1)}
                disabled={index === 0}
                aria-label={t("detailMediaPrevious")}
              >
                <svg
                  aria-hidden="true"
                  viewBox="0 0 24 24"
                  width="24"
                  height="24"
                >
                  <path d="m15 5-7 7 7 7" />
                </svg>
              </button>
              <button
                type="button"
                className="offer-media-next"
                onClick={() => move(1)}
                disabled={index === media.length - 1}
                aria-label={t("detailMediaNext")}
              >
                <svg
                  aria-hidden="true"
                  viewBox="0 0 24 24"
                  width="24"
                  height="24"
                >
                  <path d="m9 5 7 7-7 7" />
                </svg>
              </button>
            </>
          ) : null}
          <MediaAsset
            key={activeId}
            item={media[index]}
            alt={mediaAltText(detail, index, media.length)}
          />
        </dialog>
      ) : null}
    </>
  );
}

function MediaAsset({
  item,
  alt,
  preview = false,
}: {
  item: OfferDetail["media"][number];
  alt: string;
  preview?: boolean;
}) {
  const t = useTranslations("map");
  const [failed, setFailed] = useState<string[]>([]);
  const preferred = preview
    ? (item.thumbnail_url ?? item.content_url)
    : pickMediaDisplayUrl(item.thumbnail_url, item.content_url);
  const sources =
    item.media_type === "video"
      ? [item.content_url]
      : [preferred, preview ? item.content_url : item.thumbnail_url];
  const src = sources.find((url) => url && !failed.includes(url));
  if (!src) {
    return (
      <span className="offer-media-missing">{t("detailMissingMedia")}</span>
    );
  }
  if (item.media_type === "video") {
    return preview ? (
      <span className="offer-media-video-badge">
        <svg aria-hidden="true" viewBox="0 0 24 24" width="24" height="24">
          <path d="M7 4v16l13-8Z" />
        </svg>
        {t("detailVideoBadge")}
      </span>
    ) : (
      <video
        className="offer-media-video"
        controls
        preload="metadata"
        aria-label={alt}
        src={src}
        onError={() => setFailed([src])}
      />
    );
  }
  return (
    // eslint-disable-next-line @next/next/no-img-element
    <img
      className={preview ? "offer-media-preview" : "offer-media-full"}
      src={src}
      alt={alt}
      loading={preview ? "lazy" : "eager"}
      decoding="async"
      onError={() => setFailed([...failed, src])}
    />
  );
}
