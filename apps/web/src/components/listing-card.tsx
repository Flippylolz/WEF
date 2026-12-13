"use client";

import { useTranslations } from "next-intl";
import type { ReactNode } from "react";
import { formatArea, formatPrice, formatRooms } from "@/lib/offer-presentation";

import { Icon } from "./explorer/icons";
import { LocationAccuracy } from "@/components/location-accuracy";
import type { ViewportListing, UnmappedListing } from "@/lib/catalog-api";

type CatalogListing = ViewportListing | UnmappedListing;
type ListingCardProps<T extends CatalogListing> = {
  listing: T;
  children?: ReactNode;
  onMount?: (offerId: string, node: HTMLButtonElement | null) => void;
  selected: boolean;
  highlighted: boolean;
  starred: boolean;
  showStar: boolean;
  onSelect: (listing: T, trigger: HTMLButtonElement) => void;
  onHighlight: (locationId: string | null) => void;
  onToggleStar: (locationId: string) => void;
};

const dateFormatter = new Intl.DateTimeFormat("en-GB", {
  dateStyle: "medium",
});

export function ListingCard<T extends CatalogListing>({
  listing,
  children,
  onMount,
  selected,
  highlighted,
  starred,
  showStar,
  onSelect,
  onHighlight,
  onToggleStar,
}: ListingCardProps<T>) {
  const t = useTranslations("map");
  const location = listing.location;
  const price = formatPrice(
    listing.price_min_minor ?? null,
    listing.price_max_minor ?? null,
  );
  const area = formatArea(
    listing.area_min_sqm ?? null,
    listing.area_max_sqm ?? null,
  );
  const rooms = formatRooms(
    listing.rooms_min ?? null,
    listing.rooms_max ?? null,
  );

  return (
    <li>
      <div className="location-button-row">
        <button
          className={`listing-card${highlighted ? " listing-card-highlighted" : ""}`}
          type="button"
          id={`listing-${listing.id}`}
          ref={(node) => onMount?.(listing.id, node)}
          aria-pressed={selected}
          onClick={(event) => onSelect(listing, event.currentTarget)}
          onFocus={() => onHighlight(location.id)}
          onBlur={() => onHighlight(null)}
          onMouseEnter={() => onHighlight(location.id)}
          onMouseLeave={() => onHighlight(null)}
        >
          <span className="listing-card-heading">
            <strong>{location.display_name}</strong>
            <Icon name="right" />
          </span>
          {location.display_name !== location.display_address ? (
            <span className="listing-card-address">
              <Icon name="pin" />
              {location.display_address}
            </span>
          ) : null}
          {price ? (
            <strong className="listing-card-price">{price}</strong>
          ) : null}
          <span className="listing-card-meta">
            {area ? (
              <span>
                <Icon name="area" />
                {area}
              </span>
            ) : null}
            {rooms ? (
              <span>
                <Icon name="rooms" />
                {rooms === "1"
                  ? t("listingRoom", { rooms })
                  : t("listingRooms", { rooms })}
              </span>
            ) : null}
            <span>{t(`propertyType.${listing.property_type}`)}</span>
          </span>
          <span className="listing-categories">
            <span>{t(`marketType.${listing.market_type}`)}</span>
            <span>{t(`contentType.${listing.content_type}`)}</span>
            {listing.data_confidence === "partial" ? (
              <span>{t("partialData")}</span>
            ) : null}
            {listing.data_origin === "ai_assisted" ? (
              <span>{t("aiAssistedData")}</span>
            ) : null}
          </span>
          <span className="listing-card-footer">
            <LocationAccuracy
              accuracy={location.location_accuracy}
              confidence={location.confidence}
            />
            <time dateTime={listing.published_at}>
              {t("publishedOn", {
                date: dateFormatter.format(new Date(listing.published_at)),
              })}
            </time>
          </span>
        </button>
        {showStar ? (
          <button
            className={`location-star-button${starred ? " location-star-button-active" : ""}`}
            type="button"
            aria-label={starred ? t("unstarLocation") : t("starLocation")}
            aria-pressed={starred}
            onClick={(event) => {
              event.stopPropagation();
              onToggleStar(location.id);
            }}
          >
            ★
          </button>
        ) : null}
        {children}
      </div>
    </li>
  );
}
