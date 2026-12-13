"use client";

import { useInfiniteQuery, type InfiniteData } from "@tanstack/react-query";
import { useEffect } from "react";
import {
  fetchLocationOffers,
  type MapLocationQuery,
  type LocationOfferPage,
} from "@/lib/catalog-api";
import type { OfferState } from "./offer-panel";

class OfferRequestError extends Error {
  constructor(readonly bbox: string) {
    super("offers");
  }
}

type OfferPage = LocationOfferPage & { bbox: string };

function combineOffers({ pages }: InfiniteData<OfferPage>): OfferPage {
  // Live edits can move a post across a cursor. Keep one card and its
  // position, using the latest copy and the most recent totals.
  const items = new Map<string, LocationOfferPage["items"][number]>();
  for (const page of pages) {
    for (const item of page.items) items.set(item.id, item);
  }
  return { ...pages[pages.length - 1]!, items: Array.from(items.values()) };
}

export function useLocationOffers(
  selectedId: string | null,
  filtersOnlySearch: string,
  mapQueryParams: MapLocationQuery,
) {
  const offersQuery = useInfiniteQuery({
    queryKey: ["location-offers", selectedId, filtersOnlySearch],
    enabled: selectedId !== null,
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) => page.next_cursor,
    select: combineOffers,
    queryFn: async ({ pageParam, signal }) => {
      if (selectedId === null) throw new Error("missing location");
      const result = await fetchLocationOffers(
        selectedId,
        pageParam ? { ...mapQueryParams, cursor: pageParam } : mapQueryParams,
        { signal },
      );
      if (result.state === "error")
        throw new OfferRequestError(mapQueryParams.bbox);
      return { ...result.data, bbox: mapQueryParams.bbox };
    },
  });

  // The viewport affects matching, but a recenter should not discard older
  // pages or interrupt an append. Refetch the loaded depth from page one
  // with fresh cursors. A failure only suppresses retries for that viewport.
  const { data, error, isFetching, refetch } = offersQuery;
  const lastBbox = error instanceof OfferRequestError ? error.bbox : data?.bbox;
  const viewportChanged =
    lastBbox !== undefined && lastBbox !== mapQueryParams.bbox;
  useEffect(() => {
    if (viewportChanged && !isFetching) void refetch();
  }, [viewportChanged, isFetching, refetch]);

  const offers: OfferState =
    selectedId === null
      ? { status: "idle" }
      : offersQuery.isPending
        ? { status: "loading" }
        : !data || (offersQuery.isError && !data.items.length)
          ? { status: "error" }
          : {
              status: "ready",
              data,
              busy: isFetching || viewportChanged,
              refreshFailed: offersQuery.isRefetchError,
              loadMore: async () => {
                const result = await offersQuery.fetchNextPage({
                  cancelRefetch: false,
                });
                return result.isFetchNextPageError ? "error" : "ready";
              },
            };
  return { offers, retryOffers: () => void refetch() };
}
