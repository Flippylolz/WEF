import { expect, test } from "@playwright/test";

import type { Statistics } from "../src/lib/catalog-api";
import { installSyntheticCatalog } from "./helpers/catalog-mocks";

const endpoint = /\/api\/v1\/statistics(?:\?.*)?$/;
const sample = { count: 1, median_sqm_price_minor: 2_000_000, sqm_count: 1 };
const statistics: Statistics = {
  total_count: 1,
  price_count: 1,
  median_price_minor: 90_000_000,
  sqm_count: 1,
  median_sqm_price_minor: 2_000_000,
  area_count: 1,
  median_area_sqm: "45.00",
  monthly: [{ month: "2026-08", ...sample }],
  districts: [{ district: "Wola", ...sample }],
  rooms: [{ rooms: 2, count: 1 }],
  insights: {
    leading_district: null,
    leading_district_share_pct: null,
    peak_month: null,
    peak_month_count: null,
    most_common_rooms: null,
    most_common_rooms_count: null,
    price_p25_minor: null,
    price_p75_minor: null,
  },
};

test("narrow screens can apply and clear statistics filters", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 720 });
  await installSyntheticCatalog(page);
  await page.route(endpoint, (route) => route.fulfill({ json: statistics }));
  await page.goto("/statistics");
  await expect(
    page.getByRole("button", { name: "Filter by Wola" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);

  await page.getByRole("button", { name: "Filters", exact: true }).click();
  const drawer = page.getByRole("dialog", { name: "Filters" });
  await drawer.getByRole("checkbox", { name: "2 rooms" }).check();
  const filtered = page.waitForRequest((request) => {
    const url = new URL(request.url());
    return (
      url.pathname === "/api/v1/statistics" &&
      url.searchParams.get("rooms") === "2"
    );
  });
  await drawer.getByRole("button", { name: "Apply" }).click();
  await filtered;
  await expect(page).toHaveURL(/rooms=2/);
  await page.getByRole("button", { name: "Clear all" }).click();
  await expect(page).toHaveURL("/statistics");
});

test("failed statistics requests leave the map return link available", async ({
  page,
}) => {
  await installSyntheticCatalog(page);
  await page.route(endpoint, (route) => route.fulfill({ status: 503 }));
  await page.goto("/statistics?rooms=2");
  await expect(page.getByRole("main").getByRole("alert")).toBeVisible();
  await expect(page.getByRole("link", { name: "Back to map" })).toHaveAttribute(
    "href",
    "/?rooms=2",
  );
});
