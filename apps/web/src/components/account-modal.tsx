"use client";
import { useTranslations } from "next-intl";
import { type ReactNode, useEffect, useId, useRef } from "react";
import type { Account } from "@/lib/auth-api";
import {
  ChangePasswordPanel,
  LoginPanel,
  RegisterPanel,
} from "@/components/account/auth-forms";
import { SignedInPanel } from "@/components/account/signed-in-panel";

export type AccountModalMode = "login" | "register" | "account" | "password";

type AccountModalProps = {
  open: boolean;
  account: Account | null | undefined;
  initialMode: AccountModalMode;
  notice?: string | null;
  onClose: () => void;
  onAuthenticated: (account: Account) => void;
  onLoggedOut: () => void;
  onNotice?: (message: string | null) => void;
};

export function AccountModal({
  open,
  account,
  initialMode,
  notice = null,
  onClose,
  onAuthenticated,
  onLoggedOut,
  onNotice,
}: AccountModalProps) {
  const t = useTranslations("auth");
  const forcedChange = Boolean(account?.must_change_password);
  const mode: AccountModalMode = (() => {
    if (!account) {
      return initialMode === "register" ? "register" : "login";
    }
    if (forcedChange || initialMode === "password") {
      return "password";
    }
    return "account";
  })();

  const title =
    mode === "password"
      ? forcedChange
        ? t("forcedPasswordTitle")
        : t("changePasswordTitle")
      : mode === "account"
        ? t("signedInTitle")
        : mode === "register"
          ? t("registerTitle")
          : t("loginTitle");

  return (
    <AccountDialog
      className="account-modal"
      open={open}
      onClose={onClose}
      title={title}
      eyebrow={t("eyebrow")}
      closeLabel={t("close")}
    >
      {notice ? (
        <p className="account-modal-notice" role="status">
          {notice}
        </p>
      ) : null}

      {mode === "password" && account ? (
        <ChangePasswordPanel
          forced={forcedChange}
          onLoggedOut={onLoggedOut}
          onClose={onClose}
          onNotice={onNotice}
        />
      ) : mode === "account" && account ? (
        <SignedInPanel
          account={account}
          onLoggedOut={onLoggedOut}
          onClose={onClose}
          onNotice={onNotice}
        />
      ) : mode === "register" ? (
        <RegisterPanel onAuthenticated={onAuthenticated} />
      ) : (
        <LoginPanel onAuthenticated={onAuthenticated} />
      )}
    </AccountDialog>
  );
}

type AccountDialogProps = {
  className: string;
  open: boolean;
  onClose: () => void;
  title: string;
  eyebrow: string;
  closeLabel: string;
  children: ReactNode;
};

export function AccountDialog({
  className,
  open,
  onClose,
  title,
  eyebrow,
  closeLabel,
  children,
}: AccountDialogProps) {
  const titleId = useId();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const backdropPressed = useRef(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    /* v8 ignore if -- React assigns this unconditional dialog ref before effects. */
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
      dialog.querySelector("input")?.focus();
    }
    if (!open && dialog.open) dialog.close();
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      className={className}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        onClose();
      }}
      onPointerDown={(event) => {
        backdropPressed.current = event.target === event.currentTarget;
      }}
      onClick={(event) => {
        // Selecting text and releasing outside the panel is not a backdrop tap.
        if (backdropPressed.current && event.target === event.currentTarget) {
          onClose();
        }
      }}
    >
      <div className="account-modal-panel">
        <header className="account-modal-header">
          <div>
            <p className="eyebrow">{eyebrow}</p>
            <h2 id={titleId}>{title}</h2>
          </div>
          <button
            className="account-modal-close"
            type="button"
            aria-label={closeLabel}
            onClick={onClose}
          >
            ×
          </button>
        </header>
        {open ? children : null}
      </div>
    </dialog>
  );
}
