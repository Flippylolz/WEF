"use client";

import { useTranslations } from "next-intl";
import { useState } from "react";

import { AccountDialog } from "@/components/account-modal";
import type { FavoriteLocation } from "@/lib/favorites-api";

type FavoritesPanelProps = {
  open: boolean;
  items: FavoriteLocation[];
  loading: boolean;
  onClose: () => void;
  onSelect: (locationId: string) => void;
  onRemove: (locationId: string) => Promise<boolean>;
};

export function FavoritesPanel({ open, ...props }: FavoritesPanelProps) {
  const t = useTranslations("favorites");
  return (
    <AccountDialog
      className="account-modal favorites-panel"
      open={open}
      onClose={props.onClose}
      title={t("title")}
      eyebrow={t("eyebrow")}
      closeLabel={t("close")}
    >
      <FavoritesList {...props} />
    </AccountDialog>
  );
}

function FavoritesList({
  items,
  loading,
  onClose,
  onSelect,
  onRemove,
}: Omit<FavoritesPanelProps, "open">) {
  const t = useTranslations("favorites");
  const [pendingId, setPendingId] = useState<string | null>(null);
  const [removeError, setRemoveError] = useState(false);

  return (
    <>
      {loading ? (
        <p role="status">{t("loading")}</p>
      ) : items.length === 0 ? (
        <p role="status">{t("empty")}</p>
      ) : (
        <ul className="favorites-list">
          {items.map((item) => (
            <li key={item.location_id}>
              <div className="location-button-row">
                <button
                  className="location-button"
                  type="button"
                  onClick={() => {
                    onSelect(item.location_id);
                    onClose();
                  }}
                >
                  <span>
                    <strong>{item.display_name}</strong>
                    <small>{item.display_address}</small>
                  </span>
                </button>
                <button
                  className="location-star-button location-star-button-active"
                  type="button"
                  aria-label={t("remove", { name: item.display_name })}
                  aria-pressed="true"
                  disabled={pendingId === item.location_id}
                  onClick={() => {
                    void (async () => {
                      setRemoveError(false);
                      setPendingId(item.location_id);
                      const removed = await onRemove(item.location_id);
                      setPendingId(null);
                      if (!removed) setRemoveError(true);
                    })();
                  }}
                >
                  ★
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}
      {removeError ? (
        <p className="account-modal-notice" role="alert">
          {t("removeFailed")}
        </p>
      ) : null}
    </>
  );
}
