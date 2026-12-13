import { Icon } from "./icons";
import { LocationAccuracy } from "@/components/location-accuracy";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";
import type { LocationMapFeature, LocationOfferPage } from "@/lib/catalog-api";
import {
  formatAdditionalPrice,
  formatArea,
  formatPrice,
} from "@/lib/offer-presentation";

export type OfferState =
  | { status: "idle" }
  | { status: "loading" }
  | { status: "error" }
  | {
      status: "ready";
      data: LocationOfferPage;
      busy: boolean;
      refreshFailed: boolean;
      loadMore: () => Promise<"ready" | "error">;
    };

type OfferPanelProps = {
  feature: LocationMapFeature | null;
  offers: OfferState;
  onRetry?: () => void;
  onOfferTrigger: (offerId: string, trigger: HTMLButtonElement | null) => void;
  onSelectOffer: (
    offerId: string,
    matchesFilters: boolean,
    trigger: HTMLButtonElement,
  ) => void;
};

export function OfferPanel({
  feature,
  offers,
  onRetry,
  onSelectOffer,
  onOfferTrigger,
}: OfferPanelProps) {
  const t = useTranslations("map");
  const focusIndex = useRef<number | null>(null);
  // A successful recenter refreshes the loaded pages, not a failed append.
  // This panel is keyed by location and filters, so retries stay local.
  const [moreFailed, setMoreFailed] = useState(false);
  if (offers.status === "loading") {
    return (
      <p className="offer-placeholder" role="status">
        {t("offersLoading")}
      </p>
    );
  }
  if (offers.status === "error") {
    return (
      <div className="offer-placeholder state-error" role="alert">
        <p>{t("offersError")}</p>
        {onRetry ? (
          <button type="button" onClick={onRetry}>
            {t("retry")}
          </button>
        ) : null}
      </div>
    );
  }
  const location =
    feature?.properties ??
    (offers.status === "ready" ? offers.data.location : undefined);
  if (!location) {
    return <p className="offer-placeholder">{t("selectLocation")}</p>;
  }
  if (offers.status !== "ready" || offers.data.items.length === 0) {
    return <p className="offer-placeholder">{t("offersEmpty")}</p>;
  }

  return (
    <section className="offer-panel" aria-labelledby="offer-panel-title">
      <div className="location-heading">
        <div>
          <p className="eyebrow">{t("selectedEyebrow")}</p>
          <h3 id="offer-panel-title">{location.display_name}</h3>
        </div>
        <span className="result-count">
          {t("offerCountSummary", {
            matching: offers.data.matching_count,
            total: offers.data.total_count,
          })}
        </span>
      </div>
      <p className="offer-address">{location.display_address}</p>
      <LocationAccuracy
        accuracy={location.location_accuracy}
        confidence={location.confidence}
      />
      {offers.refreshFailed ? (
        <div role="alert" className="results-status state-error">
          <p>{t("offersRefreshError")}</p>
          <button type="button" disabled={offers.busy} onClick={onRetry}>
            {t("retry")}
          </button>
        </div>
      ) : null}
      <ul className="offer-list" aria-busy={offers.busy}>
        {offers.data.items.map((offer, index) => {
          const area = formatArea(
            offer.area_min_sqm ?? null,
            offer.area_max_sqm ?? null,
          );
          return (
            <li
              key={offer.id}
              className={`offer-card${offer.matches_filters ? "" : " offer-card-nonmatching"}`}
            >
              <div className="offer-card-heading">
                <strong>{offer.display_name}</strong>
                <time dateTime={offer.published_at}>
                  {new Intl.DateTimeFormat("en-GB", {
                    dateStyle: "medium",
                  }).format(new Date(offer.published_at))}
                </time>
              </div>
              {!offer.matches_filters ? (
                <p className="nonmatching-note">{t("nonMatchingOffer")}</p>
              ) : null}
              <dl className="offer-prices">
                <PriceRow
                  label={t("apartmentPrice")}
                  value={formatPrice(
                    offer.price_min_minor ?? null,
                    offer.price_max_minor ?? null,
                  )}
                />
                <PriceRow
                  label={t("parkingPrice")}
                  value={formatAdditionalPrice(
                    offer.parking_price_min_minor ?? null,
                    offer.parking_price_max_minor ?? null,
                    offer.parking_included_in_price ?? false,
                    t("includedInApartmentPrice"),
                  )}
                />
                <PriceRow
                  label={t("storagePrice")}
                  value={formatAdditionalPrice(
                    offer.storage_price_min_minor ?? null,
                    offer.storage_price_max_minor ?? null,
                    offer.storage_included_in_price ?? false,
                    t("includedInApartmentPrice"),
                  )}
                />
              </dl>
              {area ? <p className="offer-area">{area}</p> : null}
              {offer.data_confidence === "partial" ? (
                <small>{t("partialData")}</small>
              ) : null}
              <button
                className="offer-detail-trigger"
                aria-haspopup="dialog"
                aria-label={t("viewOfferDetails", { name: offer.display_name })}
                ref={(node) => {
                  onOfferTrigger(offer.id, node);
                  if (!node || focusIndex.current === null) return;
                  // A deleted offer can leave an empty final page.
                  const target = offers.data.next_cursor
                    ? focusIndex.current
                    : Math.min(
                        focusIndex.current,
                        offers.data.items.length - 1,
                      );
                  if (index === target) {
                    focusIndex.current = null;
                    node.focus();
                  }
                }}
                type="button"
                onClick={(event) =>
                  onSelectOffer(
                    offer.id,
                    offer.matches_filters,
                    event.currentTarget,
                  )
                }
              >
                {t("viewDetails")}
                <Icon name="right" />
              </button>
            </li>
          );
        })}
      </ul>
      {moreFailed && !offers.refreshFailed && offers.data.next_cursor ? (
        <p role="alert" className="results-status state-error">
          {t("moreOffersError")}
        </p>
      ) : null}
      {!offers.refreshFailed && offers.data.next_cursor ? (
        <button
          type="button"
          className="load-more"
          aria-disabled={offers.busy}
          onBlur={() => {
            focusIndex.current = null;
          }}
          onClick={(event) => {
            if (offers.busy) return;
            // Continue keyboard navigation where this button used to be.
            if (document.activeElement === event.currentTarget) {
              focusIndex.current = offers.data.items.length;
            }
            void offers.loadMore().then((status) => {
              if (status === "error") focusIndex.current = null;
              setMoreFailed(status === "error");
            });
          }}
        >
          <Icon name="history" />
          {offers.busy
            ? t("loadingMore")
            : moreFailed
              ? t("retry")
              : t("loadMoreOffers", {
                  count: offers.data.items.length,
                  total: offers.data.total_count,
                })}
        </button>
      ) : null}
    </section>
  );
}

type PriceRowProps = {
  label: string;
  value: string | null;
};

function PriceRow({ label, value }: PriceRowProps) {
  if (value === null) return null;
  return (
    <div>
      <dt>{label}</dt>
      <dd>{value}</dd>
    </div>
  );
}
