"use client";

import { createContext, useContext } from "react";

export const CheckoutContext = createContext<() => void>(() => {});

/** Open the checkout with the cart as it is now. */
export const useCheckout = () => useContext(CheckoutContext);
