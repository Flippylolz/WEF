import { useTranslations } from "next-intl";
import { useState } from "react";
import type { Statistics } from "@/lib/catalog-api";
import { useMediaQuery } from "@/lib/use-media-query";

const number = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 2 });
const money = new Intl.NumberFormat("en-GB", { maximumFractionDigits: 0 });
const month = new Intl.DateTimeFormat("en-GB", {
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

function price(minor: number | null) {
  return minor === null ? "—" : money.format(minor / 100);
}

function monthName(key: string) {
  return month.format(new Date(key + "-01T00:00:00Z"));
}

function Summary({ data }: { data: Statistics }) {
  const t = useTranslations("statistics");
  const items = [
    {
      label: t("matching"),
      value: number.format(data.total_count),
      unit: "",
      sample: t("deduplicated"),
    },
    {
      label: t("asking"),
      value: price(data.median_price_minor),
      unit: "PLN",
      sample: t("sample", { count: data.price_count }),
    },
    {
      label: t("perMetre"),
      value: price(data.median_sqm_price_minor),
      unit: "PLN/m²",
      sample: t("sample", { count: data.sqm_count }),
    },
    {
      label: t("area"),
      value:
        data.median_area_sqm === null
          ? "—"
          : number.format(Number(data.median_area_sqm)),
      unit: "m²",
      sample: t("sample", { count: data.area_count }),
    },
  ];
  return (
    <dl className="stats-summary" aria-live="polite">
      {items.map((item) => (
        <div key={item.label}>
          <dt>{item.label}</dt>
          <dd>
            {item.value} <span>{item.unit}</span>
          </dd>
          <dd>{item.sample}</dd>
        </div>
      ))}
    </dl>
  );
}

function MonthlyChart({ rows }: { rows: Statistics["monthly"] }) {
  const t = useTranslations("statistics");
  const [byPrice, setByPrice] = useState(false);
  const [offset, setOffset] = useState(0);
  const narrow = useMediaQuery("(max-width: 39rem)");
  const wide = useMediaQuery("(min-width: 75rem)");
  const size = narrow ? 4 : wide ? 12 : 8;
  // Show the latest months first. Keep the same vertical scale when paging.
  const end = Math.max(1, rows.length - offset);
  const start = Math.max(0, end - size);
  const values = rows.map((row) =>
    byPrice ? row.median_sqm_price_minor : row.count,
  );
  const max = Math.max(1, ...values.map((v) => v ?? 0));
  return (
    <section
      className="stats-panel stats-monthly"
      aria-labelledby="monthly-title"
    >
      <div className="stats-panel-heading">
        <h2 id="monthly-title">{t("activity")}</h2>
        <div className="stats-switch" role="group" aria-label={t("measure")}>
          <button
            type="button"
            aria-pressed={!byPrice}
            onClick={() => setByPrice(false)}
          >
            {t("offers")}
          </button>
          <button
            type="button"
            aria-pressed={byPrice}
            onClick={() => setByPrice(true)}
          >
            PLN/m²
          </button>
        </div>
      </div>
      <p>{byPrice ? t("byPrice") : t("byVolume")}</p>
      <div
        className="stats-scroll"
        role="group"
        aria-label={t("monthlyValues")}
      >
        <ol
          className={byPrice ? "stats-columns stats-prices" : "stats-columns"}
        >
          {rows.slice(start, end).map((row, i) => (
            <li key={row.month}>
              <div className="stats-column">
                <span
                  style={{
                    height: ((values[start + i] ?? 0) / max) * 100 + "%",
                  }}
                >
                  <strong>
                    {byPrice
                      ? price(row.median_sqm_price_minor)
                      : number.format(row.count)}
                  </strong>
                </span>
              </div>
              <time dateTime={row.month}>{monthName(row.month)}</time>
              {byPrice ? (
                <small>{t("sample", { count: row.sqm_count })}</small>
              ) : null}
            </li>
          ))}
        </ol>
      </div>
      {rows.length > size || offset > 0 ? (
        <div className="stats-pager">
          <button
            type="button"
            disabled={start === 0}
            onClick={() => setOffset(offset + size)}
          >
            <span aria-hidden="true">←</span> {t("earlier")}
          </button>
          <span aria-live="polite">
            {t("period", { first: start + 1, last: end, total: rows.length })}
          </span>
          <button
            type="button"
            disabled={offset === 0}
            onClick={() => setOffset(Math.max(0, offset - size))}
          >
            {t("later")} <span aria-hidden="true">→</span>
          </button>
        </div>
      ) : null}
    </section>
  );
}

function Insights({ insights }: { insights: Statistics["insights"] }) {
  const t = useTranslations("statistics");
  const {
    leading_district,
    leading_district_share_pct,
    peak_month,
    peak_month_count,
    most_common_rooms,
    most_common_rooms_count,
    price_p25_minor,
    price_p75_minor,
  } = insights;
  return (
    <section
      className="stats-panel stats-insights"
      aria-labelledby="insights-title"
    >
      <h2 id="insights-title">{t("insights")}</h2>
      <dl>
        {price_p25_minor !== null ? (
          <div>
            <dt>{t("middle")}</dt>
            <dd>
              <strong>
                {price(price_p25_minor)} – {price(price_p75_minor)} PLN
              </strong>
            </dd>
          </div>
        ) : null}
        {leading_district !== null ? (
          <div>
            <dt>{t("mostListed")}</dt>
            <dd>
              <strong>{leading_district}</strong>{" "}
              {t("share", { percent: leading_district_share_pct! })}
            </dd>
          </div>
        ) : null}
        {peak_month !== null ? (
          <div>
            <dt>{t("peak")}</dt>
            <dd>
              <strong>{monthName(peak_month)}</strong>{" "}
              {t("volume", { count: peak_month_count! })}
            </dd>
          </div>
        ) : null}
        {most_common_rooms !== null ? (
          <div>
            <dt>{t("typical")}</dt>
            <dd>
              <strong>{t("roomLabel", { count: most_common_rooms })}</strong>{" "}
              {t("volume", { count: most_common_rooms_count! })}
            </dd>
          </div>
        ) : null}
      </dl>
      {price_p25_minor === null &&
      leading_district === null &&
      peak_month === null &&
      most_common_rooms === null ? (
        <p>{t("noInsights")}</p>
      ) : null}
    </section>
  );
}

const districtColumns = [
  ["district", "district"],
  ["count", "offers"],
  ["median_sqm_price_minor", "priceHeading"],
] as const;
export type DistrictSort = {
  column: (typeof districtColumns)[number][0];
  direction: "ascending" | "descending";
};
type DistrictSortProps = {
  sort: DistrictSort;
  onSort: (sort: DistrictSort) => void;
};

function rankDistricts(
  rows: Statistics["districts"],
  { column, direction }: DistrictSort,
) {
  const sign = direction === "ascending" ? 1 : -1;
  // Keep the API's order for ties. Never rank unassigned offers as a
  // district or let a missing median look cheaper than an exact price.
  return rows.toSorted((a, b) => {
    if (a.district === null || b.district === null)
      return Number(a.district === null) - Number(b.district === null);
    if (column === "district")
      return sign * a.district.localeCompare(b.district, "pl");
    const left = a[column];
    const right = b[column];
    if (left === null || right === null)
      return Number(left === null) - Number(right === null);
    return sign * (left - right);
  });
}

function DistrictChart({
  rows,
  onDistrict,
  sort,
  onSort,
}: DistrictSortProps & {
  rows: Statistics["districts"];
  onDistrict: (name: string) => void;
}) {
  const t = useTranslations("statistics");
  const [expanded, setExpanded] = useState(false);
  const ranked = rankDistricts(rows, sort);
  const max = Math.max(...rows.map((row) => row.count));
  return (
    <section
      className="stats-panel stats-districts"
      aria-labelledby="districts-title"
    >
      <h2 id="districts-title">{t("districts")}</h2>
      <p>{t("districtHint")}</p>
      <table aria-labelledby="districts-title">
        <thead>
          <tr>
            {districtColumns.map(([column, label]) => {
              const active = sort.column === column;
              const ascending = sort.direction === "ascending";
              const nextDescending = active ? ascending : column === "count";
              return (
                <th
                  key={column}
                  scope="col"
                  aria-sort={active ? sort.direction : undefined}
                >
                  <button
                    type="button"
                    aria-label={t("sortBy", { label: t(label) })}
                    onClick={() =>
                      onSort({
                        column,
                        direction: nextDescending ? "descending" : "ascending",
                      })
                    }
                  >
                    {t(label)}
                    <span aria-hidden="true">
                      {active ? (ascending ? "↑" : "↓") : "↕"}
                    </span>
                  </button>
                </th>
              );
            })}
          </tr>
        </thead>
        <tbody>
          {(expanded ? ranked : ranked.slice(0, 6)).map(
            ({ district, count, median_sqm_price_minor, sqm_count }) => (
              <tr key={district}>
                <th scope="row">
                  {district === null ? (
                    t("unknownDistrict")
                  ) : (
                    <button
                      type="button"
                      aria-label={t("filterBy", { name: district })}
                      onClick={() => onDistrict(district)}
                    >
                      {district}
                    </button>
                  )}
                </th>
                <td>
                  <div className="stats-rank">
                    <span aria-hidden="true">
                      <i style={{ width: (count / max) * 100 + "%" }} />
                    </span>
                    {number.format(count)}
                  </div>
                </td>
                <td>
                  {price(median_sqm_price_minor)}
                  <small>{t("sample", { count: sqm_count })}</small>
                </td>
              </tr>
            ),
          )}
        </tbody>
      </table>
      {rows.length > 6 ? (
        <button
          className="stats-expand"
          type="button"
          aria-expanded={expanded}
          onClick={() => setExpanded(!expanded)}
        >
          {expanded ? t("less") : t("allRows", { count: rows.length })}
        </button>
      ) : null}
    </section>
  );
}

function RoomChart({
  rows,
  onRooms,
}: {
  rows: Statistics["rooms"];
  onRooms: (rooms: number) => void;
}) {
  const t = useTranslations("statistics");
  const max = Math.max(...rows.map((row) => row.count));
  return (
    <section className="stats-panel stats-rooms" aria-labelledby="rooms-title">
      <h2 id="rooms-title">{t("rooms")}</h2>
      <p>{t("roomHint")}</p>
      <dl>
        {rows.map(({ rooms, count }) => (
          <div key={rooms}>
            <dt>
              {rooms === null ? (
                t("unknownRooms")
              ) : rooms > 20 ? (
                // RoomValue in the catalog query accepts at most 20.
                t("roomLabel", { count: rooms })
              ) : (
                <button
                  type="button"
                  aria-label={t("filterBy", {
                    name: t("roomLabel", { count: rooms }),
                  })}
                  onClick={() => onRooms(rooms)}
                >
                  {t("roomLabel", { count: rooms })}
                </button>
              )}
            </dt>
            <dd className="stats-rank">
              <span aria-hidden="true">
                <i style={{ width: (count / max) * 100 + "%" }} />
              </span>
              {number.format(count)}
            </dd>
          </div>
        ))}
      </dl>
    </section>
  );
}

export function StatisticsDashboard({
  data,
  onDistrict,
  onRooms,
  sort,
  onSort,
}: DistrictSortProps & {
  data: Statistics;
  onDistrict: (name: string) => void;
  onRooms: (rooms: number) => void;
}) {
  const t = useTranslations("statistics");
  return (
    <>
      <Summary data={data} />
      <div className="stats-grid">
        <MonthlyChart key={data.monthly.length} rows={data.monthly} />
        <Insights insights={data.insights} />
        <DistrictChart
          rows={data.districts}
          onDistrict={onDistrict}
          sort={sort}
          onSort={onSort}
        />
        <RoomChart rows={data.rooms} onRooms={onRooms} />
      </div>
      <details className="stats-method">
        <summary>{t("method")}</summary>
        <p>{t("countMethod")}</p>
        <p>{t("priceMethod")}</p>
        <p>{t("insightMethod")}</p>
      </details>
    </>
  );
}
