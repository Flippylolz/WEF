import { fireEvent, render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { QueryProvider } from "@/components/query-provider";
import {
  navigation,
  setNavigationHref,
  setupMapExplorer,
} from "@/components/map-explorer.test-support";
import * as api from "@/lib/catalog-api";
import * as media from "@/lib/use-media-query";
import { StatisticsPage } from "./statistics-page";

const data: api.Statistics = {
  total_count: 14,
  price_count: 10,
  median_price_minor: 90400000,
  sqm_count: 9,
  median_sqm_price_minor: 2030000,
  area_count: 12,
  median_area_sqm: "42.50",
  monthly: [
    {
      month: "2026-03",
      count: 12,
      median_sqm_price_minor: 2030000,
      sqm_count: 9,
    },
    { month: "2026-04", count: 0, median_sqm_price_minor: null, sqm_count: 0 },
    { month: "2026-05", count: 2, median_sqm_price_minor: null, sqm_count: 0 },
  ],
  districts: [
    "Wola",
    "Mokotów",
    "Ochota",
    "Praga-Północ",
    "Wilanów",
    "Ursus",
    null,
  ].map((district, i) => ({
    district,
    count: i === 0 ? 8 : 1,
    median_sqm_price_minor: i === 0 ? 2030000 : null,
    sqm_count: i === 0 ? 8 : 0,
  })),
  rooms: [
    { rooms: 2, count: 9 },
    { rooms: 3, count: 3 },
    { rooms: null, count: 2 },
  ],
  insights: {
    leading_district: "Wola",
    leading_district_share_pct: 57,
    peak_month: "2026-03",
    peak_month_count: 12,
    most_common_rooms: 2,
    most_common_rooms_count: 9,
    price_p25_minor: 65000000,
    price_p75_minor: 130000000,
  },
};

function setup(url = "/statistics", sample = data) {
  setNavigationHref(url);
  const stats = vi
    .spyOn(api, "fetchStatistics")
    .mockResolvedValue({ state: "ready", data: sample });
  return {
    stats,
    user: userEvent.setup(),
    start: () =>
      render(
        <QueryProvider>
          <StatisticsPage />
        </QueryProvider>,
      ),
  };
}

describe("catalog statistics", () => {
  setupMapExplorer();

  it.each([
    ["39rem", 4],
    ["75rem", 12],
  ] as const)(
    "shows recent months first and pages through history at %s",
    async (breakpoint, size) => {
      vi.spyOn(media, "useMediaQuery").mockImplementation((query) =>
        query.includes(breakpoint),
      );
      const monthly = Array.from({ length: 13 }, (_, i) => ({
        month: new Date(Date.UTC(2025, i, 1)).toISOString().slice(0, 7),
        count: i + 1,
        sqm_count: 0,
        median_sqm_price_minor: null,
      }));
      const { user, start } = setup("/statistics", { ...data, monthly });
      start();
      const chart = await screen.findByRole("region", { name: "activity" });
      expect(within(chart).getAllByRole("listitem")).toHaveLength(size);
      expect(within(chart).getByText("Jan 2026")).toBeVisible();
      const earlier = screen.getByRole("button", { name: "earlier" });
      const later = screen.getByRole("button", { name: "later" });
      expect(later).toBeDisabled();
      await user.click(earlier);
      expect(within(chart).queryByText("Jan 2026")).toBeNull();
      await user.click(later);
      expect(within(chart).getByText("Jan 2026")).toBeVisible();
    },
  );

  it("renders the server's medians, samples and insights and lets the reader compare monthly prices", async () => {
    const { user, start } = setup();
    start();
    expect(screen.getByRole("status")).toHaveTextContent("loading");
    expect(await screen.findByText("904,000")).toBeVisible();
    expect(screen.getByText("650,000 – 1,300,000 PLN")).toBeVisible();
    expect(screen.getByText("42.5")).toBeVisible();
    expect(screen.getByText("sample:10")).toBeVisible();
    expect(screen.getByText("volume:12", { exact: false })).toBeVisible();
    expect(screen.getByText("unknownRooms")).toBeVisible();
    expect(screen.getByText("allRows:7")).toBeVisible();
    await user.click(screen.getByText("allRows:7"));
    expect(screen.getByText("unknownDistrict")).toBeVisible();
    await user.click(screen.getByText("less"));
    expect(screen.queryByText("unknownDistrict")).toBeNull();
    const chart = screen.getByRole("region", { name: "activity" });
    expect(within(chart).getByText("0")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "PLN/m²" }));
    expect(within(chart).getByText("20,300")).toBeVisible();
    expect(within(chart).getAllByText("—")).toHaveLength(2);
    expect(within(chart).getByText("sample:9")).toBeVisible();
    await user.click(screen.getByRole("button", { name: "offers" }));
    expect(within(chart).getByText("12")).toBeVisible();
    expect(api.fetchLocationMap).not.toHaveBeenCalled();
    expect(api.fetchViewportListings).not.toHaveBeenCalled();
  });

  it("ranks all districts before truncation and keeps ties stable and gaps last", async () => {
    const samples: [string | null, number, number | null][] = [
      ["Wola", 8, 2030000],
      ["Mokotów", 5, null],
      ["Śródmieście", 4, 2222000],
      ["Targówek", 3, 1700000],
      ["Ursus", 3, 1700000],
      ["Bemowo", 2, null],
      ["Ochota", 1, 1520000],
      [null, 9, 900000],
    ];
    const districts = samples.map(([district, count, median]) => ({
      district,
      count,
      median_sqm_price_minor: median,
      sqm_count: median === null ? 0 : 1,
    }));
    const { user, stats, start } = setup("/statistics?rooms=2", {
      ...data,
      districts,
    });
    start();
    const table = within(await screen.findByRole("table"));
    const rows = () =>
      table.getAllByRole("rowheader").map((row) => row.textContent);
    const sort = (label: string) =>
      table.getByRole("button", { name: "sortBy:" + label });
    const count = sort("offers");
    const price = sort("priceHeading");
    const name = sort("district");
    expect(count.closest("th")).toHaveAttribute("aria-sort", "descending");
    expect(rows()).not.toContain("Ochota");
    await user.click(price);
    expect(count.closest("th")).not.toHaveAttribute("aria-sort");
    expect(price.closest("th")).toHaveAttribute("aria-sort", "ascending");
    expect(rows()).toEqual([
      "Ochota",
      "Targówek",
      "Ursus",
      "Wola",
      "Śródmieście",
      "Mokotów",
    ]);
    await user.keyboard("{Enter}");
    expect(price.closest("th")).toHaveAttribute("aria-sort", "descending");
    await user.click(screen.getByText("allRows:8"));
    expect(rows()).toEqual([
      "Śródmieście",
      "Wola",
      "Targówek",
      "Ursus",
      "Ochota",
      "Mokotów",
      "Bemowo",
      "unknownDistrict",
    ]);
    await user.click(name);
    expect(rows()).toEqual([
      "Bemowo",
      "Mokotów",
      "Ochota",
      "Śródmieście",
      "Targówek",
      "Ursus",
      "Wola",
      "unknownDistrict",
    ]);
    await user.click(name);
    expect(rows()[0]).toBe("Wola");
    expect(rows().at(-1)).toBe("unknownDistrict");
    await user.click(count);
    expect(rows()[0]).toBe("Wola");
    await user.click(count);
    expect(rows()[0]).toBe("Ochota");
    expect(rows().at(-1)).toBe("unknownDistrict");
    expect(stats).toHaveBeenCalledTimes(1);
    expect(navigation.search).toBe("rooms=2");
    expect(districts[0].district).toBe("Wola");
  });

  it("filters by a single supported room count and preserves the map view and other filters", async () => {
    const { user, stats, start } = setup(
      "/statistics?bbox=20.9,52.1,21.2,52.3&district=Wola&rooms=2&rooms=3",
      { ...data, rooms: [...data.rooms, { rooms: 21, count: 1 }] },
    );
    start();
    const chart = within(await screen.findByRole("region", { name: "rooms" }));
    expect(chart.getByText("unknownRooms").closest("button")).toBeNull();
    expect(chart.getByText("roomLabel:21").closest("button")).toBeNull();
    await user.click(chart.getByText("roomLabel:3"));
    expect(stats).toHaveBeenLastCalledWith(
      expect.objectContaining({ rooms: [3], district: ["Wola"] }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    const params = new URLSearchParams(navigation.search);
    expect(params.getAll("rooms")).toEqual(["3"]);
    expect(params.get("bbox")).toBe("20.9,52.1,21.2,52.3");
    expect(screen.getByRole("link", { name: "back" })).toHaveAttribute(
      "href",
      "/?" + navigation.search,
    );
    expect(navigation.push).toHaveBeenCalledTimes(1);
  });

  it("keeps drill-downs, chip removal and the return link synchronized with the URL", async () => {
    const { user, start } = setup(
      "/statistics?bbox=20.9,52.1,21.2,52.3&district=Wola&district=Ursus&rooms=2",
    );
    start();
    const select = screen.getByRole("combobox", { name: "districtsLabel" });
    expect(select).toHaveValue("*");
    await user.click(
      (await screen.findAllByRole("button", { name: "filterBy" }))[0],
    );
    expect(navigation.search).toContain("district=Wola");
    expect(navigation.search).not.toContain("Ursus");
    expect(screen.getByRole("link", { name: "back" })).toHaveAttribute(
      "href",
      "/?" + navigation.search,
    );
    await user.selectOptions(select, "srodmiescie");
    expect(navigation.search).toContain("district=srodmiescie");
    await user.selectOptions(select, "");
    expect(navigation.search).not.toContain("district");
    await user.click(
      screen.getByRole("button", { name: "chipRemove:roomsLabel" }),
    );
    expect(navigation.search).toMatch(/^bbox=[^&]+$/);
    expect(screen.queryByText("clear")).toBeNull();
  });

  it("can remove a URL preset even if the preset labels are unavailable", async () => {
    const { user, start } = setup("/statistics?quick_filter=last_day&rooms=2");
    vi.mocked(api.fetchQuickFilters).mockResolvedValue({ state: "error" });
    start();
    await screen.findByText("904,000");
    await user.click(screen.getByRole("button", { name: "chipRemove:preset" }));
    expect(navigation.search).toBe("rooms=2");
  });

  it("applies draft filters and respects cancel, backdrop and clear", async () => {
    const { user, start, stats } = setup();
    start();
    await screen.findByText("904,000");
    const open = () =>
      user.click(screen.getByRole("button", { name: "filtersButton" }));
    await open();
    const room = () => screen.getByRole("checkbox", { name: "roomOption:2" });
    await user.click(room());
    await user.click(screen.getByRole("button", { name: "closeFilters" }));
    expect(navigation.search).toBe("");
    await open();
    expect(room()).not.toBeChecked();
    fireEvent.click(screen.getByRole("dialog"));
    await open();
    await user.click(room());
    await user.click(screen.getByText("applyFilters"));
    expect(navigation.search).toBe("rooms=2");
    expect(stats).toHaveBeenLastCalledWith(
      expect.objectContaining({ rooms: [2] }),
      expect.objectContaining({ signal: expect.any(AbortSignal) }),
    );
    await open();
    await user.click(screen.getByText("clearFilters"));
    expect(navigation.search).toBe("");
  });

  it("recovers from failures, handles empty selections and never fabricates sparse medians or leaders", async () => {
    const sparse = {
      ...data,
      total_count: 1,
      price_count: 0,
      area_count: 0,
      sqm_count: 0,
      median_price_minor: null,
      median_sqm_price_minor: null,
      median_area_sqm: null,
      monthly: [
        {
          month: "2026-03",
          count: 1,
          median_sqm_price_minor: null,
          sqm_count: 0,
        },
      ],
      districts: [
        {
          district: null,
          count: 1,
          median_sqm_price_minor: null,
          sqm_count: 0,
        },
      ],
      rooms: [{ rooms: null, count: 1 }],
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
    const { user, start, stats } = setup("/statistics?rooms=5", sparse);
    stats.mockResolvedValueOnce({ state: "error" }).mockResolvedValueOnce({
      state: "ready",
      data: {
        ...sparse,
        total_count: 0,
        monthly: [],
        districts: [],
        rooms: [],
      },
    });
    vi.mocked(api.fetchFacets).mockResolvedValue({ state: "error" });
    vi.mocked(api.fetchQuickFilters).mockResolvedValue({ state: "error" });
    start();
    expect(await screen.findByRole("alert")).toHaveTextContent("error");
    await user.click(screen.getByText("retry"));
    expect(await screen.findByText("empty")).toBeVisible();
    expect(screen.queryByRole("table")).toBeNull();
    await user.click(screen.getByText("clear"));
    expect(await screen.findByText("noInsights")).toBeVisible();
    expect(screen.getAllByText("—")).toHaveLength(4);
    await user.click(screen.getByRole("button", { name: "PLN/m²" }));
    expect(screen.getAllByText("—")).toHaveLength(5);
    await user.click(screen.getByText("filtersButton"));
    expect(screen.getByText("facetsError")).toBeVisible();
  });
});
