import {
  act,
  cleanup,
  fireEvent,
  render,
  screen,
  within,
} from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { afterEach, describe, expect, it, vi } from "vitest";

import { OfferMediaGallery } from "@/components/offer-media-gallery";
import type { OfferDetail } from "@/lib/catalog-api";

vi.mock("next-intl", () => ({
  useTranslations:
    () => (key: string, values?: Record<string, string | number>) => {
      if (values) return `${key}:${JSON.stringify(values)}`;
      return key;
    },
}));

const detail: Pick<OfferDetail, "display_name" | "location"> = {
  display_name: "unit · secondary",
  location: {
    id: "10000000-0000-4000-8000-000000000001",
    display_name: "Synthetic Central Residence",
    display_address: "Synthetic address, Warsaw",
    district: "srodmiescie",
    coordinate_precision: "building",
    confidence: "high",
  },
};

function media(
  overrides: Partial<OfferDetail["media"][number]> & { media_asset_id: string },
): OfferDetail["media"][number] {
  return {
    position: 0,
    media_type: "image",
    mime_type: "image/jpeg",
    thumbnail_url: "/media/thumb.jpg",
    content_url: "/media/full.jpg",
    ...overrides,
  };
}

describe("OfferMediaGallery", () => {
  afterEach(() => {
    cleanup();
  });

  it("shows an empty state when the offer has no media", () => {
    render(<OfferMediaGallery detail={detail} media={[]} />);
    expect(screen.getByText("detailNoMedia")).toBeInTheDocument();
  });

  it.each(["ArrowLeft", "ArrowRight"])(
    "ignores a queued %s after the lightbox closes",
    async (key) => {
      render(
        <OfferMediaGallery
          detail={detail}
          media={[
            media({ media_asset_id: "image-1" }),
            media({ media_asset_id: "image-2" }),
            media({ media_asset_id: "image-3" }),
          ]}
        />,
      );
      await userEvent.click(
        screen.getByRole("button", { name: 'detailOpenMedia:{"index":2}' }),
      );
      const lightbox = screen.getByRole("dialog");
      act(() => {
        fireEvent.keyDown(lightbox, { key: "Escape" });
        fireEvent.keyDown(lightbox, { key });
      });
      expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    },
  );

  it("opens an image lightbox and closes it from the toolbar", async () => {
    const user = userEvent.setup();
    render(
      <OfferMediaGallery
        detail={detail}
        media={[
          media({ media_asset_id: "image-1" }),
          media({
            media_asset_id: "video-1",
            media_type: "video",
            mime_type: "video/mp4",
            thumbnail_url: null,
            content_url: "/media/clip.mp4",
          }),
          media({
            media_asset_id: "missing-1",
            thumbnail_url: null,
            content_url: null,
          }),
        ]}
      />,
    );

    expect(screen.getByText("detailVideoBadge")).toBeInTheDocument();
    expect(screen.getByLabelText(/media 3 of 3/)).toHaveTextContent(
      "detailMissingMedia",
    );

    await user.click(
      screen.getByRole("button", {
        name: 'detailOpenMedia:{"index":1}',
      }),
    );
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    expect(
      within(screen.getByRole("dialog")).getByRole("img", {
        name: /media 1 of 3/,
      }),
    ).toHaveAttribute("src", "/media/full.jpg");

    await user.click(screen.getByRole("button", { name: "detailMediaNext" }));
    expect(screen.getByLabelText(/media 2 of 3/).tagName).toBe("VIDEO");

    await user.click(screen.getByRole("button", { name: "detailMediaClose" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("navigates the lightbox with keyboard shortcuts", async () => {
    const user = userEvent.setup();
    render(
      <OfferMediaGallery
        detail={detail}
        media={[
          media({ media_asset_id: "image-1" }),
          media({
            media_asset_id: "image-2",
            content_url: "/media/second.jpg",
          }),
        ]}
      />,
    );

    await user.click(
      screen.getByRole("button", {
        name: 'detailOpenMedia:{"index":1}',
      }),
    );
    await user.keyboard("{ArrowRight}");
    expect(
      within(screen.getByRole("dialog")).getByRole("img", {
        name: /media 2 of 2/,
      }),
    ).toHaveAttribute("src", "/media/second.jpg");
    await user.keyboard("{ArrowLeft}");
    expect(
      within(screen.getByRole("dialog")).getByRole("img", {
        name: /media 1 of 2/,
      }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole("button", { name: "detailMediaClose" }),
    ).toHaveFocus();
    await user.tab();
    expect(
      screen.getByRole("button", { name: "detailMediaNext" }),
    ).toHaveFocus();
    await user.tab({ shift: true });
    expect(
      screen.getByRole("button", { name: "detailMediaClose" }),
    ).toHaveFocus();
    await user.tab({ shift: true });
    expect(
      screen.getByRole("button", { name: "detailMediaNext" }),
    ).toHaveFocus();
    await user.tab();
    expect(
      screen.getByRole("button", { name: "detailMediaClose" }),
    ).toHaveFocus();
    const parentEscape = vi.fn();
    window.addEventListener("keydown", parentEscape);
    await user.keyboard("{Escape}");
    window.removeEventListener("keydown", parentEscape);
    expect(parentEscape).not.toHaveBeenCalled();
    expect(
      screen.getByRole("button", { name: 'detailOpenMedia:{"index":1}' }),
    ).toHaveFocus();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("shows a missing-media slide when keyboard navigation reaches an item without a URL", async () => {
    const user = userEvent.setup();
    render(
      <OfferMediaGallery
        detail={detail}
        media={[
          media({ media_asset_id: "image-1" }),
          media({
            media_asset_id: "missing-1",
            thumbnail_url: null,
            content_url: null,
          }),
        ]}
      />,
    );

    await user.click(
      screen.getByRole("button", {
        name: 'detailOpenMedia:{"index":1}',
      }),
    );
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("dialog")).toHaveTextContent("detailMissingMedia");
  });
});

describe("Offer media interactions", () => {
  afterEach(cleanup);

  const items = [
    media({ media_asset_id: "one", thumbnail_url: null }),
    media({ media_asset_id: "two", content_url: "/media/two.jpg" }),
  ];

  it("uses a preview before opening and restores the clicked thumbnail on backdrop dismissal", async () => {
    const user = userEvent.setup();
    render(<OfferMediaGallery detail={detail} media={items} />);
    const trigger = screen.getByRole("button", {
      name: 'detailOpenMedia:{"index":2}',
    });
    expect(within(trigger).getByRole("img")).toHaveAttribute(
      "src",
      "/media/thumb.jpg",
    );
    await user.click(trigger);
    const viewer = screen.getByRole("dialog", { name: "detailMediaLightbox" });
    const full = within(viewer).getByRole("img");
    expect(full).toHaveAttribute("src", "/media/two.jpg");
    await user.click(full);
    expect(viewer).toBeVisible();
    await user.click(
      within(viewer).getByRole("button", { name: "detailMediaPrevious" }),
    );
    expect(
      within(viewer).getByRole("button", { name: "detailMediaClose" }),
    ).toHaveFocus();
    expect(within(viewer).getByRole("img")).toHaveAttribute(
      "src",
      "/media/full.jpg",
    );
    await user.click(viewer);
    expect(viewer).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("handles a native cancel without closing the outer dialog", async () => {
    const cancel = vi.fn();
    render(
      <dialog open onCancel={cancel}>
        <OfferMediaGallery detail={detail} media={[items[0]]} />
      </dialog>,
    );
    const trigger = screen.getByRole("button");
    await userEvent.click(trigger);
    const viewer = screen.getByRole("dialog", { name: "detailMediaLightbox" });
    expect(within(viewer).getAllByRole("button")).toHaveLength(1);
    fireEvent(viewer, new Event("cancel", { cancelable: true }));
    expect(cancel).not.toHaveBeenCalled();
    expect(viewer).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("allows horizontal single-touch swipes, ignoring taps, pinches and vertical gestures", async () => {
    render(<OfferMediaGallery detail={detail} media={items} />);
    await userEvent.click(
      screen.getByRole("button", { name: 'detailOpenMedia:{"index":1}' }),
    );
    const viewer = screen.getByRole("dialog");
    const start = { clientX: 100, clientY: 100 };
    function gesture(
      target: Element,
      touches: object[],
      clientX: number,
      clientY: number,
    ) {
      fireEvent.touchStart(target, { touches });
      fireEvent.touchEnd(target, { changedTouches: [{ clientX, clientY }] });
    }
    const first = within(viewer).getByRole("img");
    gesture(viewer, [start], 10, 100);
    gesture(first, [start, start], 10, 100);
    gesture(first, [start], 80, 100);
    gesture(first, [start], 30, 200);
    gesture(first, [start], 190, 100);
    expect(first).toBeVisible();
    gesture(first, [start], 10, 100);
    const second = within(viewer).getByRole("img", { name: /media 2 of 2/ });
    gesture(second, [start], 190, 100);
    expect(
      within(viewer).getByRole("img", { name: /media 1 of 2/ }),
    ).toBeVisible();
  });

  it("retains normal video keyboard controls and replaces failed media", async () => {
    render(
      <OfferMediaGallery
        detail={detail}
        media={[
          ...items,
          media({
            media_asset_id: "clip",
            media_type: "video",
            content_url: "/media/clip.mp4",
            mime_type: "video/mp4",
          }),
        ]}
      />,
    );
    fireEvent.error(screen.getByRole("img", { name: /media 1 of 3/ }));
    expect(screen.getByText("detailMissingMedia")).toBeVisible();
    await userEvent.click(
      screen.getByRole("button", { name: 'detailOpenMedia:{"index":3}' }),
    );
    const viewer = screen.getByRole("dialog");
    const video = within(viewer).getByLabelText(/media 3 of 3/);
    fireEvent.keyDown(video, { key: "ArrowLeft" });
    expect(video).toBeVisible();
    fireEvent.error(video);
    expect(within(viewer).getByText("detailMissingMedia")).toBeVisible();
    fireEvent.keyDown(viewer, { key: "ArrowLeft" });
    expect(
      within(viewer).getByRole("img", { name: /media 2 of 3/ }),
    ).toBeVisible();
  });

  it("tries the alternate image source once before showing a placeholder", async () => {
    render(<OfferMediaGallery detail={detail} media={[items[1]]} />);
    const preview = screen.getByRole("img");
    fireEvent.error(preview);
    expect(preview).toHaveAttribute("src", "/media/two.jpg");
    await userEvent.click(preview);
    const viewer = screen.getByRole("dialog");
    const full = within(viewer).getByRole("img");
    fireEvent.error(full);
    expect(full).toHaveAttribute("src", "/media/thumb.jpg");
    fireEvent.error(full);
    expect(within(viewer).getByText("detailMissingMedia")).toBeVisible();
  });

  it("can open a thumbnail alone as an image but not as a video", async () => {
    render(
      <OfferMediaGallery
        detail={detail}
        media={[
          media({ media_asset_id: "photo", content_url: null }),
          media({
            media_asset_id: "video",
            media_type: "video",
            content_url: null,
          }),
        ]}
      />,
    );
    expect(screen.getByText("detailMissingMedia")).toBeVisible();
    await userEvent.click(screen.getByRole("button"));
    expect(within(screen.getByRole("dialog")).getByRole("img")).toHaveAttribute(
      "src",
      "/media/thumb.jpg",
    );
  });
});
