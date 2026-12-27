"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { OrderCard } from "@/components/order/order-card";
import { PreviewSlip } from "@/components/order/slip";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Alert, Field } from "@/components/ui/field";
import { api, ApiError, messageOf, type Order, type OrderPreview } from "@/lib/api";
import { useCart } from "@/lib/cart";
import { rupees } from "@/lib/format";
import { useOrders } from "@/lib/orders";
import { useSession } from "@/lib/session";
import { describes } from "@/lib/turns";

/** Ordering without Genie. The server applies the same rules, so it also works without the AI. */
export function Checkout({ open, onOpenChange }: { open: boolean; onOpenChange: (open: boolean) => void }) {
  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Check out">
      <Steps onClose={() => onOpenChange(false)} />
    </Dialog>
  );
}

function Steps({ onClose }: { onClose: () => void }) {
  const { cart, refresh } = useCart();
  const { apply } = useOrders();
  const [preview, setPreview] = useState<OrderPreview | null>(null);
  const [order, setOrder] = useState<Order | null>(null);
  const [needsAddress, setNeedsAddress] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  /** The order may exist although no answer came. The same confirmation can be sent again safely. */
  const [uncertain, setUncertain] = useState(false);
  const [busy, setBusy] = useState(false);
  const asked = useRef(false);

  const show = useCallback(async () => {
    setBusy(true);
    try {
      setPreview(await api.preview());
      setNeedsAddress(false);
    } catch (error) {
      setPreview(null);
      if (error instanceof ApiError && error.code === "address_missing") setNeedsAddress(true);
      else setProblem(messageOf(error));
    } finally {
      setBusy(false);
      void refresh();
    }
  }, [refresh]);

  useEffect(() => {
    if (asked.current) return; // React runs effects twice during development
    asked.current = true;
    void show();
  }, [show]);

  async function place(confirmation: string) {
    setBusy(true);
    setProblem(null);
    setUncertain(false);
    try {
      const result = await api.placeOrder(confirmation);
      if (result.order) {
        apply(result.order);
        setOrder(result.order);
        setBusy(false);
        void refresh();
      } else {
        await show(); // the first of two confirmations
      }
    } catch (error) {
      if (error instanceof ApiError && error.isUncertain) {
        setUncertain(true);
        setBusy(false);
      } else {
        setProblem(messageOf(error));
        await show();
      }
    }
  }

  if (order) {
    return (
      <div className="space-y-4 pt-3" role="status">
        <p className="text-lg">Your order is placed. Enjoy the wait, it will not be long.</p>
        <OrderCard order={order} />
        <Button variant="quiet" className="w-full" onClick={onClose}>Close</Button>
      </div>
    );
  }
  if (needsAddress) return <Address onSaved={show} />;
  if (!preview) {
    return problem
      ? <div className="space-y-3"><Alert>{problem}</Alert><Button variant="quiet" onClick={() => { setProblem(null); void show(); }}>Try again</Button></div>
      : <p role="status" className="py-10 text-center text-muted">Writing your order slip …</p>;
  }
  const outdated = !busy && cart !== null && !describes(preview, cart);
  const second = preview.step === 2;
  return (
    <div className="space-y-4 pt-3">
      {problem && <Alert>{problem}</Alert>}
      <PreviewSlip preview={preview}>
        {uncertain ? (
          <div className="space-y-3">
            <Alert>No answer arrived, so it is not clear whether the order was placed. Checking again cannot order twice.</Alert>
            <Button className="w-full" onClick={() => void place(preview.confirmation_id)}>Check again</Button>
          </div>
        ) : outdated ? (
          <div className="space-y-3">
            <Alert tone="note">Your cart has changed, so this slip is no longer valid.</Alert>
            <Button className="w-full" onClick={() => void show()}>Show the current order</Button>
          </div>
        ) : (
          <div className="space-y-3">
            {cart?.over_usual_budget && cart.usual_budget !== null && (
              <p className="rounded-md bg-orange-soft px-3 py-2 text-sm font-medium">
                This is above your usual budget of {rupees(cart.usual_budget)}.
              </p>
            )}
            {preview.steps === 2 && (
              <p className="text-sm font-medium">
                {second
                  ? "This is the second and last confirmation. The next click places the order."
                  : "Orders above ₹2,000 are confirmed twice. This first click does not order yet."}
              </p>
            )}
            <Button
              key={preview.confirmation_id} busy={busy} className="w-full text-lg"
              onClick={() => void place(preview.confirmation_id)}
            >
              {second ? `Yes, really order for ${rupees(preview.total)}`
                : preview.steps === 2 ? "Confirm, 1 of 2" : `Place order for ${rupees(preview.total)}`}
            </Button>
          </div>
        )}
      </PreviewSlip>
      <p className="text-center text-sm text-muted">This is a demo. Nothing is paid or delivered.</p>
    </div>
  );
}

function Address({ onSaved }: { onSaved: () => Promise<void> }) {
  const { profile, updateProfile } = useSession();
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  return (
    <form
      className="space-y-4"
      onSubmit={(event) => {
        event.preventDefault();
        const address = String(new FormData(event.currentTarget).get("address")).trim();
        setBusy(true);
        updateProfile({ address }).then(onSaved).catch((error) => {
          setProblem(error instanceof ApiError ? (error.fields.address ?? error.message) : messageOf(error));
          setBusy(false);
        });
      }}
    >
      <Field label="Where should it go?" hint={`In ${profile.city}. Saved in your profile.`} error={problem ?? undefined}>
        {(props) => (
          <textarea
            {...props} name="address" required rows={3} maxLength={500} autoComplete="street-address" autoFocus
            placeholder="Flat, building, street" className={`${props.className} py-2.5`}
          />
        )}
      </Field>
      <Button type="submit" busy={busy} className="w-full">Save and continue</Button>
    </form>
  );
}
