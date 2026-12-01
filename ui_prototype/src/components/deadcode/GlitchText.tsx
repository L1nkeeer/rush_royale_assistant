import * as React from "react";
import { cn } from "@/lib/utils";

const GLITCH_CHARS = "#~$@_%*?!+/\\";

/**
 * Subtle DeadCode-authentic character scramble glitch (95ms ambient burst)
 * plus progressive 6-step scramble-decode burst on module switches (`decodeOnChange`).
 */
export function GlitchText({
  text,
  enabled = true,
  decodeOnChange = false,
  skipInitialDecode = false,
  decodeKey,
  dangerColor = false,
  className,
}: {
  text: string;
  enabled?: boolean;
  decodeOnChange?: boolean;
  skipInitialDecode?: boolean;
  decodeKey?: string | number;
  dangerColor?: boolean;
  className?: string;
}) {
  const [rendered, setRendered] = React.useState(text);
  const [bursting, setBursting] = React.useState(false);
  const prevDecodeKeyRef = React.useRef(decodeKey);
  const isDecodingRef = React.useRef(false);

  React.useEffect(() => {
    if (!isDecodingRef.current) {
      setRendered(text);
    }
  }, [text]);

  // One-shot progressive scramble-decode effect (only when explicitly enabled & key changes)
  React.useEffect(() => {
    if (skipInitialDecode && prevDecodeKeyRef.current === decodeKey) {
      return;
    }
    prevDecodeKeyRef.current = decodeKey;

    if (!decodeOnChange || !text) return;
    let step = 0;
    const totalSteps = 7;

    const tick = () => {
      if (step >= totalSteps) {
        isDecodingRef.current = false;
        setRendered(text);
        setBursting(false);
        return false;
      }
      isDecodingRef.current = true;
      const revealCount =
        step < 2
          ? 0
          : Math.floor(((step - 1) / (totalSteps - 1)) * text.length);
      const out = text
        .split("")
        .map((ch, i) => {
          if (ch === " ") return " ";
          if (i < revealCount) return ch;
          return GLITCH_CHARS[Math.floor(Math.random() * GLITCH_CHARS.length)]!;
        })
        .join("");
      setRendered(out);
      setBursting(true);
      step += 1;
      return true;
    };

    tick();
    const timer = window.setInterval(() => {
      if (!tick()) window.clearInterval(timer);
    }, 38);

    return () => {
      window.clearInterval(timer);
      isDecodingRef.current = false;
      setRendered(text);
      setBursting(false);
    };
  }, [text, decodeOnChange, skipInitialDecode, decodeKey]);

  React.useEffect(() => {
    if (!enabled) {
      if (!isDecodingRef.current) {
        setRendered(text);
        setBursting(false);
      }
      return;
    }

    let resetTimer: number | undefined;
    const interval = window.setInterval(() => {
      if (isDecodingRef.current || Math.random() > 0.65 || text.length < 3) {
        return;
      }
      const chars = text.split("");
      const idx1 = Math.floor(Math.random() * chars.length);
      const idx2 = Math.floor(Math.random() * chars.length);
      if (chars[idx1] !== " ") {
        chars[idx1] = GLITCH_CHARS[Math.floor(Math.random() * GLITCH_CHARS.length)]!;
      }
      if (chars.length > 5 && chars[idx2] !== " " && Math.random() > 0.4) {
        chars[idx2] = GLITCH_CHARS[Math.floor(Math.random() * GLITCH_CHARS.length)]!;
      }
      setRendered(chars.join(""));
      setBursting(true);

      resetTimer = window.setTimeout(() => {
        if (!isDecodingRef.current) {
          setRendered(text);
          setBursting(false);
        }
      }, 95);
    }, 3400);

    return () => {
      window.clearInterval(interval);
      if (resetTimer) window.clearTimeout(resetTimer);
    };
  }, [enabled, text]);

  return (
    <span
      className={cn(
        "inline-block transition-transform duration-75",
        bursting && "translate-x-[1px]",
        className,
      )}
      style={
        bursting
          ? {
            color: dangerColor && !isDecodingRef.current ? "var(--dc-coral)" : undefined,
            textShadow:
              dangerColor && !isDecodingRef.current
                ? "1.5px 0 var(--dc-coral), -1.5px 0 var(--dc-accent)"
                : "1.5px 0 var(--dc-accent), -1.5px 0 var(--dc-coral)",
          }
          : undefined
      }
    >
      {rendered}
    </span>
  );
}
