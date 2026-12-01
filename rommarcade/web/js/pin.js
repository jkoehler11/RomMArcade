// The PIN dialog, shared by the app (set the PIN, turn kiosk off) and the
// cabinet page (leave kiosk mode).
//
// A cabinet has no keyboard, so this is a numpad built from buttons. It only
// collects four digits: the service verifies them, counts the misses and decides
// how long a wrong answer costs.
import { h, openModal } from "./ui.js";

export function openPinDialog({ title, note, onSubmit }) {
  let digits = "";
  const dots = h("div", { class: "pin-display" });
  const error = h("p", { class: "pin-error" });
  const sheet = h("div", { class: "sheet", style: { width: "min(360px, 100%)" } },
    h("h2", null, title),
    note ? h("p", null, note) : null,
    dots,
    error,
  );

  const paint = () => {
    dots.replaceChildren(...Array.from({ length: 4 }, (_, i) => h("span", { class: `pin-dot ${i < digits.length ? "on" : ""}` })));
  };
  let closed = false;
  const submit = async () => {
    if (closed || digits.length !== 4) return;
    error.textContent = "";
    try {
      await onSubmit(digits);
      closePin();
    } catch (failure) {
      const payload = failure.payload || {};
      error.textContent = payload.retry_after
        ? `Too many tries. Wait ${payload.retry_after}s.`
        : failure.message || "That PIN is not right.";
      digits = "";
      paint();
      sheet.classList.remove("shake");
      void sheet.offsetWidth;
      sheet.classList.add("shake");
      if (payload.attempts_left !== undefined) error.textContent += ` ${payload.attempts_left} left.`;
    }
  };
  const press = (value) => {
    if (closed) return;
    if (value === "back") digits = digits.slice(0, -1);
    else if (value === "clear") digits = "";
    else if (digits.length < 4) digits += value;
    paint();
    if (digits.length === 4) void submit();
  };

  const keys = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "clear", "0", "back"];
  const pad = h("div", { class: "pin-pad" }, keys.map((key) => h("button", {
    class: `pin-key ${key === "clear" || key === "back" ? "ghost" : ""}`,
    onClick: () => press(key),
    "aria-label": key === "back" ? "Backspace" : key === "clear" ? "Clear" : key,
  }, key === "back" ? "⌫" : key === "clear" ? "Clear" : key)));
  sheet.append(pad);

  // One live dialog at a time. A handler left on the document after the sheet
  // closes keeps collecting digits, and the next four anywhere in the app would
  // resubmit an action nobody asked for.
  const onKey = (event) => {
    if (closed) return;
    if (/^[0-9]$/.test(event.key)) { event.preventDefault(); press(event.key); }
    else if (event.key === "Backspace") { event.preventDefault(); press("back"); }
  };
  document.addEventListener("keydown", onKey);
  const close = openModal(sheet, {
    onClose: () => {
      closed = true;
      document.removeEventListener("keydown", onKey);
    },
  });
  function closePin() {
    closed = true;
    document.removeEventListener("keydown", onKey);
    close();
  }
  paint();
  const firstKey = pad.querySelector("button");
  setTimeout(() => firstKey?.focus(), 30);
  return closePin;
}
