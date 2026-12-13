import { act, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as catalogApi from "@/lib/catalog-api";
import * as historyApi from "@/lib/view-history-api";
import {
  listingPage,
  navigation,
  renderExplorer,
  setNavigationHref,
  setupMapExplorer,
} from "./map-explorer.test-support";

const original = listingPage.items[0]!;
const sparse: catalogApi.ViewportListing = {
  ...original,
  id: "sparse",
  data_confidence: "partial",
  data_origin: "ai_assisted",
  price_min_minor: null,
  price_max_minor: null,
  parking_included_in_price: true,
  area_min_sqm: null,
  area_max_sqm: null,
  rooms_min: null,
  rooms_max: null,
  location: { ...original.location, district: null },
};

function showListings(...items: catalogApi.ViewportListing[]) {
  vi.mocked(catalogApi.fetchViewportListings).mockResolvedValue({
    state: "ready",
    data: { items, matching_count: items.length, next_cursor: null },
  });
}

function compare(count: number) {
  return screen.getByRole("button", { name: `compareOpen:${count}` });
}

describe("map offer comparison", () => {
  setupMapExplorer();

  it("limits the selection by offer, independently of favorite locations and card clicks", async () => {
    const user = userEvent.setup();
    showListings(
      original,
      sparse,
      { ...original, id: "third" },
      { ...original, id: "fourth" },
    );
    renderExplorer();
    const [first, second, third, fourth] =
      await screen.findAllByRole("checkbox");
    await user.click(first!);
    await user.click(second!);
    await user.click(third!);
    expect(fourth).toBeDisabled();
    expect(second).toBeEnabled();
    await user.click(second!);
    expect(fourth).toBeEnabled();
    await user.click(fourth!);
    await user.click(compare(3));
    const dialog = within(screen.getByRole("dialog"));
    expect(dialog.getAllByRole("columnheader")).toHaveLength(3);
    expect(dialog.queryByText("partialData")).toBeNull();
    await user.click(dialog.getByText("compareBrowse"));
    expect(screen.queryByRole("dialog")).toBeNull();
    await user.click(compare(3));
    await user.click(screen.getByText("compareClear"));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.getByRole("region", { name: "listingsLabel" })).toHaveFocus();
    expect(screen.queryAllByRole("checkbox", { checked: true })).toHaveLength(
      0,
    );
    expect(catalogApi.fetchLocationOffers).not.toHaveBeenCalled();
    expect(historyApi.markOfferViewed).not.toHaveBeenCalled();
    expect(navigation.push).not.toHaveBeenCalled();
  });

  it("keeps dated public summaries across pans, filters and empty results", async () => {
    const user = userEvent.setup();
    renderExplorer();
    await user.click(await screen.findByRole("checkbox"));
    showListings(sparse);
    act(() => setNavigationHref("/?bbox=20.8,52.1,21.2,52.3"));
    await screen.findByText("partialData");
    await user.click(screen.getByRole("checkbox"));
    showListings();
    act(() => setNavigationHref("/?rooms=4"));
    await screen.findByText("listingsEmpty");
    await user.click(compare(2));
    const table = within(screen.getByRole("table"));
    expect(table.getByText("PLN 800,000 – PLN 1,250,000")).toBeVisible();
    expect(table.getByText("35.00–71.50 m²")).toBeVisible();
    expect(table.getByText("1–3")).toBeVisible();
    expect(table.getByText("partialData")).toBeVisible();
    expect(table.getByText("aiAssistedData")).toBeVisible();
    expect(table.getByText("compareIncluded")).toBeVisible();
    expect(table.getAllByText("locationConfidenceLimited")).toHaveLength(2);
    expect(
      within(table.getAllByRole("row")[1]!).getByText("compareUnknown"),
    ).toBeVisible();
    expect(table.getAllByRole("time")[0]).toHaveAttribute(
      "datetime",
      original.published_at,
    );

    await user.click(table.getAllByRole("button")[1]!);
    expect(table.queryByText("partialData")).toBeNull();
    expect(screen.getByText("compareBrowse")).toHaveFocus();
    expect(screen.getByText(/compareHint/)).toBeVisible();
    await user.click(screen.getByRole("button", { name: "compareClose" }));
    await user.click(compare(1));
    await user.click(screen.getByRole("button", { name: "compareRemove" }));
    expect(screen.queryByRole("dialog")).toBeNull();
    expect(screen.queryByRole("button", { name: /compareOpen/ })).toBeNull();
    expect(screen.getByRole("region", { name: "listingsLabel" })).toHaveFocus();
  });
});
