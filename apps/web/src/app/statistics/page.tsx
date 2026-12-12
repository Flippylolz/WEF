import { getTranslations } from "next-intl/server";
import { Suspense } from "react";
import { QueryProvider } from "@/components/query-provider";
import { StatisticsPage } from "@/components/statistics/statistics-page";
import "./statistics.css";

export async function generateMetadata() {
  const t = await getTranslations("statistics");
  return { title: t("title"), description: t("scope") };
}

export default async function Statistics() {
  const t = await getTranslations("statistics");
  return (
    <main className="statistics" aria-label={t("title")}>
      <QueryProvider>
        <Suspense
          fallback={
            <p className="state-message" role="status">
              {t("loading")}
            </p>
          }
        >
          <StatisticsPage />
        </Suspense>
      </QueryProvider>
    </main>
  );
}
