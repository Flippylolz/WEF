"use client";
import type { UseQueryResult } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useEffect, useEffectEvent, useId, useRef } from "react";
import type { Account } from "@/lib/auth-api";
import type { OfferDetail } from "@/lib/catalog-api";
import { Icon } from "./explorer/icons";
import { OfferDetailContent } from "@/components/offer-detail/offer-detail-content";

export type OfferDetailDrawerProps = {
  open: boolean;
  offerId: string | null;
  matchesFilters: boolean | null;
  detailQuery: UseQueryResult<OfferDetail, Error>;
  account: Account | null | undefined;
  onClose: () => void;
  onRetry?: () => void;
  onRequestSignIn: () => void;
  onRequestPasswordChange: () => void;
  returnFocusRef: React.RefObject<HTMLButtonElement | null>;
};

export function OfferDetailDrawer({
  open,
  offerId,
  matchesFilters,
  detailQuery,
  account,
  onClose,
  onRetry,
  onRequestSignIn,
  onRequestPasswordChange,
  returnFocusRef,
}: OfferDetailDrawerProps) {
  const t = useTranslations("map");
  const titleId = useId();
  const closeButtonRef = useRef<HTMLButtonElement>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const visible = open && offerId !== null;

  // The list can refresh and replace the opener while the offer is open.
  const restoreFocus = useEffectEvent(() => {
    returnFocusRef.current?.focus({ preventScroll: true });
  });
  useEffect(() => {
    if (!visible) return;
    const dialog = dialogRef.current!;
    dialog.showModal();
    closeButtonRef.current!.focus();
    return () => {
      dialog.close();
      restoreFocus();
    };
  }, [visible]);

  if (!visible) return null;

  const detail = detailQuery.data;
  const showStaleDetail = detail !== undefined && detail.id !== offerId;

  return (
    <dialog
      ref={dialogRef}
      className="offer-detail-overlay"
      data-testid="offer-detail-overlay"
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
    >
      <div className="offer-detail-drawer">
        <header className="offer-detail-header">
          <div>
            <p className="eyebrow">{t("detailEyebrow")}</p>
            <h2 id={titleId}>
              {detail && !showStaleDetail
                ? detail.display_name
                : t("detailLoadingTitle")}
            </h2>
          </div>
          <button ref={closeButtonRef} type="button" onClick={onClose}>
            <span className="sr-only">{t("detailClose")}</span>
            <Icon name="close" />
          </button>
        </header>

        {detailQuery.isPending || showStaleDetail ? (
          <p className="offer-detail-status" role="status">
            {t("detailLoading")}
          </p>
        ) : null}

        {detailQuery.isError ? (
          <div className="offer-detail-status state-error" role="alert">
            <p>
              {detailQuery.error?.name === "OfferNotFoundError"
                ? t("detailNotFound")
                : t("detailError")}
            </p>
            {onRetry ? (
              <button type="button" onClick={onRetry}>
                {t("retry")}
              </button>
            ) : null}
          </div>
        ) : null}

        {detailQuery.isSuccess && detail && !showStaleDetail ? (
          <OfferDetailContent
            detail={detail}
            matchesFilters={matchesFilters}
            account={account}
            onRequestSignIn={onRequestSignIn}
            onRequestPasswordChange={onRequestPasswordChange}
          />
        ) : null}
      </div>
      <button
        type="button"
        className="offer-detail-scrim"
        aria-hidden="true"
        tabIndex={-1}
        onClick={onClose}
      />
    </dialog>
  );
}
