"use client";

import { useQuery } from "@tanstack/react-query";
import { useTranslations } from "next-intl";
import { useRef, useState } from "react";

import { useFilterOptions } from "@/components/explorer/use-map-catalog";
import {
  href,
  useMapNavigation,
} from "@/components/explorer/use-map-navigation";
import { collectChips, countAppliedGroups } from "@/components/filter-chips";
import { MapFilterControls } from "@/components/map-filter-controls";
import { fetchStatistics } from "@/lib/catalog-api";
import { StatisticsDashboard } from "./statistics-dashboard";

export function StatisticsPage() {
  const t = useTranslations("statistics");
  const map = useTranslations("map");
  const {
    searchState,
    mapQueryParams,
    canonicalSearch,
    filtersOnlySearch,
    navigate,
    clearFiltersOnly,
    removeFilterGroup,
  } = useMapNavigation();
  const { facetsQuery, quickFiltersQuery } = useFilterOptions();
  const query = useQuery({
    queryKey: ["statistics", filtersOnlySearch],
    queryFn: async ({ signal }) => {
      const result = await fetchStatistics(mapQueryParams, { signal });
      if (result.state === "error") throw new Error("statistics");
      return result.data;
    },
  });
  const drawer = useRef<HTMLDialogElement>(null);
  const [editing, setEditing] = useState(false);
  const districts = searchState.districts;
  const options = new Set([
    ...(facetsQuery.data?.districts ?? []),
    ...districts,
  ]);
  const chips = collectChips(searchState, quickFiltersQuery.data ?? [], map);
  if (
    searchState.quickFilter &&
    !chips.some((chip) => chip.group === "quickFilter")
  ) {
    chips.push({
      group: "quickFilter",
      label: t("preset"),
      value: searchState.quickFilter,
    });
  }

  function chooseDistrict(name: string) {
    navigate({ ...searchState, districts: name ? [name] : [] }, "push");
  }

  return (
    <>
      <header className="stats-bar">
        <div className="stats-wrap">
          <p className="app-title">
            <span aria-hidden="true">WEF</span>
            <span>{t("brand")}</span>
          </p>
          <a href={href("/", canonicalSearch)}>
            <svg
              width="17"
              height="17"
              viewBox="0 0 20 20"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.7"
              aria-hidden="true"
            >
              <path d="M17 10H3m6-6-6 6 6 6" />
            </svg>
            {t("back")}
          </a>
        </div>
      </header>
      <div className="stats-wrap stats-content">
        <div className="stats-heading">
          <div>
            <h1>{t("title")}</h1>
            <p>{t("scope")}</p>
          </div>
          <div className="stats-tools">
            <select
              aria-label={map("districtsLabel")}
              value={districts.length > 1 ? "*" : (districts[0] ?? "")}
              onChange={(event) => chooseDistrict(event.target.value)}
            >
              <option value="">{t("allDistricts")}</option>
              {districts.length > 1 ? (
                <option value="*" disabled>
                  {t("districtCount", { count: districts.length })}
                </option>
              ) : null}
              {Array.from(options, (name) => (
                <option key={name}>{name}</option>
              ))}
            </select>
            <button
              type="button"
              className="stats-filter"
              aria-haspopup="dialog"
              onClick={() => {
                setEditing(true);
                drawer.current!.showModal();
              }}
            >
              <svg
                width="18"
                height="18"
                viewBox="0 0 20 20"
                stroke="currentColor"
                strokeWidth="1.6"
                fill="none"
                aria-hidden="true"
              >
                <path d="M2 6h3m4 0h9M2 14h9m4 0h3" />
                <circle cx="7" cy="6" r="2" />
                <circle cx="13" cy="14" r="2" />
              </svg>
              {map("filtersButton")}
            </button>
          </div>
        </div>
        {countAppliedGroups(searchState) > 0 ? (
          <div className="filter-chip-row stats-applied">
            {chips.map((chip) => (
              <button
                type="button"
                className="filter-chip"
                key={chip.group}
                aria-label={map("chipRemove", { label: chip.label })}
                onClick={() => removeFilterGroup(chip.group)}
              >
                {chip.label} {chip.value}
                <span aria-hidden="true">×</span>
              </button>
            ))}
            <button
              type="button"
              className="stats-clear"
              onClick={clearFiltersOnly}
            >
              {t("clear")}
            </button>
          </div>
        ) : null}
        {query.isPending ? (
          <p className="stats-state" role="status">
            {t("loading")}
          </p>
        ) : query.isError ? (
          <div className="stats-state" role="alert">
            <p>{t("error")}</p>
            <button
              className="button-secondary"
              type="button"
              onClick={() => void query.refetch()}
            >
              {map("retry")}
            </button>
          </div>
        ) : query.data.total_count === 0 ? (
          <div className="stats-state" role="status">
            <h2>{t("empty")}</h2>
            <p>{t("emptyHint")}</p>
          </div>
        ) : (
          <StatisticsDashboard data={query.data} onDistrict={chooseDistrict} />
        )}
      </div>
      <dialog
        ref={drawer}
        className="filter-drawer"
        aria-label={map("filtersTitle")}
        onClose={() => setEditing(false)}
        onClick={(event) => {
          if (event.target === event.currentTarget) event.currentTarget.close();
        }}
      >
        <div className="filter-drawer-body">
          {editing ? (
            <MapFilterControls
              key={filtersOnlySearch}
              facets={facetsQuery.data ?? null}
              facetsError={facetsQuery.isError}
              facetsLoading={facetsQuery.isPending}
              state={searchState}
              onApply={(state) => {
                navigate(state, "push");
                drawer.current!.close();
              }}
              onClear={() => {
                clearFiltersOnly();
                drawer.current!.close();
              }}
            />
          ) : null}
          <button
            type="button"
            className="stats-cancel"
            onClick={() => drawer.current!.close()}
          >
            {t("cancel")}
          </button>
        </div>
      </dialog>
    </>
  );
}
