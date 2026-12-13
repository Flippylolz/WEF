import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { installSyntheticCatalog } from "./helpers/catalog-mocks";
import { viewportListings } from "./synthetic-catalog";

const source = viewportListings.items[0]!;
const listings = ["Park West", "River House", "Central Court"].map(
  (name, i) => ({
    ...source,
    id: `20000000-0000-4000-8000-00000000000${i + 1}`,
    data_confidence: i === 2 ? "partial" : "complete",
    data_origin: i === 2 ? "ai_assisted" : "parser",
    content_type: i === 2 ? "development" : "unit",
    property_type: "apartment",
    published_at: `2026-08-0${i + 1}T10:00:00Z`,
    location: {
      ...source.location,
      id: `10000000-0000-4000-8000-00000000000${i + 1}`,
      display_name: name,
      display_address: `Sample Street ${i + 2}, Warsaw`,
      confidence: "high",
      location_accuracy: {
        precision: i === 2 ? "street" : "building",
        label: i === 2 ? "Street" : "Building",
        validation_status: "accepted",
        uncertainty_reason: null,
      },
    },
    price_min_minor: [83_000_000, 99_500_000, 81_000_000][i],
    price_max_minor: [83_000_000, 99_500_000, null][i],
    area_min_sqm: ["49", "62", "47"][i],
    area_max_sqm: ["49", "62", "75"][i],
    rooms_min: i === 1 ? 3 : 2,
    rooms_max: i === 0 ? 2 : 3,
    floor_label: ["2", "5", null][i],
    parking_included_in_price: i === 1,
    parking_price_min_minor: i === 0 ? 4_500_000 : null,
    parking_price_max_minor: i === 0 ? 4_500_000 : null,
  }),
);

test.beforeEach(async ({ page }) => {
  await installSyntheticCatalog(page);
  await page.route("**/api/v1/listings?*", (route) =>
    route.fulfill({
      json: { items: listings, matching_count: 3, next_cursor: null },
    }),
  );
});

test("releases comparison modal focus when resizing hides the results panel", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 850 });
  await page.goto("/");
  const choice = page.getByRole("checkbox", { name: "Compare Park West" });
  await choice.check();
  const opener = page.getByRole("button", { name: "Compare 1 of 3 offers" });
  await opener.click();
  await expect(
    page.getByRole("dialog", { name: "Compare offers" }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 850 });
  await expect(page.locator("#explorer-sidebar")).toHaveAttribute("inert", "");
  await expect(page.locator("dialog[open]")).toHaveCount(0);
  await page.getByRole("button", { name: /Show .*listing/ }).click();
  await expect(choice).toBeChecked();
  await opener.click();
  await page.getByRole("button", { name: "Close comparison" }).click();
  await expect(opener).toBeFocused();
});

for (const width of [320, 390, 1280]) {
  test(`compares mapped offers and restores keyboard focus at ${width}px`, async ({
    page,
  }) => {
    await page.setViewportSize({ width, height: 850 });
    await page.goto("/");
    const button = (name: string | RegExp) =>
      page.getByRole("button", { name });
    if (width < 900) {
      await button(/Show .*listing/).click();
      await button("Full list").click();
    }
    const boxes = page.getByRole("checkbox", { name: /^Compare / });
    await boxes.nth(0).press("Space");
    await boxes.nth(1).check();
    await boxes.nth(2).check();
    const opener = button("Compare 3 of 3 offers");
    await opener.click();
    const dialog = page.getByRole("dialog", { name: "Compare offers" });
    await expect(dialog.getByRole("columnheader")).toHaveCount(3);
    await expect(dialog.getByText("≥ PLN 810,000")).toBeVisible();
    await expect(dialog.getByText("AI-assisted data")).toBeVisible();
    const table = dialog.getByRole("table");
    await expect(table).toBeInViewport();
    expect(
      await table.evaluate(
        (element) => element.scrollWidth <= element.parentElement!.clientWidth,
      ),
    ).toBe(true);
    const audit = await new AxeBuilder({ page })
      .withTags(["wcag2a", "wcag2aa", "wcag21aa"])
      .analyze();
    expect(
      audit.violations.map(({ id, nodes }) => [
        id,
        nodes.map((node) => node.target),
      ]),
    ).toEqual([]);
    await page.bringToFront();
    await page.keyboard.press("Escape");
    await expect(opener).toBeFocused();
    await opener.press("Enter");
    await button("Remove River House from comparison").click();
    await expect(dialog.getByRole("columnheader")).toHaveCount(2);
    await button("Clear comparison").click();
    await expect(dialog).toBeHidden();
    await expect(
      page.getByRole("region", { name: "Warsaw listings" }),
    ).toBeFocused();
    await expect(
      boxes.and(page.getByRole("checkbox", { checked: true })),
    ).toHaveCount(0);
  });
}
