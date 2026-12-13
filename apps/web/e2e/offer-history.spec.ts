import { expect, test } from "@playwright/test";

import { installSyntheticCatalog } from "./helpers/catalog-mocks";
import { locationOffers } from "./synthetic-catalog";

for (const width of [390, 1280]) {
  test(`retries offer history without losing the first page at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 800 });
    await installSyntheticCatalog(page);
    const cursor = "v1.opaque_-";
    let attempts = 0;
    await page.route("**/api/v1/locations/*/offers?*", async (route) => {
      const params = new URL(route.request().url()).searchParams;
      expect(params.get("limit")).toBe("20");
      expect(params.get("include_non_matching")).toBe("true");
      expect(params.get("rooms")).toBe("3");
      const next = params.has("cursor");
      if (next) {
        expect(params.get("cursor")).toBe(cursor);
        if (++attempts === 1) return route.fulfill({ status: 503 });
      }
      await route.fulfill({
        json: {
          items: next
            ? [{ ...locationOffers.items[1], matches_filters: false }]
            : Array.from({ length: 20 }, (_, i) => ({
                ...locationOffers.items[0],
                id: `20000000-0000-4000-8000-${String(i + 10).padStart(12, "0")}`,
              })),
          total_count: 21,
          matching_count: 20,
          next_cursor: next ? null : cursor,
        },
      });
    });
    await page.goto("/?rooms=3");
    const button = (name: string | RegExp) =>
      page.getByRole("button", { name });
    if (width === 390) await button(/Show .*listing/).click();
    await button(/Synthetic Central Residence/).click();
    const more = button("Load more offers · 20 of 21 shown");
    await expect(more).toBeEnabled();
    await more.click();
    await expect(page.getByText(/Couldn’t load more offers/)).toBeVisible();
    await expect(button(/View offer details/)).toHaveCount(20);
    await button("Try again").click();
    const added = button(/View offer details for secondary/);
    await expect(added).toBeFocused();
    await expect(added).toBeInViewport();
    await expect(button(/View offer details/)).toHaveCount(21);
    await expect(more).toHaveCount(0);
    await page.keyboard.press("Enter");
    await expect(button("Close offer detail")).toBeVisible();
    await page.keyboard.press("Escape");
    await expect(added).toBeFocused();
    // Recentering may also have refreshed the cursor chain.
    expect(attempts).toBeGreaterThanOrEqual(2);
  });
}
