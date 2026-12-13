import { useTranslations } from "next-intl";
import type { ReactNode } from "react";

import { publicSourceHref } from "@/lib/offer-presentation";

// Match standalone addresses, allowing balanced parentheses within a path.
const webAddress =
  /(?<![\p{L}\p{N}_@:./-])(?:https:\/\/|www\.)(?:\([^\s()]*\)|[^\s<>"'«»“”()])+/giu;

export function SourceText({ text }: { text: string }) {
  const t = useTranslations("map");
  const parts: ReactNode[] = [];
  let cursor = 0;
  for (const match of text.matchAll(webAddress)) {
    const label = match[0].replace(/[.,;:!?…\]}]+$/u, "");
    const href = publicSourceHref(label);
    if (!href) continue;

    parts.push(
      text.slice(cursor, match.index),
      <a
        key={match.index}
        href={href}
        target="_blank"
        rel="noopener noreferrer"
        title={t("opensInNewTab")}
      >
        {label}
      </a>,
    );
    cursor = match.index + label.length;
  }
  parts.push(text.slice(cursor));
  return <p className="offer-detail-source-text">{parts}</p>;
}
