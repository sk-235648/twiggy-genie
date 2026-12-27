"use client";

import {
  createContext, useCallback, useContext, useEffect, useMemo, useRef, useState,
} from "react";

import { api, ApiError, type ChatEvent, type Conversation, messageOf, send as request } from "./api";
import { conversationId, draft as savedDraft } from "./browser-state";
import { useCart } from "./cart";
import { useOrders } from "./orders";
import { useSession } from "./session";
import { readEvents } from "./sse";
import { append, type Turn } from "./turns";

/**
 * loading: reading the stored conversation. ready: a message can be sent. answering: events
 * arrive. recovering: the stream broke, and the server is asked what happened. failed: the
 * server could not be asked.
 */
export type Status = "loading" | "ready" | "answering" | "recovering" | "failed";

export interface Notice {
  text: string;
  /** Seconds until sending makes sense again. */
  retryAfter: number | null;
}

export interface ConversationState {
  turns: Turn[];
  status: Status;
  notice: Notice | null;
  /** The only approval that the server still accepts, and the profile it belongs to. */
  approval: { id: string; profileChanges: number } | null;
  draft: string;
  setDraft: (text: string) => void;
  /** Send a message. Buttons say that it was not typed, so it never lands in the input. */
  say: (text: string, typed?: boolean) => void;
  approve: (id: string) => void;
  stop: () => void;
  startNew: () => void;
  reload: () => void;
}

const ConversationContext = createContext<ConversationState | null>(null);

export function useConversation(): ConversationState {
  const conversation = useContext(ConversationContext);
  if (!conversation) throw new Error("useConversation needs a ConversationProvider");
  return conversation;
}

const POLL_MS = 1500;
/** The server frees a conversation after 90 seconds, whatever happened to the answer. */
const GIVE_UP_MS = 100_000;

const pause = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));

export function ConversationProvider({ children }: { children: React.ReactNode }) {
  const { profile, profileChanges } = useSession();
  const { apply: applyCart, refresh: refreshCart } = useCart();
  const { apply: applyOrder, refresh: refreshOrders } = useOrders();

  const [turns, setTurns] = useState<Turn[]>([]);
  const [status, setStatus] = useState<Status>("loading");
  const [notice, setNotice] = useState<Notice | null>(null);
  const [approval, setApproval] = useState<ConversationState["approval"]>(null);
  const [draft, setDraftText] = useState(() => savedDraft.read(profile.email));

  const id = useRef<string | null>(null);
  const turn = useRef(0);
  /** Set at the moment of a click, so a second click cannot come before the next render. */
  const busy = useRef(false);
  const abort = useRef<AbortController | null>(null);
  /** A new chat makes everything that is still arriving for the old one meaningless. */
  const chat = useRef(0);
  const profileVersion = useRef(profileChanges);
  useEffect(() => { profileVersion.current = profileChanges; }, [profileChanges]);

  const setDraft = useCallback((text: string) => {
    setDraftText(text);
    savedDraft.write(profile.email, text);
  }, [profile.email]);

  const adopt = useCallback((server: Conversation) => {
    turn.current = server.turn;
    setTurns(server.messages);
    setApproval(server.approval_id
      ? { id: server.approval_id, profileChanges: profileVersion.current } : null);
    setStatus("ready");
  }, []);

  const forget = useCallback(() => {
    chat.current += 1;
    abort.current?.abort();
    conversationId.clear();
    id.current = null;
    turn.current = 0;
    busy.current = false;
    setTurns([]);
    setApproval(null);
    setStatus("ready");
  }, []);

  /**
   * Ask the server until no message is being answered. This only reads, it never sends again.
   * interrupted: an answer was running, so the cart and the orders on this page can be outdated.
   */
  const settle = useCallback(async (interrupted: boolean): Promise<Conversation | null> => {
    const mine = chat.current;
    const deadline = Date.now() + GIVE_UP_MS;
    while (id.current && mine === chat.current) {
      let server: Conversation | null = null;
      try {
        server = await api.conversation(id.current);
      } catch (error) {
        if (error instanceof ApiError && error.status === 404 && mine === chat.current) {
          forget(); // another user's, or no longer there
          return null;
        }
      }
      if (mine !== chat.current) return null;
      if (server && !server.busy) {
        // First the cart. Otherwise a valid preview would look as if the cart had changed since.
        if (interrupted) await Promise.all([refreshCart(), refreshOrders()]);
        if (mine !== chat.current) return null;
        adopt(server);
        return server;
      }
      if (Date.now() > deadline || (!server && !navigator.onLine)) break;
      interrupted = true;
      setStatus("recovering");
      await pause(POLL_MS);
    }
    if (mine === chat.current) setStatus("failed");
    return null;
  }, [adopt, forget, refreshCart, refreshOrders]);

  const reload = useCallback(() => {
    if (busy.current) return;
    busy.current = true;
    setNotice(null);
    setStatus("loading");
    void settle(true).finally(() => { busy.current = false; });
  }, [settle]);

  useEffect(() => {
    id.current = conversationId.read();
    busy.current = true;
    const restore = async () => {
      if (id.current) await settle(false);
      else setStatus("ready");
      busy.current = false;
    };
    void restore();
  }, [settle]);

  const show = useCallback((event: ChatEvent) => {
    if (event.type === "cart") applyCart(event.cart);
    if (event.type === "order") applyOrder(event.order);
    setTurns((now) => {
      const last = now.at(-1);
      return last ? [...now.slice(0, -1), { ...last, events: append(last.events, event) }] : now;
    });
  }, [applyCart, applyOrder]);

  const deliver = useCallback(async (
    message: { text: string } | { approve: string }, typed: boolean,
  ) => {
    if (busy.current) return;
    busy.current = true;
    const mine = chat.current;
    const number = turn.current + 1;
    const text = "text" in message ? message.text : null;
    const controller = new AbortController();
    abort.current = controller;
    setNotice(null);
    setApproval(null);
    setStatus("answering");
    setTurns((now) => [
      ...now, { turn: number, text, events: [{ type: "progress", stage: "understanding" }] },
    ]);
    if (typed) setDraft("");

    const giveBack = (reason: string, retryAfter: number | null = null) => {
      setNotice({ text: reason, retryAfter });
      if (typed && text) setDraft(text);
    };

    try {
      if (!id.current) {
        const { id: created } = await api.startConversation();
        if (mine !== chat.current) return;
        id.current = created;
        conversationId.write(created);
      }
      const response = await request(
        "POST", `/conversations/${id.current}/messages`, { turn: number, ...message },
        controller.signal,
      );
      let approvalId: string | null = null;
      for await (const event of readEvents(response.body!)) {
        if (mine !== chat.current) return;
        show(event);
        if (event.type === "approval") approvalId = event.approval_id;
        if (event.type === "done") {
          turn.current = number;
          // Only now is the answer saved, and the server accepts the approval.
          setApproval(approvalId
            ? { id: approvalId, profileChanges: profileVersion.current } : null);
          setStatus("ready");
          if (approvalId) void refreshCart(); // a preview can add conditions to the cart
          return;
        }
      }
      throw new ApiError(0, "The answer was interrupted."); // ended without "done"
    } catch (error) {
      if (mine !== chat.current) return;
      const refused = error instanceof ApiError && !error.isUncertain ? error : null;
      if (refused || !id.current) {
        // Nothing has happened. Show the conversation as it was before.
        setTurns((now) => now.filter((shown) => shown.turn !== number));
        giveBack(messageOf(error), refused?.retryAfter);
        if (refused?.status === 409) await settle(true); // continued elsewhere
        else if (refused?.status === 404) forget();
        else setStatus("ready");
        return;
      }
      setStatus("recovering");
      const server = await settle(true);
      if (server && server.turn < number) {
        giveBack(controller.signal.aborted
          ? "Stopped before Genie received the message."
          : "Genie did not receive this message, so nothing has happened. You can send it again.");
      } else if (server) {
        setNotice(controller.signal.aborted
          ? { text: "Stopped. What had already started was finished.", retryAfter: null } : null);
      }
    } finally {
      if (mine === chat.current) busy.current = false;
    }
  }, [forget, refreshCart, setDraft, settle, show]);

  const say = useCallback((text: string, typed = false) => {
    if (text.trim()) void deliver({ text: text.trim() }, typed);
  }, [deliver]);
  const approve = useCallback((approve: string) => void deliver({ approve }, false), [deliver]);
  const stop = useCallback(() => abort.current?.abort(), []);
  const startNew = useCallback(() => {
    forget();
    setNotice(null);
  }, [forget]);

  const state = useMemo(() => ({
    turns, status, notice, approval, draft, setDraft, say, approve, stop, startNew, reload,
  }), [turns, status, notice, approval, draft, setDraft, say, approve, stop, startNew, reload]);
  return <ConversationContext value={state}>{children}</ConversationContext>;
}
