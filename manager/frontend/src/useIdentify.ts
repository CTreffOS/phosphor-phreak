import { useState } from "react";
import { post, message } from "./api";
import { notify } from "./state";

export function useIdentify() {
  const [sending, setSending] = useState(false);
  async function identify(mac: string, onSent: () => void) {
    setSending(true);
    try {
      await post(`/api/stands/${mac}/identify`);
      onSent();
    } catch (error) {
      notify(`Identify failed: ${message(error)}`);
    } finally {
      setSending(false);
    }
  }
  return { sending, identify };
}
