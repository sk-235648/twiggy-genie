/**
 * The little that the browser remembers. None of it is secret, and all of it goes at logout.
 *
 * The conversation itself is stored on the server, which gives it only to its owner. A draft
 * exists only here, so it carries the account it belongs to.
 */

const CONVERSATION = "twiggy:conversation";
const DRAFT = "twiggy:draft";
const ACCOUNT = "twiggy:account-changed";

export const conversationId = {
  read: () => localStorage.getItem(CONVERSATION),
  write: (id: string) => localStorage.setItem(CONVERSATION, id),
  clear: () => localStorage.removeItem(CONVERSATION),
};

/** Kept in this tab only, for a reload or an expired session. */
export const draft = {
  read(owner: string): string {
    const stored = sessionStorage.getItem(DRAFT);
    if (!stored) return "";
    const saved = JSON.parse(stored) as { owner: string; text: string };
    if (saved.owner === owner) return saved.text;
    sessionStorage.removeItem(DRAFT); // written by the person who was logged in before
    return "";
  },
  write(owner: string, text: string) {
    if (text) sessionStorage.setItem(DRAFT, JSON.stringify({ owner, text }));
    else sessionStorage.removeItem(DRAFT);
  },
};

/** Forget everything about the previous user, and tell the other tabs. */
export function forgetUser(): void {
  conversationId.clear();
  sessionStorage.removeItem(DRAFT);
  announceAccount();
}

/** The cookie is the same in all tabs, so another tab must not keep showing the old user. */
export function announceAccount(): void {
  localStorage.setItem(ACCOUNT, String(Date.now()));
}

export function onAccountChange(action: () => void): () => void {
  const listener = (event: StorageEvent) => {
    if (event.key === ACCOUNT || event.key === null) action();
  };
  window.addEventListener("storage", listener);
  return () => window.removeEventListener("storage", listener);
}
