"use client";
import { useQuery } from "@tanstack/react-query";
import dynamic from "next/dynamic";
import { useTranslations } from "next-intl";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AppliedFilterChips,
  countAppliedGroups,
} from "@/components/filter-chips";
import { Icon, Wordmark } from "@/components/explorer/icons";
import { MapFilterControls } from "@/components/map-filter-controls";
import { UnmappedListings } from "@/components/explorer/unmapped-listings";
import { ListingCard } from "@/components/listing-card";
import { LiveAnnouncement } from "@/components/live-announcement";
import { UserToolbar, type AuthOpener } from "@/components/user-toolbar";
import { useExplorerAccount } from "@/components/explorer/use-explorer-account";
import {
  href,
  useMapNavigation,
} from "@/components/explorer/use-map-navigation";
import { useMapCatalog } from "@/components/explorer/use-map-catalog";
import { useMapSelection } from "@/components/explorer/use-map-selection";
import { OfferPanel, type OfferState } from "@/components/explorer/offer-panel";
import {
  fetchLocationOffers,
  fetchOfferDetail,
  type LocationOfferPage,
} from "@/lib/catalog-api";
import { DEFAULT_MAP_SEARCH_STATE } from "@/lib/map-search-params";
import { useMediaQuery, usePrefersReducedMotion } from "@/lib/use-media-query";
import { markOfferViewed } from "@/lib/view-history-api";

const WarsawMap = dynamic(
  () => import("@/components/warsaw-map").then((module) => module.WarsawMap),
  {
    ssr: false,
    loading: () => <div className="map-placeholder" aria-hidden="true" />,
  },
);

const OfferDetailDrawer = dynamic(
  () =>
    import("@/components/offer-detail-drawer").then(
      (module) => module.OfferDetailDrawer,
    ),
  { ssr: false },
);

class OfferNotFoundError extends Error {
  override name = "OfferNotFoundError";
}

export function MapExplorer() {
  const t = useTranslations("map");
  const {
    searchState,
    canonicalSearch,
    mapQueryParams,
    filtersOnlySearch,
    navigate,
    handleViewportChange,
    removeFilterGroup,
    toggleQuickFilter,
    toggleLastVisit,
    clearFiltersOnly,
    resetMapView,
  } = useMapNavigation();
  const {
    facetsQuery,
    quickFiltersQuery,
    mapQuery,
    listingsQuery,
    listings,
    listingCount,
    listingPagesSettled,
    effectiveListings,
    effectiveListingCount,
  } = useMapCatalog(canonicalSearch, mapQueryParams);
  const isMobile = useMediaQuery("(max-width: 56rem)");
  const {
    selectedId,
    selectedOfferId,
    selectedOfferMatchesFilters,
    selectedListingId,
    focusTarget,
    offerTriggerRef,
    sidebarOpen,
    setSidebarOpen,
    mobilePanelMode,
    highlightedLocationId,
    setHighlightedLocationId,
    resultsPanelRef,
    backButtonRef,
    panelOpen,
    openMobileSheet,
    openMobileFullList,
    closeMobilePanel,
    selectLocation,
    selectListing,
    backToResults,
    selectOffer,
    registerOfferTrigger,
    closeOfferDetail,
    selectedFeature,
  } = useMapSelection(mapQuery.data?.features, isMobile, announceSelection);
  // The button that opened the sheet / rail disappears on activation.
  // Transfer keyboard focus to the corresponding control in the new view.
  const panelControl = useRef<HTMLButtonElement>(null);
  const changingPanel = useRef(false);
  function switchPanel(change: () => void) {
    changingPanel.current = true;
    change();
  }
  useEffect(() => {
    if (changingPanel.current) {
      panelControl.current!.focus({ preventScroll: true });
      changingPanel.current = false;
    }
  }, [panelOpen, mobilePanelMode]);
  const [mapFailed, setMapFailed] = useState(false);
  const [liveAnnouncement, setLiveAnnouncement] = useState<string | null>(null);
  const [filtersOpen, setFiltersOpen] = useState(false);
  const filtersDialogRef = useRef<HTMLDialogElement | null>(null);
  const openAuthRef = useRef<AuthOpener>(
    /* v8 ignore next -- Initial no-op has no behavior; UserToolbar registers the opener in its effect. */
    () => undefined,
  );
  const registerAuthOpener = useCallback((open: AuthOpener) => {
    openAuthRef.current = open;
  }, []);

  useEffect(() => {
    const dialog = filtersDialogRef.current;
    /* v8 ignore if -- React assigns this unconditional dialog ref before effects. */
    if (dialog === null) return;
    if (filtersOpen && !dialog.open) {
      if (typeof dialog.showModal === "function") dialog.showModal();
    }
    if (!filtersOpen && dialog.open) {
      dialog.close();
    }
  }, [filtersOpen]);

  const reduceMotion = usePrefersReducedMotion();
  const {
    accountQuery,
    signedIn,
    effectiveLastVisitAt,
    favoriteIds,
    toggleFavorite,
  } = useExplorerAccount();
  const offersQuery = useQuery<LocationOfferPage>({
    queryKey: [
      "location-offers",
      selectedId,
      filtersOnlySearch,
      searchState.bbox,
    ],
    enabled: selectedId !== null,
    // Recentering can finish while the drawer is open. Keep the opener
    // mounted during a viewport refresh, never across locations or filters.
    placeholderData: (previous, query) =>
      query?.queryKey[1] === selectedId &&
      query.queryKey[2] === filtersOnlySearch
        ? previous
        : undefined,
    queryFn: async ({ signal }) => {
      if (selectedId === null) throw new Error("missing location");
      const result = await fetchLocationOffers(selectedId, mapQueryParams, {
        signal,
      });
      if (result.state === "error") throw new Error("offers");
      return result.data;
    },
  });
  const offerDetailQuery = useQuery({
    queryKey: ["offer-detail", selectedOfferId],
    enabled: selectedOfferId !== null,
    queryFn: async ({ signal }) => {
      if (selectedOfferId === null) throw new Error("missing offer");
      const result = await fetchOfferDetail(selectedOfferId, { signal });
      if (result.state === "not_found") throw new OfferNotFoundError();
      if (result.state === "error") throw new Error("offer-detail");
      return result.data;
    },
  });
  useEffect(() => {
    if (!signedIn || selectedOfferId === null || !offerDetailQuery.isSuccess) {
      return;
    }
    void markOfferViewed(selectedOfferId);
  }, [
    offerDetailQuery.dataUpdatedAt,
    offerDetailQuery.isSuccess,
    selectedOfferId,
    signedIn,
  ]);

  const announcedListingCountRef = useRef<number | null>(null);
  useEffect(() => {
    if (!listingPagesSettled) return;
    if (announcedListingCountRef.current === listingCount) return;
    announcedListingCountRef.current = listingCount;
    setLiveAnnouncement(t("listingCountAnnouncement", { count: listingCount }));
  }, [listingCount, listingPagesSettled, t]);

  function announceSelection(name: string) {
    setLiveAnnouncement(t("locationSelectedAnnouncement", { name }));
  }

  function retryMap() {
    setMapFailed(false);
    void mapQuery.refetch();
  }

  const offers: OfferState =
    selectedId === null
      ? { status: "idle" }
      : offersQuery.isPending
        ? { status: "loading" }
        : offersQuery.isError || offersQuery.data === undefined
          ? { status: "error" }
          : { status: "ready", data: offersQuery.data };
  const map = mapQuery.data;
  const explorerClassName = [
    "map-explorer",
    !isMobile && !sidebarOpen ? "map-explorer-collapsed" : "",
    isMobile ? "map-explorer-mobile" : "",
    isMobile ? `map-panel-${mobilePanelMode}` : "",
  ]
    .filter(Boolean)
    .join(" ");

  const appliedFilterCount = useMemo(
    () => countAppliedGroups(searchState),
    [searchState],
  );

  return (
    <section className="map-explorer-shell" aria-label={t("explorerLabel")}>
      <LiveAnnouncement message={liveAnnouncement} />
      <header className="app-bar">
        <Wordmark name={t("brand")} href={href("/", canonicalSearch)} />
        <nav className="app-nav">
          <a aria-current="page" href={href("/", canonicalSearch)}>
            <Icon name="map" />
            {t("mapView")}
          </a>
          <a
            href={href("/statistics", canonicalSearch)}
            aria-label={t("statistics")}
          >
            <Icon name="chart" />
            <span>{t("statistics")}</span>
          </a>
        </nav>
        <span className="app-bar-spacer" />
        <button
          className="filters-toggle"
          type="button"
          aria-haspopup="dialog"
          aria-expanded={filtersOpen}
          onClick={() => setFiltersOpen(true)}
        >
          <Icon name="filters" />
          <span>{t("filtersButton")}</span>
          {appliedFilterCount > 0 ? (
            <span className="filters-toggle-count">{appliedFilterCount}</span>
          ) : null}
        </button>
        <UserToolbar
          onSelectFavorite={selectLocation}
          onRegisterAuthOpener={registerAuthOpener}
        />
      </header>
      <div className={explorerClassName}>
        <aside
          id="explorer-sidebar"
          className={`explorer-sidebar${panelOpen ? "" : " explorer-sidebar-collapsed"}`}
          aria-label={t("panelLabel")}
          inert={!panelOpen}
        >
          {isMobile ? (
            <div className="mobile-panel-toolbar">
              {mobilePanelMode === "sheet" ? (
                <button
                  type="button"
                  onClick={() => switchPanel(openMobileFullList)}
                >
                  <Icon name="list" />
                  {t("mobileFullList")}
                </button>
              ) : null}
              <button
                type="button"
                ref={panelOpen ? panelControl : null}
                onClick={() => switchPanel(closeMobilePanel)}
              >
                <Icon name="map" />
                {t("mobileShowMap")}
              </button>
            </div>
          ) : null}
          <div className="panel-heading">
            {selectedId === null ? (
              <div className="listing-count">
                <h2>{t("listingCount", { count: effectiveListingCount })}</h2>
                <span>{t("resultsScope")}</span>
              </div>
            ) : (
              <button
                ref={backButtonRef}
                className="back-to-results"
                type="button"
                onClick={backToResults}
              >
                <Icon name="left" />
                {t("backToResults")}
              </button>
            )}
            {isMobile ? null : (
              <button
                className="sidebar-toggle"
                type="button"
                aria-label={t("hidePanel")}
                title={t("hidePanel")}
                aria-expanded={sidebarOpen}
                aria-controls="explorer-sidebar"
                ref={panelOpen ? panelControl : null}
                onClick={() => switchPanel(() => setSidebarOpen(false))}
              >
                <Icon name="left" />
              </button>
            )}
          </div>
          <AppliedFilterChips
            state={searchState}
            quickFilters={quickFiltersQuery.data ?? []}
            quickFiltersLoading={quickFiltersQuery.isPending}
            lastVisitAt={effectiveLastVisitAt}
            onRemoveGroup={removeFilterGroup}
            onToggleQuickFilter={toggleQuickFilter}
            onToggleLastVisit={toggleLastVisit}
            onOpenFilters={() => setFiltersOpen(true)}
          />

          {selectedId === null ? (
            <section
              key="listings"
              tabIndex={-1}
              ref={resultsPanelRef}
              className="results-panel"
              aria-label={t("listingsLabel")}
            >
              {listingsQuery.isFetching && effectiveListings.length > 0 ? (
                <p className="results-status" role="status">
                  {t("updating")}
                </p>
              ) : null}
              {listingsQuery.isError ? (
                <div className="results-status state-error" role="alert">
                  <p>{t("listingsError")}</p>
                  <button
                    className="retry-button"
                    type="button"
                    onClick={() => void listingsQuery.refetch()}
                  >
                    {t("retry")}
                  </button>
                </div>
              ) : null}
              {listingsQuery.isPending ? (
                <>
                  <p className="results-status" role="status">
                    {t("loading")}
                  </p>
                  <ul className="location-list" aria-hidden="true">
                    {Array.from({ length: 5 }, (_, index) => (
                      <li className="listing-skeleton" key={index} />
                    ))}
                  </ul>
                </>
              ) : null}
              {listingPagesSettled && listings.length === 0 ? (
                <div className="results-status" role="status">
                  <p>{t("listingsEmpty")}</p>
                  <div className="empty-actions">
                    <button type="button" onClick={clearFiltersOnly}>
                      {t("clearFilters")}
                    </button>
                    <button type="button" onClick={resetMapView}>
                      {t("resetMap")}
                    </button>
                  </div>
                </div>
              ) : null}
              {effectiveListings.length > 0 ? (
                <>
                  <ul className="location-list" aria-label={t("listingsLabel")}>
                    {effectiveListings.map((listing) => (
                      <ListingCard
                        key={listing.id}
                        listing={listing}
                        selected={listing.id === selectedListingId}
                        highlighted={
                          listing.location.id === highlightedLocationId
                        }
                        starred={favoriteIds.has(String(listing.location.id))}
                        showStar={signedIn}
                        onSelect={selectListing}
                        onHighlight={setHighlightedLocationId}
                        onToggleStar={toggleFavorite}
                      />
                    ))}
                  </ul>
                  {listingsQuery.hasNextPage ? (
                    <button
                      className="load-more"
                      type="button"
                      disabled={listingsQuery.isFetchingNextPage}
                      onClick={() => void listingsQuery.fetchNextPage()}
                    >
                      {listingsQuery.isFetchingNextPage
                        ? t("loadingMore")
                        : t("loadMore")}
                    </button>
                  ) : null}
                </>
              ) : null}
              <UnmappedListings
                query={mapQueryParams}
                onOfferTrigger={registerOfferTrigger}
                onSelectOffer={selectOffer}
                favoriteIds={favoriteIds}
                signedIn={signedIn}
                onToggleStar={toggleFavorite}
              />
            </section>
          ) : (
            <section
              key={selectedId}
              className="results-panel"
              aria-label={t("locationsLabel")}
            >
              <OfferPanel
                feature={selectedFeature}
                offers={offers}
                onRetry={() => void offersQuery.refetch()}
                onSelectOffer={selectOffer}
                onOfferTrigger={registerOfferTrigger}
              />
            </section>
          )}
        </aside>

        <div
          className="map-region"
          inert={isMobile && mobilePanelMode === "full"}
        >
          {mapFailed ? (
            <div className="map-fallback" role="status">
              <strong>{t("mapUnavailable")}</strong>
              <span>{t("listStillAvailable")}</span>
              <button type="button" onClick={retryMap}>
                {t("retryMap")}
              </button>
            </div>
          ) : map ? (
            <>
              <WarsawMap
                key="warsaw-map"
                bbox={searchState.bbox}
                data={map}
                selectedId={selectedId}
                highlightedId={highlightedLocationId}
                focusTarget={focusTarget}
                loadingLabel={t("mapLoading")}
                onSelect={selectLocation}
                onFailure={() => setMapFailed(true)}
                onViewportChange={handleViewportChange}
                reduceMotion={reduceMotion}
              />
              <div className="map-key">
                <span>{t("buildingPin")}</span>
                <span>{t("approximatePin")}</span>
              </div>
            </>
          ) : (
            <div
              className={`map-fallback${mapQuery.isError ? " state-error" : ""}`}
              role={mapQuery.isError ? "alert" : "status"}
            >
              <strong>{mapQuery.isError ? t("error") : t("loading")}</strong>
              {mapQuery.isError ? (
                <>
                  <span>{t("filtersPreserved")}</span>
                  <button type="button" onClick={retryMap}>
                    {t("retryMap")}
                  </button>
                </>
              ) : null}
            </div>
          )}
          {!sidebarOpen && !isMobile ? (
            <button
              className="sidebar-toggle sidebar-toggle-floating"
              type="button"
              aria-label={t("showPanel")}
              title={t("showPanel")}
              aria-expanded={false}
              aria-controls="explorer-sidebar"
              ref={panelControl}
              onClick={() => switchPanel(() => setSidebarOpen(true))}
            >
              <Icon name="right" />
            </button>
          ) : null}
          {isMobile && mobilePanelMode === "map" ? (
            <div
              className="mobile-results-bar"
              role="region"
              aria-label={t("mobileResultsBarLabel")}
            >
              <button
                type="button"
                ref={panelControl}
                aria-expanded={false}
                aria-controls="explorer-sidebar"
                onClick={() => switchPanel(openMobileSheet)}
              >
                <Icon name="list" />
                {t("mobileShowListings", { count: effectiveListingCount })}
              </button>
            </div>
          ) : null}
        </div>
      </div>
      <dialog
        ref={filtersDialogRef}
        className="filter-drawer"
        aria-label={t("filtersTitle")}
        onClose={() => setFiltersOpen(false)}
        onClick={(event) => {
          if (event.target === filtersDialogRef.current) {
            setFiltersOpen(false);
          }
        }}
      >
        <div className="filter-drawer-body">
          {filtersOpen ? (
            <MapFilterControls
              onDismiss={() => setFiltersOpen(false)}
              key={filtersOnlySearch}
              facets={facetsQuery.data ?? null}
              facetsError={facetsQuery.isError}
              facetsLoading={facetsQuery.isPending}
              state={searchState}
              onApply={(nextState) => {
                navigate({ ...nextState, bbox: searchState.bbox }, "push");
                setFiltersOpen(false);
              }}
              onClear={() => {
                navigate(DEFAULT_MAP_SEARCH_STATE, "push");
                setFiltersOpen(false);
              }}
            />
          ) : null}
        </div>
      </dialog>
      <OfferDetailDrawer
        open={selectedOfferId !== null}
        offerId={selectedOfferId}
        matchesFilters={selectedOfferMatchesFilters}
        detailQuery={offerDetailQuery}
        account={accountQuery.data}
        onClose={closeOfferDetail}
        onRetry={
          selectedOfferId ? () => void offerDetailQuery.refetch() : undefined
        }
        onRequestSignIn={() => openAuthRef.current({ mode: "login" })}
        onRequestPasswordChange={() =>
          openAuthRef.current({ mode: "password" })
        }
        returnFocusRef={offerTriggerRef}
      />
    </section>
  );
}
