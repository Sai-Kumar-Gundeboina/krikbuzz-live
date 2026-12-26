import { useEffect, useState } from "react";
import { matchRequest } from "./api";

function deviceData(subscription: PushSubscription) {
  const data = subscription.toJSON();
  if (!data.keys?.auth || !data.keys.p256dh) throw new Error("Browser subscription keys are unavailable.");
  return { endpoint: subscription.endpoint, auth: data.keys.auth, p256dh: data.keys.p256dh };
}

function publicKey(value: string): Uint8Array<ArrayBuffer> {
  const decoded = atob(value.replace(/-/g, "+").replace(/_/g, "/").padEnd(Math.ceil(value.length / 4) * 4, "="));
  return Uint8Array.from(decoded, (character) => character.charCodeAt(0));
}

export function useWicketAlerts(connected: boolean) {
  const supported = window.isSecureContext && "serviceWorker" in navigator &&
    "PushManager" in window && "Notification" in window;
  const [registration, setRegistration] = useState<ServiceWorkerRegistration | null>(null);
  const [key, setKey] = useState("");
  const [subscribed, setSubscribed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  useEffect(() => {
    if (!supported || !connected) return;
    let cancelled = false;
    void Promise.all([navigator.serviceWorker.ready, matchRequest<{ public_key: string }>("/push/key")])
      .then(async ([worker, server]) => {
        if (cancelled) return;
        const existing = await worker.pushManager.getSubscription();
        const status = existing ? await matchRequest<{ subscribed: boolean }>("/push/status", { method: "POST", body: deviceData(existing) }) : { subscribed: false };
        if (!cancelled) {
          setSubscribed(status.subscribed);
          setRegistration(worker);
          setKey(server.public_key);
        }
      })
      .catch(() => { if (!cancelled) setMessage("Wicket alerts are temporarily unavailable. Reload to try again."); });
    return () => { cancelled = true; };
  }, [supported, connected]);

  async function toggle() {
    if (!supported) {
      setMessage("Push alerts need a supported browser. On iPhone or iPad, add Krikbuzz to your Home Screen first.");
      return;
    }
    if (!connected || !registration || !key || busy) return;
    setMessage("");
    setBusy(true);
    let created: PushSubscription | null = null;
    try {
      if (subscribed) {
        const existing = await registration.pushManager.getSubscription();
        if (existing) {
          await matchRequest("/push/unsubscribe", { method: "POST", body: deviceData(existing) });
          await existing.unsubscribe();
        }
        setSubscribed(false);
        setMessage("Wicket alerts turned off.");
      } else {
        const permission = Notification.permission === "granted" ? "granted" : await Notification.requestPermission();
        if (permission !== "granted") {
          setMessage(permission === "denied" ? "Notifications are blocked. Allow them in your browser site settings." : "Notification permission was dismissed.");
          return;
        }
        const existing = await registration.pushManager.getSubscription();
        if (existing) await existing.unsubscribe();
        const subscription = await registration.pushManager.subscribe({ userVisibleOnly: true, applicationServerKey: publicKey(key) });
        created = subscription;
        await matchRequest("/push/subscribe", { method: "POST", body: deviceData(subscription) });
        created = null;
        setSubscribed(true);
        setMessage("Wicket alerts enabled on this device.");
      }
    } catch (error) {
      if (created) await created.unsubscribe().catch(() => undefined);
      setMessage(error instanceof Error ? error.message : "Unable to update wicket alerts. Try again.");
    } finally {
      setBusy(false);
    }
  }

  return { subscribed, busy, message, toggle, disabled: busy || (supported && (!connected || !registration || !key)) };
}
