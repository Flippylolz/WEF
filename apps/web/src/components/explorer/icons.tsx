const paths = {
  map: "m3 5 6-2 6 2 6-2v16l-6 2-6-2-6 2zM9 3v16m6-14v16",
  chart: "M4 20V10m8 10V4m8 16v-7",
  filters:
    "M3 7h3m5 0h10M3 17h10m5 0h3M11 7a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Zm7 10a2.5 2.5 0 1 1-5 0 2.5 2.5 0 1 1 5 0Z",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0ZM12 7v5l3 2",
  history: "M3 4v5h5M3 9a9 9 0 1 1 .5 7M12 7v5l3 2",
  area: "M3 9V3h6m6 0h6v6m0 6v6h-6m-6 0H3v-6M8 16l8-8",
  rooms: "M3 20V4h18v16H3ZM12 4v6m0 5v5m0-7h4m4 0h1",
  pin: "M20 10c0 5-8 12-8 12S4 15 4 10a8 8 0 1 1 16 0ZM15 10a3 3 0 1 1-6 0 3 3 0 1 1 6 0Z",
  left: "m15 6-6 6 6 6",
  right: "m9 6 6 6-6 6",
  list: "M8 6h13M8 12h13M8 18h13M3 6h.5M3 12h.5M3 18h.5",
  close: "M6 6l12 12M6 18 18 6",
};

export function Icon({ name }: { name: keyof typeof paths }) {
  return (
    <svg
      aria-hidden="true"
      className="icon"
      width="18"
      height="18"
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.8"
      strokeLinecap="round"
      strokeLinejoin="round"
    >
      <path d={paths[name]} />
    </svg>
  );
}

export function Wordmark({ name, href }: { name: string; href: string }) {
  return (
    <a className="app-title" href={href} aria-label={name}>
      <svg
        width="33"
        height="34"
        aria-hidden="true"
        viewBox="0 0 34 34"
        fill="currentColor"
      >
        <path d="M2 28V13l8-5v21l-4-2V15l-1 1v14zM13 30V6l8-5v29h-3V7l-2 1v22zM24 7l8 5v16l-3 2V14l-2-1v16l-3 2z" />
      </svg>
      <span>{name}</span>
    </a>
  );
}
