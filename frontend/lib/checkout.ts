"use client";

import { createContext, useContext } from "react";

interface CheckoutControl {
  /** Open the checkout with the cart as it is now. */
  open: () => void;
  /** Go to Genie's preview in the chat, instead of offering the same order a second time. */
  review: () => void;
  /** The preview should take the focus now. */
  reviewing: boolean;
  reviewed: () => void;
}

const nothing = () => {};

export const CheckoutContext = createContext<CheckoutControl>(
  { open: nothing, review: nothing, reviewing: false, reviewed: nothing },
);

export const useCheckout = () => useContext(CheckoutContext);
