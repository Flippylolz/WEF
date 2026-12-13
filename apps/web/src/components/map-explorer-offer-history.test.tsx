import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as catalogApi from "@/lib/catalog-api";
import {
  offerPage,
  renderExplorer,
  setNavigationHref,
  setupMapExplorer,
} from "./map-explorer.test-support";

const firstPage = { ...offerPage, next_cursor: "v1.opaque" };
const previous = {
  ...offerPage.items[0]!,
  id: "20000000-0000-4000-8000-000000000002",
  display_name: "Earlier publication",
  matches_filters: false,
};

function requestPages() {
  const pending =
    Promise.withResolvers<catalogApi.ApiResult<catalogApi.LocationOfferPage>>();
  vi.mocked(catalogApi.fetchLocationOffers)
    .mockResolvedValueOnce({ state: "ready", data: firstPage })
    .mockReturnValueOnce(pending.promise);
  return pending;
}

async function showHistory() {
  const user = userEvent.setup();
  const { queryClient } = renderExplorer();
  await user.click(await screen.findByRole("button", { name: "select-pin" }));
  const more = await screen.findByRole("button", { name: "loadMoreOffers:1" });
  return { user, queryClient, more };
}

describe("selected location offer history", () => {
  setupMapExplorer();

  it("appends only on request, retries the same cursor and focuses the first new card", async () => {
    setNavigationHref("/?rooms=2&district=wola");
    const pending = requestPages();
    const { user, more } = await showHistory();
    expect(catalogApi.fetchLocationOffers).toHaveBeenCalledOnce();
    const first = screen.getByText("development · primary");
    more.focus();
    await user.keyboard("{Enter}");
    expect(
      await screen.findByRole("button", { name: "loadingMore" }),
    ).toHaveAttribute("aria-disabled", "true");
    await user.keyboard("{Enter}");
    expect(catalogApi.fetchLocationOffers).toHaveBeenCalledTimes(2);
    pending.resolve({ state: "error" });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "moreOffersError",
    );
    expect(first).toBeVisible();
    expect(more).toHaveFocus();
    vi.mocked(catalogApi.fetchLocationOffers).mockResolvedValueOnce({
      state: "ready",
      data: {
        ...offerPage,
        items: [
          { ...offerPage.items[0]!, display_name: "Revised publication" },
          previous,
        ],
      },
    });
    await user.click(screen.getByRole("button", { name: "retry" }));
    expect(await screen.findByText("Earlier publication")).toBeVisible();
    expect(screen.getByText("Revised publication")).toBeVisible();
    expect(screen.getByText("nonMatchingOffer")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(more).not.toBeInTheDocument();
    const triggers = screen.getAllByRole("button", {
      name: "viewOfferDetails",
    });
    expect(triggers).toHaveLength(2);
    expect(triggers[1]).toHaveFocus();
    for (const n of [2, 3]) {
      expect(catalogApi.fetchLocationOffers).toHaveBeenNthCalledWith(
        n,
        "10000000-0000-4000-8000-000000000001",
        {
          bbox: catalogApi.DEFAULT_BBOX,
          rooms: [2],
          district: ["wola"],
          cursor: firstPage.next_cursor,
        },
        { signal: expect.any(AbortSignal) },
      );
    }
  });

  it("keeps a failed append retryable with the fresh cursor after recentering", async () => {
    const pending = requestPages();
    const { user, more } = await showHistory();
    await user.click(more);
    pending.resolve({ state: "error" });
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "moreOffersError",
    );

    const bbox = "20.8,52.1,21.2,52.3";
    vi.mocked(catalogApi.fetchLocationOffers)
      .mockResolvedValueOnce({
        state: "ready",
        data: { ...firstPage, next_cursor: "v1.new" },
      })
      .mockResolvedValueOnce({
        state: "ready",
        data: { ...offerPage, items: [...firstPage.items, previous] },
      });
    act(() => setNavigationHref("/?bbox=" + bbox));
    await waitFor(() =>
      expect(catalogApi.fetchLocationOffers).toHaveBeenCalledTimes(3),
    );
    await waitFor(() => expect(more).toHaveAttribute("aria-disabled", "false"));
    expect(more).toHaveAccessibleName("retry");
    expect(more).toHaveFocus();
    expect(screen.getByRole("alert")).toHaveTextContent("moreOffersError");
    await user.keyboard("{Enter}");
    expect(await screen.findByText("Earlier publication")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(catalogApi.fetchLocationOffers).toHaveBeenLastCalledWith(
      expect.any(String),
      { bbox, cursor: "v1.new" },
      { signal: expect.any(AbortSignal) },
    );
  });

  it("does not steal focus if the visitor moved while waiting", async () => {
    const pending = requestPages();
    const { user, more } = await showHistory();
    await user.click(more);
    const first = screen.getByRole("button", { name: "viewOfferDetails" });
    await user.tab({ shift: true });
    expect(first).toHaveFocus();
    pending.resolve({
      state: "ready",
      data: { ...offerPage, items: [previous] },
    });
    expect(await screen.findByText("Earlier publication")).toBeVisible();
    expect(first).toHaveFocus();
  });

  it("keeps keyboard focus on the last card when a final page has become empty", async () => {
    const pending = requestPages();
    const { user, more } = await showHistory();
    more.focus();
    await user.keyboard("{Enter}");
    pending.resolve({
      state: "ready",
      data: { ...offerPage, items: [], total_count: 1 },
    });
    await waitFor(() => expect(more).not.toBeInTheDocument());
    expect(
      screen.getByRole("button", { name: "viewOfferDetails" }),
    ).toHaveFocus();
  });

  it("keeps cards on a failed refresh, withholds the stale cursor and recovers on a later pan", async () => {
    vi.mocked(catalogApi.fetchLocationOffers)
      .mockResolvedValueOnce({ state: "ready", data: firstPage })
      .mockResolvedValueOnce({ state: "error" })
      .mockResolvedValueOnce({
        state: "ready",
        data: { ...offerPage, items: [previous] },
      });
    const { more } = await showHistory();
    act(() => setNavigationHref("/?bbox=20.8,52.1,21.2,52.3"));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "offersRefreshError",
    );
    expect(more).not.toBeInTheDocument();
    expect(screen.getByText("development · primary")).toBeVisible();
    expect(screen.getByRole("button", { name: "retry" })).toBeEnabled();
    act(() => setNavigationHref("/?bbox=20.7,52.1,21.2,52.3"));
    expect(await screen.findByText("Earlier publication")).toBeVisible();
    expect(screen.queryByRole("alert")).toBeNull();
    expect(catalogApi.fetchLocationOffers).toHaveBeenCalledTimes(3);
  });

  it("replays the loaded pages from fresh cursors when recentering finishes during an append", async () => {
    const pending = requestPages();
    const { user, queryClient, more } = await showHistory();
    await user.click(more);
    const bbox = "20.8,52.1,21.2,52.3";
    act(() => setNavigationHref("/?bbox=" + bbox));
    vi.mocked(catalogApi.fetchLocationOffers)
      .mockResolvedValueOnce({
        state: "ready",
        data: { ...firstPage, next_cursor: "v1.new" },
      })
      .mockResolvedValueOnce({
        state: "ready",
        data: {
          ...offerPage,
          items: [{ ...previous, display_name: "Refreshed publication" }],
        },
      });
    pending.resolve({
      state: "ready",
      data: { ...offerPage, items: [previous] },
    });
    expect(await screen.findByText("Refreshed publication")).toBeVisible();
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    expect(catalogApi.fetchLocationOffers).toHaveBeenCalledTimes(4);
    expect(catalogApi.fetchLocationOffers).toHaveBeenNthCalledWith(
      3,
      expect.any(String),
      { bbox },
      { signal: expect.any(AbortSignal) },
    );
    expect(catalogApi.fetchLocationOffers).toHaveBeenNthCalledWith(
      4,
      expect.any(String),
      { bbox, cursor: "v1.new" },
      { signal: expect.any(AbortSignal) },
    );
    expect(
      screen.getAllByRole("button", { name: "viewOfferDetails" })[1],
    ).toHaveFocus();
  });

  it("does not reuse a pending cursor after a filter change", async () => {
    const pending = requestPages();
    const { queryClient, more } = await showHistory();
    fireEvent.click(more);
    const signal = vi.mocked(catalogApi.fetchLocationOffers).mock.calls[1]![2]!
      .signal;
    act(() => setNavigationHref("/?rooms=3"));
    await waitFor(() => expect(signal?.aborted).toBe(true));
    pending.resolve({
      state: "ready",
      data: { ...offerPage, items: [previous] },
    });
    await waitFor(() => expect(queryClient.isFetching()).toBe(0));
    expect(catalogApi.fetchLocationOffers).toHaveBeenLastCalledWith(
      expect.any(String),
      { bbox: catalogApi.DEFAULT_BBOX, rooms: [3] },
      { signal: expect.any(AbortSignal) },
    );
    expect(screen.queryByText("Earlier publication")).toBeNull();
    expect(more).not.toBeInTheDocument();
  });
});
