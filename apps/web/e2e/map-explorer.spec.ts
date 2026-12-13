import { expect, test } from "@playwright/test";

import { installSyntheticCatalog } from "./helpers/catalog-mocks";
import { OFFER_ID, offerDetailVerified } from "./synthetic-catalog";

test.describe("map explorer critical path", () => {
  for (const width of [390, 1280]) {
    test(`dismisses one dialog at a time and keeps the offer when following links at ${width}px`, async ({
      page,
      context,
    }) => {
      await page.setViewportSize({ width, height: 800 });
      await installSyntheticCatalog(page);
      const website = "https://example.test/plan";
      await context.route(website, (route) =>
        route.fulfill({ body: "Floor plan", contentType: "text/html" }),
      );
      await page.route(`**/api/v1/offers/${OFFER_ID}`, (route) =>
        route.fulfill({
          json: {
            ...offerDetailVerified,
            property_type: "apartment",
            public_source_text: `Plan (${website}).`,
            media: [
              {
                media_asset_id: "photo",
                media_type: "image",
                thumbnail_url: "/icon.png?thumb",
                content_url: "/icon.png?full",
              },
            ],
          },
        }),
      );
      await page.goto("/");
      const button = (name: string | RegExp) =>
        page.getByRole("button", { name });
      if (width === 390) await button(/Show .*listing/).click();
      const listing = button(/Synthetic Central Residence/i);
      await listing.click();
      const offer = button(/View offer details for development/);
      await offer.click();
      const photo = button("Open media item 1");
      await photo.click();
      const viewer = page.getByRole("dialog", { name: "Offer media viewer" });
      const image = viewer.getByRole("img");
      await expect(image).toHaveAttribute("src", "/icon.png?full");
      await image.click();
      await expect(viewer).toBeVisible();
      await page.mouse.click(10, 10);
      await expect(photo).toBeFocused();
      await photo.click();
      await button("Close media viewer").click();
      await expect(photo).toBeFocused();
      await photo.click();
      await page.keyboard.press("Escape");
      await expect(photo).toBeFocused();

      const reveal = button("Sign in to reveal");
      await reveal.click();
      await expect(page.getByLabel(/^Username/)).toBeFocused();
      await page.keyboard.press("Escape");
      await expect(reveal).toBeFocused();
      const popup = page.waitForEvent("popup");
      await page.getByRole("link", { name: website }).click();
      const plan = await popup;
      await expect(plan).toHaveURL(website);
      expect(await plan.evaluate(() => window.opener)).toBeNull();
      await plan.close();
      await expect(photo).toBeVisible();
      if (width === 390) await button("Close offer detail").click();
      else await page.mouse.click(10, 10);
      await expect(offer).toBeFocused();
      await button("Back to results").click();
      await expect(listing).toBeFocused();
    });
  }

  test("retains the mobile offer button during a slow viewport refresh", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 800 });
    await installSyntheticCatalog(page);
    await page.goto("/");
    const button = (name: RegExp) => page.getByRole("button", { name });
    await button(/Show .*listing/).click();
    await button(/Synthetic Central Residence/i).click();
    const opener = button(/View offer details for development/);
    await opener.click();
    await expect(button(/Close offer detail/)).toBeVisible();

    const pending = Promise.withResolvers<void>();
    const release = Promise.withResolvers<void>();
    await page.route("**/api/v1/locations/*/offers?*", async (route) => {
      pending.resolve();
      await release.promise;
      await route.fallback();
    });
    // Reproduce the debounced URL update from the map's recenter animation.
    await page.evaluate(() => {
      history.replaceState(null, "", "/?bbox=20.8,52.1,21.2,52.3");
    });
    await pending.promise;
    const refreshed = page.waitForResponse("**/api/v1/locations/*/offers?*");
    try {
      await page.keyboard.press("Escape");
      await expect(opener).toBeFocused();
    } finally {
      release.resolve();
      await refreshed;
    }
    await expect(opener).toBeFocused();
  });

  test("filters listings from the previous browser visit", async ({ page }) => {
    const priorVisit = "2026-08-26T08:30:00.000Z";
    await page.addInitScript(
      ({ key, value }) => window.localStorage.setItem(key, value),
      { key: "wef:last-visit-started-at", value: priorVisit },
    );
    await installSyntheticCatalog(page, "ready");
    await page.goto("/");

    const lastVisitFilter = page.getByRole("button", {
      name: "New since last visit",
    });
    await expect(lastVisitFilter).toBeEnabled();
    await lastVisitFilter.click();

    await expect
      .poll(() => new URL(page.url()).searchParams.get("published_from"))
      .toBe(priorVisit);
  });

  test("selects a location, opens offer detail with verified Telegram link", async ({
    page,
  }) => {
    await installSyntheticCatalog(page, "ready");
    await page.goto("/");

    await expect(
      page.getByRole("button", { name: /Synthetic Central Residence/i }),
    ).toBeVisible({ timeout: 30_000 });

    await page
      .getByRole("button", { name: /Synthetic Central Residence/i })
      .click();

    await expect(
      page.getByRole("button", {
        name: "View offer details for development · primary",
      }),
    ).toBeVisible();

    await page
      .getByRole("button", {
        name: "View offer details for development · primary",
      })
      .click();

    await expect(page.getByTestId("offer-detail-overlay")).toBeVisible();
    await expect(
      page.getByRole("link", { name: "Open in Telegram" }),
    ).toBeVisible();
    await expect(
      page.getByRole("link", { name: "Open in Telegram" }),
    ).toHaveAttribute("href", "https://t.me/elestate_warszawa/42");
  });

  test("shows missing verified link fallback for offers without a public URL", async ({
    page,
  }) => {
    await installSyntheticCatalog(page, "ready");
    await page.goto("/");

    await page
      .getByRole("button", { name: /Synthetic Central Residence/i })
      .click();
    await page
      .getByRole("button", {
        name: "View offer details for secondary · no verified link",
      })
      .click();

    await expect(page.getByTestId("offer-detail-overlay")).toBeVisible();
    await expect(
      page.getByRole("link", { name: "Open in Telegram" }),
    ).toHaveCount(0);
    await expect(
      page.getByText(/No verified public link is available/i),
    ).toBeVisible();
  });

  test("keeps filters messaging when the map API fails", async ({ page }) => {
    await installSyntheticCatalog(page, "map_error");
    await page.goto("/");

    await expect(
      page.getByText("Map data is unavailable right now.").first(),
    ).toBeVisible({ timeout: 30_000 });
    await expect(page.getByRole("button", { name: "Retry map" })).toBeVisible();
  });

  test("keeps the map and panel toggle visible when the sidebar is collapsed", async ({
    page,
  }) => {
    await installSyntheticCatalog(page, "ready");
    await page.goto("/");

    await expect(
      page.getByRole("button", { name: /Synthetic Central Residence/i }),
    ).toBeVisible({ timeout: 30_000 });

    await page.getByRole("button", { name: "Hide panel" }).click();

    // CI intentionally disables MapLibre, so assert the layout-owned map
    // region rather than the optional canvas. The collapsed-grid regression
    // reduced this region to zero width regardless of map availability.
    await expect(page.locator(".map-region")).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Show panel" }),
    ).toBeVisible();
  });

  test("does not re-enter map rendering during rapid sidebar resizes", async ({
    page,
  }) => {
    const pageErrors: string[] = [];
    page.on("pageerror", (error) => pageErrors.push(error.message));
    await installSyntheticCatalog(page, "ready");
    await page.goto("/");

    await expect(
      page.getByRole("button", { name: /Synthetic Central Residence/i }),
    ).toBeVisible({ timeout: 30_000 });

    for (let index = 0; index < 4; index += 1) {
      await page.getByRole("button", { name: "Hide panel" }).click();
      await page.getByRole("button", { name: "Show panel" }).click();
    }
    await page.waitForTimeout(500);

    expect(
      pageErrors.filter((message) =>
        message.includes("Attempting to run(), but is already running"),
      ),
    ).toEqual([]);
  });
});
