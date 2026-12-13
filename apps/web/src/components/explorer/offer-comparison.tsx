"use client";

import { useTranslations } from "next-intl";
import { useRef, useState, type ReactNode } from "react";
import { AccountDialog } from "@/components/account-modal";
import { LocationAccuracy } from "@/components/location-accuracy";
import { formatDistrict } from "@/components/map-filter-controls";
import type { ViewportListing } from "@/lib/catalog-api";
import {
  formatAdditionalPrice,
  formatArea,
  formatPrice,
  formatPublishedDate,
  formatRooms,
} from "@/lib/offer-presentation";

const limit = 3;
type Comparison = {
  items: ViewportListing[];
  onChange: (items: ViewportListing[]) => void;
};

export function CompareToggle({
  listing,
  items,
  onChange,
}: Comparison & { listing: ViewportListing }) {
  const t = useTranslations("map");
  const checked = items.some((item) => item.id === listing.id);
  return (
    <label className="listing-compare">
      <input
        type="checkbox"
        checked={checked}
        disabled={!checked && items.length === limit}
        aria-label={t("compareListing", {
          name: listing.location.display_name,
        })}
        aria-describedby={`listing-${listing.id}`}
        onChange={() =>
          onChange(
            checked
              ? items.filter((item) => item.id !== listing.id)
              : [...items, listing],
          )
        }
      />
      {t("compare")}
    </label>
  );
}

export function OfferComparison({
  items,
  onChange,
  onClear,
}: Comparison & { onClear: () => void }) {
  const t = useTranslations("map");
  const [open, setOpen] = useState(false);
  const browse = useRef<HTMLButtonElement>(null);
  const count = items.length;
  const label = t("compareOpen", { count, limit });

  function clear() {
    // Release native modal focus before the opener disappears with the selection.
    browse.current!.closest("dialog")!.close();
    onClear();
  }

  function remove(id: string) {
    if (count === 1) return clear();
    onChange(items.filter((item) => item.id !== id));
    browse.current!.focus();
  }

  return (
    <>
      <button
        type="button"
        className="button-secondary comparison-open"
        aria-haspopup="dialog"
        aria-label={label}
        onClick={() => setOpen(true)}
      >
        {t("compare")} {count}/{limit}
      </button>
      <AccountDialog
        className="account-modal comparison"
        open={open}
        onClose={() => setOpen(false)}
        title={t("compareTitle")}
        eyebrow={t("compareSelected", { count, limit })}
        closeLabel={t("compareClose")}
      >
        <p className="account-modal-hint">
          {count === 1 ? t("compareHint") : t("compareScope")}{" "}
          {t("detailAvailabilityDisclaimer")}
        </p>
        <div className="comparison-body">
          <ComparisonTable items={items} remove={remove} />
        </div>
        <div className="comparison-actions">
          <button type="button" className="button-secondary" onClick={clear}>
            {t("compareClear")}
          </button>
          <button
            ref={browse}
            type="button"
            className="button-primary"
            onClick={() => setOpen(false)}
          >
            {t("compareBrowse")}
          </button>
        </div>
      </AccountDialog>
    </>
  );
}

// Prefer breaks between currency and amount when space is tight.
function wrapPrice(value: string | null) {
  return value?.replaceAll("\u00a0", " ").replace("–", " – ");
}

function ComparisonTable({
  items,
  remove,
}: {
  items: ViewportListing[];
  remove: (id: string) => void;
}) {
  const t = useTranslations("map");
  const fields: [string, (item: ViewportListing) => ReactNode][] = [
    [
      t("apartmentPrice"),
      (item) =>
        wrapPrice(
          formatPrice(
            item.price_min_minor ?? null,
            item.price_max_minor ?? null,
          ),
        ),
    ],
    [
      t("detailAreaLabel"),
      (item) =>
        formatArea(item.area_min_sqm ?? null, item.area_max_sqm ?? null),
    ],
    [
      t("detailRoomsLabel"),
      (item) => formatRooms(item.rooms_min ?? null, item.rooms_max ?? null),
    ],
    [t("detailFloorLabel"), (item) => item.floor_label],
    [
      t("parkingPrice"),
      (item) =>
        wrapPrice(
          formatAdditionalPrice(
            item.parking_price_min_minor ?? null,
            item.parking_price_max_minor ?? null,
            item.parking_included_in_price,
            t("compareIncluded"),
          ),
        ),
    ],
    [
      t("storagePrice"),
      (item) =>
        wrapPrice(
          formatAdditionalPrice(
            item.storage_price_min_minor ?? null,
            item.storage_price_max_minor ?? null,
            item.storage_included_in_price,
            t("compareIncluded"),
          ),
        ),
    ],
    [
      t("detailPublicationLabel"),
      (item) => (
        <time dateTime={item.published_at}>
          {formatPublishedDate(item.published_at)}
        </time>
      ),
    ],
    [t("detailDeliveryLabel"), (item) => item.delivery_label],
    [
      t("detailFieldPropertyType"),
      (item) => t(`propertyType.${item.property_type}`),
    ],
    [t("detailFieldMarket"), (item) => t(`marketType.${item.market_type}`)],
    [
      t("detailFieldContentType"),
      (item) => t(`contentType.${item.content_type}`),
    ],
    [
      t("detailFieldDistrict"),
      ({ location }) => location.district && formatDistrict(location.district),
    ],
    [
      t("detailLocationLabel"),
      ({ location }) => (
        <>
          {location.display_address}
          <LocationAccuracy
            accuracy={location.location_accuracy}
            confidence={location.confidence}
          />
        </>
      ),
    ],
  ];
  return (
    <table aria-label={t("compareTitle")}>
      <thead>
        <tr>
          <td />
          {items.map((item, index) => (
            <th key={item.id} scope="col">
              <span>{item.location.display_name}</span>
              {item.data_confidence === "partial" ? (
                <small>{t("partialData")}</small>
              ) : null}
              {item.data_origin === "ai_assisted" ? (
                <small>{t("aiAssistedData")}</small>
              ) : null}
              <button
                type="button"
                aria-label={t("compareRemove", {
                  name: item.location.display_name,
                  position: index + 1,
                })}
                onClick={() => remove(item.id)}
              >
                {t("compareRemoveAction")}
              </button>
            </th>
          ))}
        </tr>
      </thead>
      <tbody>
        {fields.map(([title, value]) => (
          <tr key={title}>
            <th scope="row">{title}</th>
            {items.map((item) => (
              <td key={item.id}>
                {value(item) ?? (
                  <span className="account-modal-hint">
                    {t("compareUnknown")}
                  </span>
                )}
              </td>
            ))}
          </tr>
        ))}
      </tbody>
    </table>
  );
}
